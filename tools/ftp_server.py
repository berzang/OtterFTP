"""Deneme için FTP ve FTPS sunucusu (pyftpdlib)."""
import threading

from pyftpdlib.authorizers import DummyAuthorizer
from pyftpdlib.handlers import FTPHandler, TLS_FTPHandler
from pyftpdlib.ioloop import IOLoop
from pyftpdlib.servers import FTPServer

USER = PASSWORD = "demo"


def start_server(root, port=0, disabled=(), cert=None):
    base = TLS_FTPHandler if cert else FTPHandler

    class Handler(base):
        authorizer = DummyAuthorizer()
        proto_cmds = {k: v for k, v in base.proto_cmds.items() if k not in disabled}
        auth_failed_timeout = 0
        certfile = str(cert)
        tls_control_required = tls_data_required = True

    Handler.authorizer.add_user(USER, PASSWORD, str(root), perm="elradfmwMT")
    server = FTPServer(("127.0.0.1", port), Handler, ioloop=IOLoop())
    threading.Thread(target=server.serve_forever, kwargs={"handle_exit": False}, daemon=True).start()
    return server
