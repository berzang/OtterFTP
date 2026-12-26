"""Program genelindeki sabitler: ad, Dropbox uygulama anahtarı (gizli değildir) ve ayar klasörü."""
from pathlib import Path

APP_NAME = "OtterFTP"
DROPBOX_KEY = "z0e7qfvfa4ujmdv"
CONFIG_DIR = Path.home() / ".config" / APP_NAME.lower()
