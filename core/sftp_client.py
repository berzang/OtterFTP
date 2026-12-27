"""SFTP: SSH üzerinden dosya aktarımı (paramiko kütüphanesi)."""
import os
import stat
from contextlib import contextmanager, suppress
from datetime import datetime

import paramiko

from core import ssh_files
from core.remote_client import (TIMEOUT, AuthError, Cancelled, RemoteClient, RemoteError, RemoteFile,
                                clean_listing, dial, explain)
from core.trust import confirm

BLOCK = 32 * 1024
WINDOW = 64 * BLOCK


def read_windows(source, start, size):
    """Birçok bloğu aynı anda ister. Tek tek beklemekten çok daha hızlıdır."""
    for window in range(start, size, WINDOW):
        end = min(window + WINDOW, size)
        yield from source.readv([(at, min(BLOCK, end - at)) for at in range(window, end, BLOCK)])


def userauth(first=b""):
    message = paramiko.Message()
    message.add_bytes(first)
    message.add_string("ssh-userauth")
    return message


class Transport(paramiko.Transport):
    # paramiko her giriş denemesinde "ssh-userauth" ister, katı sunucular ikincisinde bağlantıyı keser.
    _userauth_asked = False

    def _send_message(self, data):
        if data.asbytes() == userauth(paramiko.common.cMSG_SERVICE_REQUEST).asbytes():
            if self._userauth_asked:
                return self.auth_handler._parse_service_accept(paramiko.Message(userauth().asbytes()))
            self._userauth_asked = True
        super()._send_message(data)


@contextmanager
def translate_errors():
    """paramiko hatalarını programın kendi hatalarına çevirir."""
    try:
        yield
    except paramiko.AuthenticationException as e:
        raise AuthError("Giriş başarısız: kullanıcı adı veya şifre yanlış.") from e
    except (paramiko.SSHException, OSError, EOFError) as e:
        raise RemoteError(explain(e)) from e


