"""Dropbox girişi (OAuth 2 + PKCE): izin tarayıcıda verilir, program şifreyi hiç görmez."""
import secrets
from base64 import urlsafe_b64encode
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from urllib.parse import parse_qs, urlencode, urlsplit

from core.remote_client import Cancelled, RemoteError

PORT = 53682
REDIRECT = f"http://localhost:{PORT}/"
AUTHORIZE = "https://www.dropbox.com/oauth2/authorize"
PAGE = """<!DOCTYPE html><meta charset="utf-8"><title>OtterFTP</title>
<body style="font:20px sans-serif;text-align:center;margin-top:20vh">{}"""


def challenge(verifier):
    """PKCE: gizli değerin özeti gönderilir, kendisi kod alınırken kanıt olarak kullanılır."""
    return urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")


def wait_for_answer(ask, url, state):
    """Tarayıcının yanıtını almak için bu bilgisayarda kısa süreli küçük bir web sunucusu açar."""
    arrived, answer = Event(), {}

    class Page(BaseHTTPRequestHandler):
        timeout = 10

        def do_GET(self):
            found = {name: values[0] for name, values in parse_qs(urlsplit(self.path).query).items()}
            ours = found.get("state") == state
            text = ("Giriş tamam. Bu sekmeyi kapatıp OtterFTP'ye dönebilirsin." if "code" in found
                    else "İzin verilmedi. Bu sekmeyi kapatabilirsin.") if ours else "Burada bir şey yok."
            self.send_response(200 if ours else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(PAGE.format(text).encode())
            if ours:
                answer.update(found)
                arrived.set()

        def log_message(self, *args):
            pass

    try:
        server = ThreadingHTTPServer(("localhost", PORT), Page)
    except OSError as e:
        raise RemoteError(f"Giriş için gereken {PORT} portu başka bir program tarafından kullanılıyor.") from e
    with server:
        Thread(target=server.serve_forever, args=(0.1,), daemon=True).start()
        try:
            ask("browser", url=url, arrived=arrived)
        finally:
            server.shutdown()
    return answer


def ask_code(ask, key):
    verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(16)
    url = f"{AUTHORIZE}?" + urlencode({
        "client_id": key, "response_type": "code", "redirect_uri": REDIRECT, "token_access_type": "offline",
        "code_challenge_method": "S256", "code_challenge": challenge(verifier), "state": state})
    code = wait_for_answer(ask, url, state).get("code")
    if not code:
        raise Cancelled("Bağlantıdan vazgeçildi.")
    return {"grant_type": "authorization_code", "code": code, "code_verifier": verifier,
            "redirect_uri": REDIRECT, "client_id": key}
