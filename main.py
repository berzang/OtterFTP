"""Programın başladığı yer: Qt uygulamasını kurar, temayı yükler ve ana pencereyi açar."""
import os
import sys

from PySide6.QtCore import QLibraryInfo, QLocale, QTimer, QTranslator
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from core.config import APP_NAME
from ui import theme
from ui.icons import picture
from ui.main_window import MainWindow


class Translator(QTranslator):
    """Qt'nin Türkçe çevirisi. Tuş adlarını çevirmez, çünkü klavyede de Ctrl, Esc ve Del yazar."""

    def translate(self, context, *rest):
        return None if context == "QShortcut" else super().translate(context, *rest)


def restore_library_path():
    original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
    os.environ.pop("LD_LIBRARY_PATH", None)
    if original:
        os.environ["LD_LIBRARY_PATH"] = original


def main():
    if getattr(sys, "frozen", False) and sys.platform == "linux":
        restore_library_path()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    QLocale.setDefault(QLocale("tr_TR"))
    translator = Translator()
    if translator.load("qtbase_tr", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
    app.setWindowIcon(QIcon(picture("otter", 256)))
    theme.apply(theme.load())
    window = MainWindow()
    window.show()
    if "--self-test" in sys.argv:
        QTimer.singleShot(2000, app.quit)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
