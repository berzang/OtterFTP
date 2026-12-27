"""Bütün protokollerin ortak temeli: RemoteClient soyut sınıfı, hata türleri ve ortak yardımcılar."""
import os
import posixpath
import re
import socket
import sys
import unicodedata
import uuid
from abc import ABC, abstractmethod
from concurrent.futures import Future
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime
from threading import Thread

from core.login import Login

TIMEOUT = 30
WINDOWS = os.name == "nt"
CASE_BLIND = WINDOWS or sys.platform == "darwin"
WINDOWS_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]|[. ]$')
WINDOWS_RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\.|$)", re.IGNORECASE)


class RemoteError(Exception):
    """Kullanıcıya gösterilecek, Türkçe mesajlı hata."""


class AuthError(RemoteError):
    """Kullanıcı adı ya da şifre kabul edilmedi."""


class Cancelled(RemoteError):
    """Kullanıcı vazgeçti, hata mesajı gösterilmez."""


REASONS = (
    ("protocol banner", "Sunucu SFTP ile yanıt vermedi. Protokolü ve portu kontrol et."),
    ("tls required", "Sunucu şifreli bağlantı istiyor. Protokolü FTPS olarak seç."),
    ('command "auth"', "Sunucu FTPS desteklemiyor. SFTP dene ya da şifresiz FTP seç."),
    ("not empty", "Klasör boş değil."),
    ("no such|not found|not retrievable|not exist|cannot find", "Dosya veya klasör bulunamadı."),
    ("not a directory", "Bu bir klasör değil."),
    ("is a directory", "Bu bir klasör, dosya değil."),
    ("certificate verify", "Sunucunun sertifikası güvenilir değil."),
    ("wrong version|record layer|badstatusline", "Sunucu bu protokolle yanıt vermedi. Protokolü ve portu kontrol et."),
    ("permission|denied|not permitted", "Bu işlem için iznin yok."),
    ("exists", "Bu adda bir öğe zaten var."),
    ("too long", "Ad çok uzun."),
    ("no space|quota|disk full", "Hedefte yer kalmadı."),
    ("refused|unable to connect", "Sunucuya ulaşılamadı. Adresi ve portu kontrol et."),
    ("name or service|getaddrinfo|name resolution|nodename", "Sunucu adresi bulunamadı."),
    ("unreachable|no route", "Ağ bağlantısı yok."),
    ("timed out|timeout", "Sunucu yanıt vermiyor."),
    ("bad message", "Sunucu bunu açmadı. İznin olmayabilir ya da ad geçersiz."),
    ("failure", "Sunucu bu işlemi yapamadı."),
    ("broken pipe|reset|closed|dropped|incompleteread|eof|not connected", "Sunucu bağlantısı koptu."),
)


