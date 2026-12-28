"""Eşitleme: iki klasörü karşılaştırır ve aktarılacak dosyaları seçer."""
import os
import posixpath

from core.remote_client import RemoteError, explain
from core.transfer import CHANGED, CONFLICT, NEW, difference, plan


def compare(client, t):
    t.failed.clear()
    try:
        changes = [(step, reason) for step in plan(client, t) if (reason := difference(t, step))]
    except OSError as e:
        raise RemoteError(explain(e)) from e
    for path, message in t.failed.items():
        raise RemoteError(f"{path}: {message}")
    return changes


def selection(t, changes, files):
    dirname = (os.path if t.upload else posixpath).dirname
    folders = {step.source for step, _ in changes if step.is_dir}
    wanted = set(files) | (folders - {dirname(step.source) for step, _ in changes})
    for path in list(wanted):
        while (path := dirname(path)) in folders:
            wanted.add(path)
    return wanted
