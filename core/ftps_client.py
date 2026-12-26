"""FTPS: FTP'nin TLS ile şifrelenmiş hali. FTPClient'tan türer, yalnızca bağlantı kısmı farklıdır."""
import ftplib
import ssl
from contextlib import suppress

from core import trust
from core.ftp_client import FTPClient
from core.remote_client import TIMEOUT


class TLSSocket(ssl.SSLSocket):
    """Aktarım yarıda kesilince TLS bağlantısını düzgün kapatır, sunucu dosyayı böylece bırakır."""

    def __exit__(self, kind, *rest):
        if kind:
            with suppress(OSError, ValueError):
                self.settimeout(1)
                self.unwrap()
        super().__exit__(kind, *rest)


class TLSConnection(ftplib.FTP_TLS):
    """Veri bağlantısında da aynı TLS oturumunu ve aynı sertifikayı şart koşar."""

    trusted = None

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        try:
            conn = self.context.wrap_socket(conn, server_hostname=self.host, session=self.sock.session)
            if self.trusted and trust.fingerprint(conn) != self.trusted:
                raise ssl.SSLError("Veri bağlantısının sertifikası farklı.")
        except BaseException:
            conn.close()
            raise
        return conn, size


class FTPSClient(FTPClient):
    encrypted = True

    def __init__(self, ask=None, known_certs=trust.KNOWN_CERTS):
        super().__init__(ask)
        self._known_certs = known_certs

    def _greet(self, host, port):
        """Sertifika güvenilir değilse parmak izini kullanıcıya onaylatır."""
        try:
            return self._handshake(trust.checked_context(), host, port)
        except ssl.SSLCertVerificationError:
            ftp = self._handshake(trust.unchecked_context(), host, port)
        try:
            ftp.trusted = trust.fingerprint(ftp.sock)
            trust.check_certificate(self._ask, self.login, f"{host}:{port}", ftp.trusted, self._known_certs)
        except BaseException:
            ftp.close()
            raise
        return ftp

    @staticmethod
    def _handshake(context, host, port):
        context.sslsocket_class = TLSSocket
        ftp = TLSConnection(context=context, timeout=TIMEOUT)
        try:
            ftp.connect(host, port)
            ftp.auth()
        except BaseException:
            ftp.close()
            raise
        return ftp

    def _prepare(self, ftp):
        ftp.prot_p()