def find_server(host, port, seconds=8):
    """Sunucu adını IP adresine çevirir. Ayrı iş parçacığında bekler ki uzun sürerse vazgeçilebilsin."""
    answer = Future()

    def look():
        try:
            answer.set_result(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except Exception as e:
            answer.set_exception(e)

    Thread(target=look, daemon=True).start()
    try:
        return answer.result(seconds)
    except (OSError, UnicodeError) as e:
        raise RemoteError(f"Sunucu adresi bulunamadı: {host}\n"
                          "Yazımını kontrol et ya da 192.168.1.20 gibi IP adresini yaz.") from e


def dial(host, port):
    error = RemoteError(f"Sunucu adresi bulunamadı: {host}")
    for family, kind, protocol, _, address in find_server(host, port):
        sock = socket.socket(family, kind, protocol)
        try:
            sock.settimeout(TIMEOUT)
            sock.connect(address)
            return sock
        except OSError as e:
            sock.close()
            error = e
    raise error


def explain(error):
    """İngilizce sistem hatasını anlaşılır Türkçe mesaja çevirir."""
    text = f"{error} {type(error).__name__}".lower()
    for patterns, message in REASONS:
        if any(p in text for p in patterns.split("|")):
            return message
    return f"İşlem yapılamadı: {error}"


@dataclass(frozen=True)
class RemoteFile:
    """Sunucudaki bir dosya ya da klasör."""

    name: str
    is_dir: bool
    size: int = 0
    modified: datetime | None = None
    permissions: str = ""
    owner: str = ""
    downloadable: bool = True

    @property
    def is_link(self):
        return self.permissions.startswith("l")

    @property
    def mode(self):
        """'-rw-r--r--' yazısını 0o644 sayısına çevirir."""
        if len(self.permissions) != 10:
            return None
        flags = self.permissions[1:]
        mode = sum(1 << (8 - i) for i, c in enumerate(flags) if c in "rwxst")
        return mode | sum(bit for i, bit in ((2, 0o4000), (5, 0o2000), (8, 0o1000)) if flags[i] in "sStT")


def clean_listing(files):
    safe = (f for f in files if f.name not in ("", ".", "..") and "/" not in f.name)
    return sorted(safe, key=lambda f: (not f.is_dir, f.name.lower()))


def local_name(name):
    """Windows'ta yasak olan karakterleri ve adları değiştirir."""
    if not WINDOWS:
        return name
    name = WINDOWS_FORBIDDEN.sub("_", name)
    return f"_{name}" if WINDOWS_RESERVED.match(name) else name


def same_name(name):
    """Windows ve Mac'te 'Rapor' ile 'rapor' aynı dosyadır, karşılaştırmadan önce ikisini aynı yazıya çevirir."""
    return unicodedata.normalize("NFC", name).casefold() if CASE_BLIND else name


def numbered(name, used, is_dir=False, key=same_name):
    """Ad kullanılmışsa sonuna (2), (3) ekler ve adı kullanılmış sayar."""
    stem, ext = (name, "") if is_dir else os.path.splitext(name)
    number = 2
    while key(name) in used:
        name = f"{stem} ({number}){ext}"
        number += 1
    used.add(key(name))
    return name


def local_names(names):
    """Bir klasördeki adların bilgisayardaki karşılıkları. İki dosya aynı ada düşerse numara alır.
    Adı değişmeyenler önce gelir ki kendi adlarını korusunlar."""
    used = set()
    return {name: numbered(local_name(name), used)
            for name in sorted(names, key=lambda n: (local_name(n) != n, n))}


@contextmanager
def safe_target(local):
    """Önce .part dosyasına yazar, iş bitince asıl adını verir. Yarıda kalırsa eski dosya bozulmaz."""
    part = f"{local}.part"
    try:
        yield part
        os.replace(part, local)
    finally:
        if os.path.exists(part):
            os.remove(part)


class RemoteClient(ABC):
    """Her protokolün uyması gereken ortak arayüz (soyut sınıf). Ana pencere yalnızca bu metotları bilir,
    bu yüzden yeni protokol eklemek için arayüzü değiştirmek gerekmez."""

    can_chmod = True
    uses_keys = False
    needs_password = True
    uploads_whole = False

    def __init__(self, ask=None):
        self._ask = ask
        self.login = Login()

    def connect(self, host, port, user="", password=None, login=None):
        """Bağlanır. Şifre yanlışsa kullanıcıya yeniden sorar."""
        self.close()
        self.login = login or Login(user, password or "")
        if self._ask and not self._is_complete(host):
            self._ask_login(host, "Bağlanmak için giriş bilgileri gerekiyor.")
        while True:
            try:
                return self._open(host, port)
            except AuthError as e:
                self.close()
                if not self._ask:
                    raise
                self._ask_login(host, str(e))
            except BaseException:
                self.close()
                raise

    def _is_complete(self, host):
        login = self.login
        return bool(login.user) and (login.anonymous or bool(login.password) or not self.needs_password)

    def _ask_login(self, host, message):
        answer = self._ask("login", host=host, message=message, login=self.login, keys=self.uses_keys)
        if answer is None:
            raise Cancelled("Bağlantıdan vazgeçildi.")
        for name, value in answer.items():
            setattr(self.login, name, value)

    def _warn_plain(self, host, can_encrypt=False):
        if not self._ask or self.login.anonymous or self.login.plain_accepted:
            return False
        answer = self._ask("plain", host=host, can_encrypt=can_encrypt)
        if answer is None:
            raise Cancelled("Bağlantıdan vazgeçildi.")
        self.login.plain_accepted = True
        return answer == "encrypt"

    @abstractmethod
    def _open(self, host, port): ...

    @abstractmethod
    def close(self): ...

    @abstractmethod
    def home(self): ...

    @abstractmethod
    def list_dir(self, path): ...

    @abstractmethod
    def upload(self, local, remote, progress=None, offset=0): ...

    @abstractmethod
    def download(self, remote, local, progress=None, offset=0): ...

    @abstractmethod
    def mkdir(self, path): ...

    @abstractmethod
    def delete_file(self, path): ...

    @abstractmethod
    def delete_dir(self, path): ...

    @abstractmethod
    def rename(self, old, new): ...

    @abstractmethod
    def chmod(self, path, mode): ...

    def upload_new(self, local, remote, progress=None):
        self.upload(local, remote, progress)

    def replace(self, old, new):
        """Var olan dosyanın yerine koyar. Eskisini silmeden önce kenara alır, olmazsa geri koyar."""
        backup = f"{new}.{uuid.uuid4().hex[:8]}.eski"
        try:
            self.rename(new, backup)
        except RemoteError:
            return self.rename(old, new)
        try:
            self.rename(old, new)
        except RemoteError as e:
            try:
                self.rename(backup, new)
            except RemoteError:
                raise RemoteError(f"{e}\nEski dosya silinmedi, sunucudaki adı: "
                                  f"{posixpath.basename(backup)}") from e
            raise
        with suppress(RemoteError):
            self.delete_file(backup)

    def set_modified(self, path, timestamp):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
