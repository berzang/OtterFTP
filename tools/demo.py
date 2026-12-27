import shutil
from pathlib import Path

import paramiko
from PySide6.QtCore import QFile

from core import config

BASE = Path.home() / "OtterDemo"
LOCAL, REMOTE, OWN = BASE / "bilgisayar", BASE / "sunucu", BASE / "ayar"
BIG = "video.mp4"
TEXTS = {
    LOCAL / "rapor.txt": "Python dersi proje raporu\n",
    LOCAL / "notlar.txt": "Yeni notlar, bilgisayardaki sürüm\n",
    LOCAL / "proje/main.py": "print('merhaba')\n",
    LOCAL / "proje/resimler/logo.svg": "<svg xmlns='http://www.w3.org/2000/svg'/>\n",
    LOCAL / "fatura/ocak.txt": "Ocak faturası\n",
    REMOTE / "hosgeldin.txt": "Sunucuya hoş geldin\n",
    REMOTE / "site/index.html": "<h1>Merhaba</h1>\n",
}


def prepare():
    for folder in (LOCAL, REMOTE):
        (folder / BIG).unlink(missing_ok=True)
        for part in folder.glob("*.otterpart"):
            part.unlink()
        if folder.exists():
            QFile.moveToTrash(str(folder))
    shutil.rmtree(OWN, ignore_errors=True)
    OWN.mkdir(parents=True)
    for path, text in TEXTS.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    with open(LOCAL / BIG, "wb") as f:
        f.truncate(800 * 1024 * 1024)


def main():
    prepare()
    config.CONFIG_DIR = OWN

    from core import ssh_files
    ssh_files.SSH_DIR = OWN / "ssh"
    import main as app
    from storage import bookmarks
    from tools import certificate, ftp_server, sftp_server, webdav_server
    from ui import settings
    bookmarks.SERVICE = "otterdemo"

    sftp_server.start_server(REMOTE, 2222, paramiko.RSAKey.generate(2048))
    ftp_server.start_server(REMOTE, 2121)
    ftp_server.start_server(REMOTE, 2122, cert=certificate.create(OWN / "cert.pem"))
    webdav_server.start_server(REMOTE, 2180)
    settings.put("klasör", str(LOCAL))
    app.main()


if __name__ == "__main__":
    main()
