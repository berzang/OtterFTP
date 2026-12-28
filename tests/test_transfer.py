import os
from functools import partial

import pytest

from core import remote_client, transfer
from core.remote_client import Cancelled, RemoteError
from core.transfer import Transfer, clean_up
from tests.conftest import POSIX, agree


@pytest.fixture
def client(server):
    make, port = server
    with make(agree) as c:
        c.again = partial(c.connect, "127.0.0.1", port, "demo", "demo")
        c.again()
        yield c


def go(client, t):
    transfer.run(client, t, lambda t: None)
    return t


def stop_halfway(client, t):
    def notify(t):
        if 30 < t.percent < 100:
            t.cancelled.set()
    with pytest.raises(Cancelled):
        transfer.run(client, t, notify)
    t.cancelled.clear()
    try:
        client.home()
    except RemoteError:
        client.again()


def first_percent(client, t):
    seen = []
    transfer.run(client, t, lambda t: seen.append(t.percent))
    return next(p for p in seen if p)


def test_folder_round_trip_and_merge(client, root, tmp_path):
    source = tmp_path / "proje"
    (source / "alt" / "bos").mkdir(parents=True)
    (source / "x.txt").write_text("x")
    (source / "alt" / "y.txt").write_text("y")
    (source / "alt" / "sifir").write_text("")
    (source / "dongu").symlink_to(source)
    go(client, Transfer(True, str(source), "/proje"))
    (source / "x.txt").write_text("yeni")
    go(client, Transfer(True, str(source), "/proje"))
    assert (root / "proje" / "x.txt").read_text() == "yeni"

    target = tmp_path / "geri"
    go(client, Transfer(False, "/proje", str(target)))
    found = sorted(p.relative_to(target).as_posix() for p in target.rglob("*"))
    assert found == ["alt", "alt/bos", "alt/sifir", "alt/y.txt", "x.txt"]


def test_stop_and_resume(client, root, tmp_path):
    data = os.urandom(8_000_000)
    big, target = tmp_path / "big.bin", tmp_path / "geri.bin"
    big.write_bytes(data)
    (root / "big.bin").write_text("eski")
    (root / "big.bin").chmod(0o640)

    up = Transfer(True, str(big), "/big.bin")
    stop_halfway(client, up)
    assert (root / "big.bin").read_text() == "eski"
    assert first_percent(client, up) > (5 if client.can_chmod else 0)
    assert (root / "big.bin").read_bytes() == data
    if client.can_chmod and POSIX:
        assert (root / "big.bin").stat().st_mode & 0o777 == 0o640

    target.write_text("eski")
    down = Transfer(False, "/big.bin", str(target))
    stop_halfway(client, down)
    assert target.read_text() == "eski"
    assert first_percent(client, down) > 5
    assert target.read_bytes() == data
    assert not list(root.glob("*otterpart")) and not list(tmp_path.glob("*otterpart"))


def test_changed_source_starts_over(client, root, tmp_path):
    big = tmp_path / "big.bin"
    big.write_bytes(b"a" * 8_000_000)
    up = Transfer(True, str(big), "/big.bin")
    stop_halfway(client, up)
    big.write_bytes(b"b" * 8_000_000)
    os.utime(big, (1, 1))
    go(client, up)
    assert (root / "big.bin").read_bytes() == b"b" * 8_000_000

    down = Transfer(False, "/big.bin", str(tmp_path / "geri"))
    stop_halfway(client, down)
    (root / "big.bin").write_bytes(b"c" * 7_000_000)
    go(client, down)
    assert (tmp_path / "geri").read_bytes() == b"c" * 7_000_000


def test_folder_resume_skips_finished_files(client, root, tmp_path):
    source = tmp_path / "k"
    source.mkdir()
    (source / "a").write_text("a")
    (source / "b").write_bytes(b"b" * 8_000_000)
    t = Transfer(True, str(source), "/k")
    stop_halfway(client, t)
    (root / "k" / "a").write_text("dokunma")
    go(client, t)
    assert (root / "k" / "a").read_text() == "dokunma"
    assert (root / "k" / "b").stat().st_size == 8_000_000


def test_clean_up_removes_parts(client, root, tmp_path):
    big = tmp_path / "big.bin"
    big.write_bytes(b"a" * 8_000_000)
    (root / "uzak.bin").write_bytes(b"a" * 8_000_000)
    for t in (Transfer(True, str(big), "/yeni.bin"), Transfer(False, "/uzak.bin", str(tmp_path / "geri"))):
        stop_halfway(client, t)
        clean_up(client, t)
    assert not list(root.glob("*otterpart")) and not list(tmp_path.glob("*otterpart"))


