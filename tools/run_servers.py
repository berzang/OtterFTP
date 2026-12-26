"""Bütün deneme sunucularını bu bilgisayarda başlatır."""
import threading
from pathlib import Path

import paramiko

from tools import certificate, ftp_server, sftp_server, webdav_server

BASE = Path(__file__).resolve().parent.parent / "sandbox"


def main():
    root = BASE / "files"
    (root / "belgeler").mkdir(parents=True, exist_ok=True)
    (root / "merhaba.txt").write_text("Merhaba OtterFTP!\n", encoding="utf-8")
    key_file = BASE / "host_key"
    if not key_file.exists():
        paramiko.RSAKey.generate(2048).write_private_key_file(str(key_file))

    sftp_server.start_server(root, 2222, paramiko.RSAKey(filename=str(key_file)))
    ftp_server.start_server(root, 2121)
    cert = BASE / "cert.pem"
    ftp_server.start_server(root, 2122, cert=cert if cert.exists() else certificate.create(cert))
    webdav_server.start_server(root, 2180)
    print("SFTP: 127.0.0.1:2222   FTP: 127.0.0.1:2121   FTPS: 127.0.0.1:2122   "
          "WebDAV (HTTP): 127.0.0.1:2180   (demo / demo)", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
