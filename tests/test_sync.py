import os
import time

import pytest

from core import transfer
from core.remote_client import RemoteError
from core.sync import CHANGED, CONFLICT, NEW, compare, selection
from core.transfer import Transfer
from tests.conftest import agree


@pytest.fixture
def client(server):
    make, port = server
    with make(agree) as c:
        c.connect("127.0.0.1", port, "demo", "demo")
        yield c


def sync(client, upload, source, target, skip=()):
    t = Transfer(upload, source, target, only=set())
    changes = compare(client, t)
    files = [s.source for s, reason in changes
             if not s.is_dir and reason != CONFLICT and os.path.basename(s.source) not in skip]
    t.only = selection(t, changes, files)
    transfer.run(client, t, lambda t: None)
    return {os.path.basename(s.source): reason for s, reason in changes}


def age(path, seconds):
    os.utime(path, (time.time() - seconds,) * 2)


def test_only_differences_are_sent(client, root, tmp_path):
    local = tmp_path / "yerel"
    (local / "alt" / "ic").mkdir(parents=True)
    (local / "bos").mkdir()
    for name in ("x.txt", "alt/y.txt", "alt/ic/z.txt"):
        (local / name).write_text(name)
        age(local / name, 5000)
    assert set(sync(client, True, str(local), "/").values()) == {NEW}
    assert (root / "alt/ic/z.txt").read_text() == "alt/ic/z.txt" and (root / "bos").is_dir()
    assert (root / "a.txt").read_text() == "merhaba"
    assert sync(client, True, str(local), "/") == {}
    assert abs((root / "x.txt").stat().st_mtime - (local / "x.txt").stat().st_mtime) < 1
    assert sync(client, False, "/", str(local)) == {"a.txt": NEW, "Belgeler": NEW}

    age(root / "x.txt", 3000)
    (local / "x.txt").write_text("X.TXT")
    age(local / "x.txt", 1000)
    (local / "yeni").write_text("yeni")
    assert sync(client, True, str(local), "/") == {"x.txt": CHANGED, "yeni": NEW}
    assert (root / "x.txt").read_text() == "X.TXT"


def test_download_direction_and_conflict(client, root, tmp_path):
    local = tmp_path / "yerel"
    local.mkdir()
    (root / "Belgeler" / "b.txt").write_text("b")
    assert sync(client, False, "/", str(local)) == {"a.txt": NEW, "Belgeler": NEW, "b.txt": NEW}
    assert (local / "Belgeler" / "b.txt").read_text() == "b"
    (local / "a.txt").write_text("bende daha yeni")
    age(root / "a.txt", 5000)
    assert sync(client, False, "/", str(local)) == {"a.txt": CONFLICT}
    assert (local / "a.txt").read_text() == "bende daha yeni"


def test_unselected_folder_is_not_created(client, root, tmp_path):
    local = tmp_path / "yerel"
    (local / "a" / "b" / "bos").mkdir(parents=True)
    (local / "c").mkdir()
    (local / "a" / "f").write_text("f")
    (local / "c" / "g").write_text("g")
    sync(client, True, str(local), "/", skip=("f", "g"))
    assert (root / "a" / "b" / "bos").is_dir()
    assert not (root / "c").exists() and not (root / "a" / "f").exists()


def test_unreadable_folder_is_not_hidden(client, root, tmp_path, monkeypatch):
    (root / "Belgeler" / "kapali").mkdir()
    real = client.list_dir

    def list_dir(path):
        if path.endswith("kapali"):
            raise RemoteError("Bu işlem için iznin yok.")
        return real(path)
    monkeypatch.setattr(client, "list_dir", list_dir)
    with pytest.raises(RemoteError, match="/Belgeler/kapali: Bu işlem"):
        compare(client, Transfer(False, "/Belgeler", str(tmp_path / "x"), only=set()))
