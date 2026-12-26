"""Giriş bilgileri ve sftp://kullanici@sunucu/klasor gibi adreslerin parçalanması."""
from dataclasses import dataclass, field
from urllib.parse import unquote

ANONYMOUS = "anonymous"
SCHEMES = {"sftp": "SFTP", "ssh": "SFTP", "ftp": "FTP", "ftps": "FTPS", "davs": "WebDAV", "https": "WebDAV",
           "dav": "WebDAV (HTTP)", "http": "WebDAV (HTTP)"}


@dataclass
class Login:
    user: str = ""
    password: str = ""
    key: str = ""
    passphrase: str = ""
    save: bool = False
    active: bool = False
    plain_accepted: bool = False
    trusted: set = field(default_factory=set)

    @property
    def anonymous(self):
        return self.user == ANONYMOUS


@dataclass(frozen=True)
class Address:
    host: str
    protocol: str | None = None
    user: str = ""
    password: str = ""
    port: int | None = None
    folder: str = ""


def split_address(text, protocol="SFTP"):
    """Yapıştırılan adresi protokol, kullanıcı, sunucu, port ve klasöre ayırır."""
    text = text.strip().removeprefix("ssh ").strip()
    scheme, mark, rest = text.partition("://")
    found = SCHEMES.get(scheme.lower()) if mark else None
    if found:
        text, protocol = rest, found
    place, slash, folder = text.partition("/")
    web = protocol.startswith("WebDAV")
    if web and not found:
        return Address(text)
    login, _, host = place.rpartition("@")
    user, _, password = login.partition(":")
    port = None
    if host.startswith("["):
        host, _, tail = host[1:].partition("]")
        port = tail.removeprefix(":")
    elif host.count(":") == 1:
        host, _, port = host.partition(":")
    port = int(port) if port and port.isdecimal() and 0 < int(port) < 65536 else None
    if web:
        host, folder = host + slash + folder, ""
    else:
        folder = slash + unquote(folder) if folder else ""
    return Address(host, found, unquote(user), unquote(password), port, folder)