def test_clean_up_waits_for_a_busy_part(client, root, tmp_path, monkeypatch):
    part, tries, delete = root / "yeni.bin.otterpart", [], client.delete_file
    part.write_text("yarim")

    def busy(path):
        tries.append(path)
        if len(tries) < 3:
            raise RemoteError("Dosya sunucuda kilitli.")
        delete(path)
    monkeypatch.setattr(client, "delete_file", busy)
    t = Transfer(True, str(tmp_path / "yeni.bin"), "/yeni.bin")
    t.partial["yeni.bin"] = "/yeni.bin.otterpart", (5, None)
    clean_up(client, t)
    assert len(tries) == 3 and not part.exists() and not t.partial


def test_clean_up_gives_up_in_the_end(monkeypatch):
    class Locked:
        def delete_file(self, path):
            raise RemoteError("Dosya sunucuda kilitli.")
    monkeypatch.setattr(transfer, "CLEAN_UP_TIME", 0.2)
    t = Transfer(True, "yeni.bin", "/yeni.bin", partial={"yeni.bin": ("/yeni.bin.otterpart", (5, None))})
    clean_up(Locked(), t)
    assert not t.partial


def test_folder_progress_never_goes_back(client, root, tmp_path):
    source = tmp_path / "k"
    source.mkdir()
    for i in range(4):
        (source / f"{i}").write_bytes(b"x" * 500_000)
    (source / f"yarim{transfer.PART}").write_text("x")
    for t in (Transfer(True, str(source), "/k"), Transfer(False, "/k", str(tmp_path / "geri"))):
        seen, details = [], set()
        transfer.run(client, t, lambda t: (seen.append(t.percent), details.add(t.detail)))
        assert seen == sorted(seen) and 0 < seen[len(seen) // 2] < 100
        assert "2 (3/4)" in details
    assert len(list((root / "k").iterdir())) == 4


def test_type_conflict_is_explained(client, root, tmp_path):
    (tmp_path / "Belgeler").write_text("dosya")
    with pytest.raises(RemoteError, match="başka türde"):
        go(client, Transfer(True, str(tmp_path / "Belgeler"), "/Belgeler"))
    with pytest.raises(RemoteError, match="başka türde"):
        go(client, Transfer(False, "/Belgeler", str(tmp_path / "Belgeler")))


def test_delete_tree_does_not_follow_links(client, root, tmp_path):
    outside = root / "Belgeler"
    (outside / "onemli").write_text("x")
    (root / "k" / "alt").mkdir(parents=True)
    (root / "k" / "alt" / "f").write_text("f")
    (root / "k" / "kisayol").symlink_to(outside)
    transfer.delete_tree(client, "/k", True)
    assert not (root / "k").exists() and (outside / "onemli").exists()


def test_missing_source(client, tmp_path):
    with pytest.raises(RemoteError):
        go(client, Transfer(False, "/yok", str(tmp_path / "x")))
    with pytest.raises((RemoteError, OSError)):
        go(client, Transfer(True, str(tmp_path / "yok"), "/x"))


def test_recursive_permissions(client, root):
    if not client.can_chmod or not POSIX:
        pytest.skip("protokol desteklemiyor")
    deep = root / "Belgeler" / "ic"
    deep.mkdir()
    for name, mode in (("Belgeler/duz.txt", 0o600), ("Belgeler/ic/betik.sh", 0o700)):
        (root / name).write_text("x")
        (root / name).chmod(mode)

    def modes():
        return [(root / n).stat().st_mode & 0o777 for n in ("Belgeler", "Belgeler/ic", "Belgeler/duz.txt", "Belgeler/ic/betik.sh")]

    def change(bits, mask, recursive):
        folder = next(f for f in client.list_dir("/") if f.name == "Belgeler")
        transfer.change_mode(client, "/Belgeler", folder, bits, mask, recursive)
    before = modes()
    change(0o700, 0o777, False)
    assert modes() == [0o700] + before[1:]
    change(0o755, 0o777, True)
    assert modes() == [0o755, 0o755, 0o644, 0o744]
    change(0o002, 0o002, True)
    assert modes() == [0o757, 0o757, 0o646, 0o746]
    change(0o600, 0o777, True)
    assert (root / "Belgeler").stat().st_mode & 0o777 == 0o600
    (root / "Belgeler").chmod(0o700)
    deep.chmod(0o700)
    assert modes()[2:] == [0o600, 0o600]


def test_download_takes_server_permissions(client, root, tmp_path):
    (root / "Belgeler" / "a").write_text("x")
    (root / "Belgeler" / "a").chmod(0o466)
    (root / "Belgeler").chmod(0o555)
    transfer.run(client, Transfer(False, "/Belgeler", str(tmp_path / "B")), lambda t: None)
    (root / "Belgeler").chmod(0o755)
    if client.can_chmod and POSIX:
        assert (tmp_path / "B").stat().st_mode & 0o777 == 0o755
        assert (tmp_path / "B" / "a").stat().st_mode & 0o777 == 0o666


def test_system_files_are_left_out(client, root, tmp_path):
    source = tmp_path / "proje"
    (source / ".git").mkdir(parents=True)
    for name in (".git/config", ".DS_Store", ".gitignore", ".env", "a.py"):
        (source / name).write_text("x")
    t = Transfer(True, str(source), "/proje")
    transfer.run(client, t, lambda t: None)
    assert sorted(p.name for p in (root / "proje").iterdir()) == [".env", "a.py"]
    assert "3 sistem öğesi" in t.detail
    (root / "proje" / ".git").mkdir()
    t = Transfer(False, "/proje", str(tmp_path / "geri"))
    transfer.run(client, t, lambda t: None)
    assert sorted(p.name for p in (tmp_path / "geri").iterdir()) == [".env", "a.py"]


def test_clashing_names_all_arrive(client, root, tmp_path, monkeypatch):
    if not POSIX:
        pytest.skip("bu adlar Windows'ta oluşturulamaz")
    monkeypatch.setattr(remote_client, "WINDOWS", True)
    monkeypatch.setattr(remote_client, "CASE_BLIND", True)
    for name in ("a:b.txt", "a?b.txt", "a_b.txt"):
        (root / "Belgeler" / name).write_text(name)
    for name in ("k:", "k?"):
        (root / "Belgeler" / name).mkdir()
        (root / "Belgeler" / name / "ic.txt").write_text(name)
    target = tmp_path / "geri"
    for _ in range(2):
        go(client, Transfer(False, "/Belgeler", str(target)))
        found = {p.relative_to(target).as_posix(): p.read_text() for p in target.rglob("*.txt")}
        assert found == {"a_b.txt": "a_b.txt", "a_b (2).txt": "a:b.txt", "a_b (3).txt": "a?b.txt",
                         "k_/ic.txt": "k:", "k_ (2)/ic.txt": "k?"}


def refuse(monkeypatch, client, name, *endings):
    real = getattr(client, name)

    def call(*args, **more):
        if any(str(a).endswith(endings) for a in args[:1]):
            raise RemoteError("Bu işlem için iznin yok.")
        return real(*args, **more)
    monkeypatch.setattr(client, name, call)


@pytest.mark.parametrize("upload", [True, False], ids=["gonder", "indir"])
def test_refused_items_do_not_stop_the_rest(client, root, tmp_path, monkeypatch, upload):
    source, target = (tmp_path / "p", root / "p") if upload else (root / "p", tmp_path / "p")
    for name in ("a/1.txt", "a/2.txt", "kapali/3.txt", "z.txt"):
        (source / name).parent.mkdir(parents=True, exist_ok=True)
        (source / name).write_text(name)
    t = Transfer(True, str(source), "/p") if upload else Transfer(False, "/p", str(target))
    with monkeypatch.context() as m:
        refuse(m, client, "upload" if upload else "download", "1.txt")
        refuse(m, client, "upload_new", "1.txt")
        refuse(m, client, "mkdir" if upload else "list_dir", "/kapali")
        with pytest.raises(RemoteError, match="aktarılamadı, kalanlar tamam.*iznin yok"):
            go(client, t)
    assert (target / "a" / "2.txt").read_text() == "a/2.txt" and (target / "z.txt").read_text() == "z.txt"
    assert not (target / "a" / "1.txt").exists() and not list(target.rglob("*.otterpart")) and not t.partial
    go(client, t)
    assert (target / "a" / "1.txt").read_text() == "a/1.txt"
    assert (target / "kapali" / "3.txt").read_text() == "kapali/3.txt"


def test_lost_connection_and_full_disk_stop_the_folder(client, root, tmp_path, monkeypatch):
    for name in ("1.txt", "2.txt"):
        (root / "Belgeler" / name).write_text(name)
    tried = []

    def broken(message):
        def download(remote, *args):
            tried.append(remote)
            raise RemoteError(message)
        return download

    def gone():
        raise RemoteError("Sunucu bağlantısı koptu.")
    monkeypatch.setattr(client, "download", broken("Hedefte yer kalmadı."))
    with pytest.raises(RemoteError, match="yer kalmadı"):
        go(client, Transfer(False, "/Belgeler", str(tmp_path / "x")))
    monkeypatch.setattr(client, "home", gone)
    monkeypatch.setattr(client, "download", broken("Dosya eksik indi."))
    with pytest.raises(RemoteError, match="koptu"):
        go(client, Transfer(False, "/Belgeler", str(tmp_path / "y")))
    assert len(tried) == 2
