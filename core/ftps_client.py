import ftplib
import ssl

from core import trust
from core.ftp_client import FTPClient
from core.remote_client import TIMEOUT


class TLSConnection(ftplib.FTP_TLS):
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
