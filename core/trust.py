"""Sunucu sertifikalarının doğrulanması ve kullanıcının onayladıklarının hatırlanması."""
import hashlib
import json
import ssl
from pathlib import Path

import certifi

from core.config import CONFIG_DIR
from core.remote_client import Cancelled, RemoteError, safe_target

KNOWN_CERTS = CONFIG_DIR / "known_certs.json"


def fingerprint(sock):
    """Sertifikanın SHA-256 özeti. Kullanıcı bunu görüp onaylar."""
    return "SHA256:" + hashlib.sha256(sock.getpeercert(binary_form=True)).hexdigest()


def checked_context():
    context = ssl.create_default_context()
    context.load_verify_locations(certifi.where())
    return context


def unchecked_context():
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def confirm(ask, login, host, found, what, changed):
    """Tanınmayan ya da değişmiş sunucu için kullanıcıya sorar."""
    if found in login.trusted:
        return False
    if not ask:
        raise RemoteError(f"Sunucunun {what} kayıtlı olandan farklı. Bağlantı güvenlik için kesildi." if changed
                          else f"Sunucuya güvenilmedi: {host}")
    answer = ask("host", host=host, fingerprint=found, what=what, changed=changed)
    if not answer:
        raise Cancelled("Bağlantıdan vazgeçildi.")
    login.trusted.add(found)
    return answer == "always"


def check_certificate(ask, login, address, found, path):
    path = Path(path)
    known = json.loads(path.read_text()) if path.exists() else {}
    if known.get(address) == found:
        return
    if confirm(ask, login, address, found, "sertifikası", address in known):
        path.parent.mkdir(parents=True, exist_ok=True)
        with safe_target(path) as part:
            Path(part).write_text(json.dumps(known | {address: found}, indent=2))
