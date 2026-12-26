"""Bağlanırken arka plandan gelen soruları (giriş, parmak izi, şifresiz bağlantı) pencereyle sorar."""
import textwrap

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices

from ui import dialogs, settings
from ui.login_dialog import LoginDialog


def ask_login(parent, host, message, login, keys):
    dialog = LoginDialog(parent, host, message, login, keys)
    return dialog.answer() if dialog.exec() else None


def ask_host(parent, host, fingerprint, what, changed):
    text = f"Bu sunucunun {what} değişmiş" if changed else "Bu sunucu tanınmıyor"
    # Boşluksuz uzun yazı pencereye sığmayınca sonu kesilir, bu yüzden satırlara bölünür.
    lines = "\n".join(textwrap.wrap(fingerprint, 32))
    detail = f"{host}\n\nParmak izi:\n{lines}"
    if changed:
        detail += ("\n\nSunucu yeniden kurulduysa bu normaldir. Beklemiyorsan reddet: "
                   "araya giren biri sunucunun yerine geçmiş olabilir.")
    allowed, always = dialogs.ask_always(parent, text, detail, {"once": "İzin ver"}, "Reddet", danger=changed)
    return "always" if allowed and always else allowed


def ask_plain(parent, host, can_encrypt):
    key = f"şifresiz/{host}"
    if settings.get(key) == "1":
        return "continue"
    if can_encrypt:
        text = f"{host} şifreli bağlantıyı da destekliyor. Şifresiz devam edersen şifren ağda açık olarak gider."
        actions = {"encrypt": "FTPS'e geç", "continue": "Şifresiz devam et"}
    else:
        text = f"{host} sunucusuna şifren ve dosyaların açık olarak gidecek."
        actions = {"continue": "Devam et"}
    choice, always = dialogs.ask_always(parent, "Bu bağlantı şifresiz", text, actions, "Vazgeç",
                                        check="Bu sunucu için bir daha sorma")
    if choice == "continue" and always:
        settings.put(key, "1")
    return choice


def ask_secret(parent, title, text, hidden):
    return dialogs.ask_text(parent, title, text, hidden=hidden)


def ask_browser(parent, url, arrived):
    address = QUrl.fromEncoded(url.encode())
    choice = "again"
    while choice == "again":
        QDesktopServices.openUrl(address)
        choice = dialogs.wait(parent, "Tarayıcıda izin ver",
                              "Dropbox'ın giriş sayfası tarayıcında açıldı. Orada giriş yapıp izin verince "
                              "OtterFTP kendiliğinden bağlanır.", arrived.is_set, {"again": "Sayfayı yeniden aç"})
    parent.activateWindow()
    return choice


ANSWERS = {"login": ask_login, "host": ask_host, "plain": ask_plain, "secret": ask_secret, "browser": ask_browser}


def answer(parent, kind, info):
    return ANSWERS[kind](parent, **info)
