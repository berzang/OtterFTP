"""~/.ssh klasöründeki dosyaları okur: config, anahtarlar ve known_hosts."""
import hmac
import os
import re
from fnmatch import fnmatch
from pathlib import Path

import paramiko
from paramiko.hostkeys import HostKeyEntry, InvalidHostKey

from core.config import CONFIG_DIR

SSH_DIR = Path.home() / ".ssh"
OWN_KNOWN_HOSTS = CONFIG_DIR / "known_hosts"
DEFAULT_KEYS = ("id_ed25519", "id_ecdsa", "id_rsa")


def ssh_config(host):
    try:
        with open(SSH_DIR / "config", encoding="utf-8", errors="replace") as f:
            config = paramiko.SSHConfig.from_file(f)
        return config.lookup(host)
    except (OSError, ValueError, ImportError, paramiko.SSHException):
        return {}


def default_keys():
    return [str(SSH_DIR / name) for name in DEFAULT_KEYS if (SSH_DIR / name).exists()]


def _names_match(pattern, host):
    if pattern.startswith("|1|"):
        try:
            return hmac.compare_digest(paramiko.HostKeys.hash_host(host, pattern), pattern)
        except (ValueError, AssertionError, IndexError):
            return False
    return pattern == host or ("[" not in pattern and fnmatch(host, pattern))


def known_keys(host, paths):
    found = []
    for path in paths:
        try:
            lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in map(str.strip, lines):
            if not line or line[0] in "#@":
                continue
            try:
                entry = HostKeyEntry.from_line(re.sub(r"\s+", " ", line))
            except (InvalidHostKey, ValueError, paramiko.SSHException):
                continue
            if entry and any(_names_match(name, host) for name in entry.hostnames):
                found.append(entry.key)
    return found


def remember_key(host, key, path):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    line = f"{host} {key.get_name()} {key.get_base64()}\n"
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
    with open(fd, "rb+") as f:
        if f.seek(0, os.SEEK_END):
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                line = "\n" + line
        f.write(line.encode())
