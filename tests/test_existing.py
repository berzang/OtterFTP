import os
import re
import time

import pytest

from core import remote_client, transfer
from core.remote_client import RemoteError
from core.sftp_client import SFTPClient
from core.transfer import COMPARE, OVERWRITE, RENAME, RENAME_OLD, SKIP, Transfer, save
from tests.conftest import POSIX, agree


@pytest.fixture
def client(server):
    make, port = server
    with make(agree) as c:
        c.connect("127.0.0.1", port, "demo", "demo")
        yield c


@pytest.fixture(params=[True, False], ids=["gonder", "indir"])
def sides(request, root, tmp_path):
    local = tmp_path / "local"
    local.mkdir()
    source, target = (local, root) if request.param else (root, local)
    for folder, text in ((source, "yeni"), (target, "eski!")):
        (folder / "p").mkdir()
        (folder / "p" / "ortak.txt").write_text(text)
        (folder / "r.tar.txt").write_text(text)
    (source / "p" / "eksik.txt").write_text("e")
    return request.param, source, target


def go(client, sides, name, action):
    upload, source, target = sides
    t = (Transfer(True, str(source / name), f"/{name}", action=action) if upload
         else Transfer(False, f"/{name}", str(target / name), action=action))
    transfer.run(client, t, lambda t: None)
    return t


def texts(folder):
    return {str(p.relative_to(folder)): p.read_text() for p in folder.rglob("*") if p.is_file()}


def test_overwrite_merges(client, sides):
    go(client, sides, "p", OVERWRITE)
    assert texts(sides[2] / "p") == {"ortak.txt": "yeni", "eksik.txt": "e"}


def test_skip_keeps_existing_and_adds_missing(client, sides):
    t = go(client, sides, "p", SKIP)
    assert texts(sides[2] / "p") == {"ortak.txt": "eski!", "eksik.txt": "e"}
    assert t.detail == "1 dosya atlandı"


def test_rename_leaves_existing_alone(client, sides):
    target = sides[2]
    first = go(client, sides, "r.tar.txt", RENAME)
    second = go(client, sides, "r.tar.txt", RENAME)
    go(client, sides, "p", RENAME)
    assert first.target.endswith("r.tar-1.txt") and second.target.endswith("r.tar-2.txt")
    assert (target / "r.tar.txt").read_text() == "eski!" and (target / "r.tar-2.txt").read_text() == "yeni"
    assert texts(target / "p") == {"ortak.txt": "eski!"}
    assert texts(target / "p-1") == {"ortak.txt": "yeni", "eksik.txt": "e"}


def test_rename_sees_other_letter_case(client, root, tmp_path, monkeypatch):
    monkeypatch.setattr(remote_client, "CASE_BLIND", True)
    (tmp_path / "A.txt").write_text("eski")
    (tmp_path / "A-1.txt").write_text("eski")
    t = Transfer(False, "/a.txt", str(tmp_path / "a.txt"), action=RENAME)
    transfer.run(client, t, lambda t: None)
    assert t.target == str(tmp_path / "a-2.txt")
    assert (tmp_path / "A.txt").read_text() == (tmp_path / "A-1.txt").read_text() == "eski"


def test_rename_existing(client, sides):
    target = sides[2]
    go(client, sides, "r.tar.txt", RENAME_OLD)
    go(client, sides, "p", RENAME_OLD)
    assert (target / "r.tar.txt").read_text() == "yeni"
    old = [n for n in os.listdir(target) if re.fullmatch(r"r\.tar \(\d\d\.\d\d\.\d{4} \d\d\.\d\d\.\d\d\)\.txt", n)]
    assert len(old) == 1 and (target / old[0]).read_text() == "eski!"
    folder = [n for n in os.listdir(target) if n.startswith("p (")]
    assert len(folder) == 1 and texts(target / folder[0]) == {"ortak.txt": "eski!"}


@pytest.mark.parametrize("age, text", [(-1000, "eski!"), (1000, "yeni")])
def test_compare_keeps_the_newer_one(client, sides, age, text):
    source, target = sides[1:]
    os.utime(source / "r.tar.txt", (time.time() - 5000,) * 2)
    os.utime(target / "r.tar.txt", (time.time() - 5000 - age,) * 2)
    go(client, sides, "r.tar.txt", COMPARE)
    assert (target / "r.tar.txt").read_text() == text


def test_compare_replaces_empty_file(client, sides):
    source, target = sides[1:]
    os.utime(source / "r.tar.txt", (time.time() - 5000,) * 2)
    (target / "r.tar.txt").write_text("")
    go(client, sides, "r.tar.txt", COMPARE)
    assert (target / "r.tar.txt").read_text() == "yeni"


def test_replaced_download_is_discarded(client, root, tmp_path):
    (tmp_path / "a.txt").write_text("eski")
    seen = []
    t = Transfer(False, "/a.txt", str(tmp_path / "a.txt"), discard=lambda p: seen.append(open(p).read()))
    transfer.run(client, t, lambda t: None)
    assert seen == ["eski"] and (tmp_path / "a.txt").read_text() == "merhaba"


def test_download_keeps_execute_permission(client, root, tmp_path):
    (root / "a.txt").chmod(0o750)
    transfer.run(client, Transfer(False, "/a.txt", str(tmp_path / "x")), lambda t: None)
    assert bool((tmp_path / "x").stat().st_mode & 0o100) == (client.can_chmod and POSIX)


def test_upload_writes_through_link(client, root, tmp_path):
    if not isinstance(client, SFTPClient):
        pytest.skip("Yalnızca SFTP kısayolları kesin bildirir")
    (tmp_path / "x").write_text("yeni")
    (root / "link").symlink_to("a.txt")
    transfer.run(client, Transfer(True, str(tmp_path / "x"), "/link"), lambda t: None)
    save(client, str(tmp_path / "x"), "/link")
    assert (root / "link").is_symlink() and (root / "a.txt").read_text() == "yeni"


def test_interrupted_save_keeps_old_file(client, root, tmp_path, monkeypatch):
    if client.uploads_whole:
        pytest.skip("sunucu yarım dosyayı zaten göstermiyor")
    (tmp_path / "x").write_text("yeni")
    (root / "a.txt").chmod(0o640)
    real = client.upload

    def broken(local, remote):
        real(local, remote)
        raise RemoteError("koptu")
    monkeypatch.setattr(client, "upload", broken)
    with pytest.raises(RemoteError, match="koptu"):
        save(client, str(tmp_path / "x"), "/a.txt")
    assert (root / "a.txt").read_text() == "merhaba" and not list(root.glob("*otterpart"))
    monkeypatch.undo()
    save(client, str(tmp_path / "x"), "/a.txt")
    assert (root / "a.txt").read_text() == "yeni"
    if client.can_chmod and POSIX:
        assert (root / "a.txt").stat().st_mode & 0o777 == 0o640
