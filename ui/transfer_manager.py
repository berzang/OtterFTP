"""Aktarım sırası: aktarımları arka planda tek tek yapar, bağlantı koparsa bir kez yeniden dener."""
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress

from PySide6.QtCore import QObject, Signal

from core.remote_client import AuthError, Cancelled, RemoteError, explain
from core.transfer import DONE, FAILED, RUNNING, STOPPED, WAITING, clean_up, run

RETRY_DELAY = 2


class TransferManager(QObject):
    """Aktarımların kendi bağlantısı vardır, böylece aktarım sürerken klasörlerde gezilebilir."""

    updated = Signal(object)
    finished = Signal(object)
    _ended = Signal(object)

    def __init__(self):
        super().__init__()
        self.items = []
        self._active = set()
        self._closed = False
        self._unreachable = set()
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1)
        self._client = self._connect = None
        self._ended.connect(self._on_ended)

    def is_active(self, t=None):
        return bool(self._active) if t is None else t in self._active

    def start(self, t):
        if t in self._active or t.state == DONE:
            return
        if t not in self.items:
            self.items.append(t)
        with self._lock:
            t.ticket += 1
            t.state, t.detail = WAITING, ""
            t.cancelled.clear()
        self._active.add(t)
        self.updated.emit(t)
        self._pool.submit(self._execute, t, t.ticket)

    def stop(self, t):
        if t not in self._active:
            return
        t.cancelled.set()
        with self._lock:
            waiting = t.state == WAITING
            if waiting:
                t.ticket += 1
                t.state = STOPPED
        if waiting:
            self._active.discard(t)
            self.updated.emit(t)

    def stop_all(self):
        for t in reversed(self.items):
            self.stop(t)

    def remove(self, t):
        if t in self._active:
            return
        self.items.remove(t)
        if t.partial:
            self._pool.submit(self._clean, t)

    def close(self):
        if self._closed:
            return
        self._closed = True
        self.stop_all()
        for t in self.items:
            self._pool.submit(self._clean, t)
        self._pool.submit(self._drop)
        self._pool.shutdown()

    def _execute(self, t, ticket):
        with self._lock:
            if ticket != t.ticket:
                return
            t.state = RUNNING
        state, detail = DONE, ""
        try:
            self._run(t)
            detail = t.detail
        except Cancelled:
            state = STOPPED
        except Exception as e:
            state, detail = FAILED, str(e) if isinstance(e, RemoteError) else explain(e)
            self._drop()
        t.state, t.detail = state, detail
        self._ended.emit(t)

    def _run(self, t):
        """Aktarımı çalıştırır. Bağlantı koptuysa yeniden bağlanıp bir kez daha dener."""
        try:
            return run(self._ready_client(t), t, self.updated.emit)
        except (Cancelled, AuthError):
            raise
        except Exception:
            if self._is_alive():
                raise
        self._drop()
        t.detail = "Bağlantı koptu, yeniden deneniyor"
        self.updated.emit(t)
        t.cancelled.wait(RETRY_DELAY)
        t.check()
        run(self._ready_client(t), t, self.updated.emit)

    def _is_alive(self):
        with suppress(Exception):
            self._client.home()
            return True
        return False

    def _on_ended(self, t):
        self._active.discard(t)
        self.updated.emit(t)
        self.finished.emit(t)

    def _ready_client(self, t):
        if self._client and self._connect is t.connect:
            with suppress(RemoteError):
                self._client.home()
                return self._client
        self._drop()
        self._client, self._connect = t.connect(), t.connect
        return self._client

    def _drop(self):
        if self._client:
            self._client.close()
        self._client = self._connect = None

    def _clean(self, t):
        client = None
        if t.partial and t.upload and t.connect not in self._unreachable:
            try:
                client = self._ready_client(t)
            except Exception:
                self._unreachable.add(t.connect)
        clean_up(client, t)
