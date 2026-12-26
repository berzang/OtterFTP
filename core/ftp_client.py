"""FTP: Python'un kendi ftplib modülü ile şifresiz dosya aktarımı."""
import ftplib
import os
import re
import stat
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta, timezone

from core.remote_client import (TIMEOUT, AuthError, Cancelled, RemoteClient, RemoteError, RemoteFile,
                                clean_listing, explain, find_server)

BLOCK = 64 * 1024
ABORT_WAIT = 5
MONTHS = "JanFebMarAprMayJunJulAugSepOctNovDec"
LIST_LINE = re.compile(
    r"([-dl]\S{9})\S?\s+\d+\s+(\S+\s+\S+)\s+(\d+)\s+([A-Z][a-z]{2})\s+(\d+)\s+([\d:]+) (.+)")


@contextmanager
def translate_errors():
    """ftplib hatalarını programın kendi hatalarına çevirir."""
    try:
        yield
    except ftplib.error_perm as e:
        if str(e).startswith("530"):
            raise AuthError(f"Giriş başarısız: kullanıcı adı veya şifre yanlış. ({e})") from e
        raise RemoteError(explain(e)) from e
    except (*ftplib.all_errors, ValueError) as e:
        raise RemoteError(explain(e)) from e


def parse_mlsd(name, facts):
    """MLSD (yeni, düzenli liste komutu) yanıtını RemoteFile'a çevirir."""
    modified = None
    if "modify" in facts:
        utc = datetime.strptime(facts["modify"][:14], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        modified = utc.astimezone().replace(tzinfo=None)
    is_dir = facts.get("type", "").lower() in ("dir", "cdir", "pdir")
    permissions = ""
    if "unix.mode" in facts:
        permissions = stat.filemode(int(facts["unix.mode"], 8) | (stat.S_IFDIR if is_dir else stat.S_IFREG))
    owner = " ".join(facts[key] for key in ("unix.owner", "unix.group") if key in facts)
    return RemoteFile(name, is_dir, int(facts.get("size", 0)), modified, permissions, owner)


def parse_list(line, now=None):
    """Eski sunucuların LIST yanıtındaki 'ls -l' benzeri satırı çözer."""
    match = LIST_LINE.fullmatch(line)
    if not match:
        return None
    mode, owner, size, month, day, clock, name = match.groups()
    now = now or datetime.now()
    try:
        month = MONTHS.index(month) // 3 + 1
        if ":" in clock:
            modified = datetime(now.year, month, int(day), *map(int, clock.split(":")))
            if modified > now + timedelta(days=1):
                modified = modified.replace(year=now.year - 1)
        else:
            modified = datetime(int(clock), month, int(day))
    except ValueError:
        modified = None
    if mode[0] == "l":
        name = name.split(" -> ")[0]
    return RemoteFile(name, mode[0] == "d", int(size), modified, mode, " ".join(owner.split()))


class EncryptionChosen(RemoteError):
    """Kullanıcı FTP yerine FTPS'i seçti, bağlantı yeniden kurulmalı."""


class FTPClient(RemoteClient):
    encrypted = False

    def __init__(self, ask=None):
        super().__init__(ask)
        self._ftp = None

    def _open(self, host, port=21):
        find_server(host, port)
        login = self.login
        with translate_errors():
            ftp = self._ftp = self._greet(host, port)
            if not self.encrypted and self._warn_plain(host, "AUTH TLS" in self._features(ftp)):
                raise EncryptionChosen("Şifreli bağlantıya geçiliyor.")
            ftp.login(login.user, login.password)
            self._prepare(ftp)
            ftp.set_pasv(not login.active)
            features = self._features(ftp)
            with suppress(ftplib.Error):
                if "UTF8" in features:
                    ftp.sendcmd("OPTS UTF8 ON")
            with suppress(ftplib.Error):
                ftp.sendcmd("OPTS MLST type;size;modify;unix.mode;unix.owner;unix.group;")
            ftp.voidcmd("TYPE I")
            self.can_chmod = not login.anonymous and not self._is_windows(ftp)

    @staticmethod
    def _features(ftp):
        with suppress(ftplib.Error):
            return ftp.sendcmd("FEAT").upper()
        return ""

    @staticmethod
    def _is_windows(ftp):
        with suppress(ftplib.Error):
            return "WINDOWS" in ftp.sendcmd("SYST").upper()
        return False

    def _greet(self, host, port):
        ftp = ftplib.FTP(timeout=TIMEOUT)
        ftp.connect(host, port)
        return ftp

    def _prepare(self, ftp):
        pass

    def close(self):
        if self._ftp:
            self._ftp.close()
        self._ftp = None

    @property
    def _session(self):
        if self._ftp is None:
            raise RemoteError("Önce bir sunucuya bağlan.")
        return self._ftp

    def home(self):
        with translate_errors():
            return self._session.pwd()

    def list_dir(self, path):
        """Önce MLSD komutunu dener, sunucu bilmiyorsa LIST'e döner."""
        with translate_errors():
            try:
                return clean_listing(parse_mlsd(*entry) for entry in self._session.mlsd(path))
            except ftplib.error_perm as e:
                if str(e)[:3] not in ("500", "502"):
                    raise
            lines = []
            self._session.cwd(path)
            self._session.dir(lines.append)
            return clean_listing(filter(None, map(parse_list, lines)))

    def upload(self, local, remote, progress=None, offset=0):
        with translate_errors(), open(local, "rb") as f, self._drain_on_abort():
            f.seek(offset)
            step = self._counter(offset, os.path.getsize(local), progress)
            self._session.storbinary(f"STOR {remote}", f, BLOCK, step, offset or None)

    def download(self, remote, local, progress=None, offset=0):
        with translate_errors():
            self._session.voidcmd("TYPE I")
            step = self._counter(offset, self._session.size(remote) or 0, progress)
            with open(local, "ab" if offset else "wb") as f, self._drain_on_abort():
                self._session.retrbinary(f"RETR {remote}", lambda b: (f.write(b), step(b)),
                                         BLOCK, offset or None)

    @contextmanager
    def _drain_on_abort(self):
        """Aktarım yarıda kesilince sunucunun son yanıtını okur ki bağlantı kullanılabilir kalsın."""
        try:
            yield
        except (Cancelled, OSError):
            self._finish_abort()
            raise

    def _finish_abort(self):
        try:
            self._session.sock.settimeout(ABORT_WAIT)
            with suppress(ftplib.Error):
                self._session.voidresp()
            self._session.sock.settimeout(TIMEOUT)
        except (OSError, EOFError, AttributeError):
            self.close()

    @staticmethod
    def _counter(done, total, progress):

        def step(block):
            nonlocal done
            done += len(block)
            if progress:
                progress(done, total)
        return step

    def mkdir(self, path):
        with translate_errors():
            self._session.mkd(path)

    def delete_file(self, path):
        with translate_errors():
            self._session.delete(path)

    def delete_dir(self, path):
        with translate_errors():
            self._session.rmd(path)

    def rename(self, old, new):
        with translate_errors():
            self._session.rename(old, new)

    def replace(self, old, new):
        with translate_errors():
            try:
                self._session.rename(old, new)
            except ftplib.error_perm:
                self._session.delete(new)
                self._session.rename(old, new)

    def chmod(self, path, mode):
        with translate_errors():
            self._session.voidcmd(f"SITE CHMOD {mode:o} {path}")

    def set_modified(self, path, timestamp):
        with translate_errors():
            date = datetime.fromtimestamp(timestamp, timezone.utc)
            self._session.sendcmd(f"MFMT {date:%Y%m%d%H%M%S} {path}")