class SFTPClient(RemoteClient):
    uses_keys = True
    needs_password = False

    def __init__(self, ask=None, known_hosts=None):
        super().__init__(ask)
        self._known_hosts = known_hosts or ssh_files.SSH_DIR / "known_hosts"
        self._transport = self._sftp = None

    def _is_complete(self, host):
        self.login.user = self.login.user or ssh_files.ssh_config(host).get("user", "")
        return super()._is_complete(host)

    def _open(self, host, port=22):
        config = ssh_files.ssh_config(host)
        host = config.get("hostname", host)
        if port == 22:
            port = int(config.get("port", port))
        with translate_errors():
            self._transport = Transport(dial(host, port))
            self._transport.banner_timeout = self._transport.auth_timeout = TIMEOUT
            self._check_host(self._transport, host if port == 22 else f"[{host}]:{port}")
            self._authenticate(self._transport, config)
            self._sftp = paramiko.SFTPClient.from_transport(self._transport)
            self._sftp.get_channel().settimeout(TIMEOUT)
            self._transport.set_keepalive(TIMEOUT)
            self.can_chmod = "for_Windows" not in self._transport.remote_version

    def _check_host(self, transport, name):
        """Sunucunun anahtarı tanıdık mı bakar, değilse kullanıcıya sorar (araya girme saldırısına karşı)."""
        known = ssh_files.known_keys(name, (self._known_hosts, ssh_files.OWN_KNOWN_HOSTS))
        kinds = {key.get_name() for key in known}
        options = transport.get_security_options()
        options.key_types = sorted(options.key_types, key=lambda kind: not (
            kind in kinds or "ssh-rsa" in kinds and kind.startswith("rsa-")))
        transport.start_client(timeout=TIMEOUT)
        key = transport.get_remote_server_key()
        if key not in known and confirm(self._ask, self.login, name, key.fingerprint, "anahtarı",
                                        key.get_name() in kinds):
            with suppress(OSError):
                ssh_files.remember_key(name, key, self._known_hosts)

    def _authenticate(self, transport, config):
        """Sunucunun izin verdiği giriş yollarını dener: SSH anahtarı, şifre, soru-cevap."""
        login = self.login
        if not login.user:
            raise AuthError("Kullanıcı adını yaz.")
        try:
            transport.auth_none(login.user)
            return
        except paramiko.BadAuthenticationType as e:
            allowed = e.allowed_types
        ways = {"publickey": self._try_keys, "password": self._try_password,
                "keyboard-interactive": self._try_questions}
        order = ["password", "publickey", "keyboard-interactive"] if login.password else ["publickey"]
        passed = False
        while way := next((name for name in order if name in allowed), None):
            order.remove(way)
            left = ways[way](transport, config)
            if transport.is_authenticated():
                return
            if not transport.is_active():
                break
            if left:
                allowed, passed = left, True
                order += [name for name in ways if name not in order and name != way]
        if passed and not login.password:
            raise AuthError("Anahtar kabul edildi, ama sunucu şifre de istiyor.")
        if login.password:
            raise AuthError("Giriş başarısız: kullanıcı adı veya şifre yanlış.")
        if login.key:
            raise AuthError("Sunucu bu SSH anahtarını kabul etmedi.")
        raise AuthError(f"{login.user} için şifreni yaz ya da SSH anahtarını seç.")

    def _try_password(self, transport, config):
        if not self.login.password:
            return None
        with suppress(paramiko.AuthenticationException):
            return transport.auth_password(self.login.user, self.login.password, fallback=False)

    def _try_keys(self, transport, config):
        for key in self._keys(config):
            try:
                return transport.auth_publickey(self.login.user, key)
            except paramiko.AuthenticationException:
                if not transport.is_active():
                    return None

    def _keys(self, config):
        chosen = [self.login.key] if self.login.key else [
            path for path in config.get("identityfile", ()) if os.path.exists(path)]
        for path in chosen:
            yield self._load_key(path)
        if config.get("identitiesonly", "no").lower() == "yes":
            return
        agent = paramiko.Agent()
        try:
            yield from agent.get_keys()
        finally:
            agent.close()
        if not chosen and not self.login.password:
            for path in ssh_files.default_keys():
                with suppress(TypeError, ValueError, OSError, paramiko.SSHException):
                    yield paramiko.PKey.from_path(path)

    def _load_key(self, path):
        path = path.removesuffix(".pub")
        name = os.path.basename(path)
        try:
            return paramiko.PKey.from_path(path)
        except TypeError:
            pass
        except OSError as e:
            raise RemoteError(f"SSH anahtarı açılamadı: {path}") from e
        except (ValueError, paramiko.SSHException) as e:
            raise RemoteError(f"Bu dosya okunabilen bir SSH anahtarı değil: {name}\n"
                              "PuTTY (.ppk) anahtarını önce PuTTYgen ile OpenSSH biçimine çevir.") from e
        text = f"{name} anahtarı şifreli. Anahtarın parolasını yaz."
        while True:
            if not self.login.passphrase:
                self.login.passphrase = self._ask_secret("SSH anahtarı", text)
            try:
                return paramiko.PKey.from_path(path, self.login.passphrase.encode())
            except ValueError:
                self.login.passphrase = ""
                text = f"Parola yanlış. {name} anahtarının parolasını yaz."
            except paramiko.SSHException as e:
                raise RemoteError(f"Bu anahtar biçimi desteklenmiyor: {name}") from e

    def _ask_secret(self, title, text, hidden=True):
        answer = self._ask("secret", title=title, text=text, hidden=hidden) if self._ask else None
        if answer is None:
            raise Cancelled("Bağlantıdan vazgeçildi.")
        return answer

    def _try_questions(self, transport, config):
        password, stopped = self.login.password, []

        def reply(title, instructions, fields):
            nonlocal password
            answers = []
            for text, visible in fields:
                if password and not visible:
                    answers.append(password)
                    password = ""
                    continue
                try:
                    answers.append(self._ask_secret(title or "Sunucu soruyor", f"{instructions}\n{text}".strip(),
                                                    not visible))
                except Cancelled as e:
                    stopped.append(e)
                    return []
            return answers

        transport.auth_timeout = 600
        try:
            return transport.auth_interactive(self.login.user, reply)
        except paramiko.AuthenticationException:
            if stopped:
                raise stopped[0] from None
        finally:
            transport.auth_timeout = TIMEOUT

    def close(self):
        if self._transport:
            self._transport.close()
        self._transport = self._sftp = None

    @property
    def _session(self):
        if self._sftp is None:
            raise RemoteError("Önce bir sunucuya bağlan.")
        return self._sftp

    def home(self):
        with translate_errors():
            return self._session.normalize(".")

    def list_dir(self, path):
        with translate_errors():
            return clean_listing(self._to_file(path, a) for a in self._session.listdir_attr(path))

    def _to_file(self, folder, attr):
        mode = attr.st_mode or 0
        is_dir = stat.S_ISDIR(mode)
        if stat.S_ISLNK(mode):
            try:
                target = self._session.stat(f"{folder.rstrip('/')}/{attr.filename}")
                is_dir = stat.S_ISDIR(target.st_mode or 0)
            except OSError:
                pass
        modified = datetime.fromtimestamp(attr.st_mtime) if attr.st_mtime else None
        details = getattr(attr, "longname", "").split()
        return RemoteFile(attr.filename, is_dir, attr.st_size or 0, modified, stat.filemode(mode) if mode else "",
                          " ".join(details[2:4]) if len(details) > 8 else "")

    def upload(self, local, remote, progress=None, offset=0):
        with translate_errors(), open(local, "rb") as source:
            total = os.path.getsize(local)
            source.seek(offset)
            with self._session.open(remote, "r+b" if offset else "wb") as target:
                target.seek(offset)
                target.set_pipelined(True)
                size = self._copy(iter(lambda: source.read(BLOCK), b""), target, offset, total, progress)
            if self._session.stat(remote).st_size != size:
                raise RemoteError("Dosya sunucuya eksik yazıldı.")

    def download(self, remote, local, progress=None, offset=0):
        with translate_errors(), self._session.open(remote, "rb") as source:
            size = source.stat().st_size
            with open(local, "ab" if offset else "wb") as target:
                if self._copy(read_windows(source, offset, size), target, offset, size, progress) != size:
                    raise RemoteError("Dosya eksik indi.")

    @staticmethod
    def _copy(blocks, target, done, total, progress):
        for block in blocks:
            target.write(block)
            done += len(block)
            if progress:
                progress(done, total)
        return done

    def mkdir(self, path):
        with translate_errors():
            self._session.mkdir(path)

    def delete_file(self, path):
        with translate_errors():
            self._session.remove(path)

    def delete_dir(self, path):
        with translate_errors():
            self._session.rmdir(path)

    def rename(self, old, new):
        with translate_errors():
            self._session.rename(old, new)

    def replace(self, old, new):
        """Var olan dosyanın üzerine taşır. Sunucu bunu desteklemiyorsa ortak yolu kullanır."""
        with translate_errors():
            try:
                self._session.posix_rename(old, new)
            except OSError:
                super().replace(old, new)

    def chmod(self, path, mode):
        with translate_errors():
            self._session.chmod(path, mode)

    def set_modified(self, path, timestamp):
        with translate_errors():
            self._session.utime(path, (timestamp, timestamp))
