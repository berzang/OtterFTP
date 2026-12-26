"""QSettings ile kalıcı ayarlar: tema, pencere boyutu, son klasör."""
from PySide6.QtCore import QSettings

from core.config import CONFIG_DIR

PATH = CONFIG_DIR / "ayarlar.ini"


def _open():
    return QSettings(str(PATH), QSettings.Format.IniFormat)


def get(key):
    return _open().value(key)


def put(key, value):
    _open().setValue(key, value)
