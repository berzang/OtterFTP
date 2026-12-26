"""Kayıtlı bağlantılar: bilgiler JSON dosyasında, şifreler sistemin anahtarlığında durur."""
import json
import os
from contextlib import suppress
from dataclasses import asdict, dataclass

import keyring
from keyring.errors import KeyringError

from core.config import APP_NAME, CONFIG_DIR
from core.remote_client import safe_target

SERVICE = APP_NAME.lower()


def address(protocol, host, port, user):
    return f"{protocol}://{user}@{host}:{port}"


@dataclass(frozen=True)
class Bookmark:
    name: str
    protocol: str
    host: str
    port: int
    user: str
    folder: str = ""
    key: str = ""
    active: bool = False


class BookmarkStore:
    def __init__(self, path=CONFIG_DIR / "bookmarks.json"):
        self._path = path

    def all(self):
        """Kayıtları okur. Dosya bozuksa silmez, .bozuk adıyla kenara koyar."""
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            known = Bookmark.__dataclass_fields__
            found = [Bookmark(**{k: v for k, v in b.items() if k in known}) for b in data]
            return sorted(found, key=lambda b: b.name.lower())
        except FileNotFoundError:
            return []
        except (ValueError, TypeError, AttributeError):
            os.replace(self._path, f"{self._path}.bozuk")
            return []

    def _write(self, bookmarks):
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with safe_target(self._path) as part, open(part, "w", encoding="utf-8") as f:
            json.dump([asdict(b) for b in bookmarks], f, ensure_ascii=False, indent=2)

    def save(self, bookmark, password="", replaces=None):
        names = {bookmark.name, replaces}
        self._write([b for b in self.all() if b.name not in names] + [bookmark])
        for name in names - {None}:
            self._forget_password(name)
        return self.remember(bookmark.name, password)

    @staticmethod
    def remember(name, password):
        """Şifreyi dosyaya değil, işletim sisteminin anahtarlığına yazar."""
        if not password:
            return True
        try:
            keyring.set_password(SERVICE, name, password)
            return True
        except KeyringError:
            return False

    def delete(self, name):
        self._write([b for b in self.all() if b.name != name])
        self._forget_password(name)

    def password(self, name):
        try:
            return keyring.get_password(SERVICE, name) or ""
        except KeyringError:
            return ""

    @staticmethod
    def _forget_password(name):
        with suppress(KeyringError):
            keyring.delete_password(SERVICE, name)
