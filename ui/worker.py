"""Ağ işlerini arka plan iş parçacığında çalıştırır, böylece pencere donmaz."""
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as NotYet

from PySide6.QtCore import QObject, Signal

from core.remote_client import Cancelled


class Worker(QObject):
    """Tek iş parçacıklı havuz. Sonucu Signal ile gönderir, çünkü Qt'de arayüze yalnızca
    ana iş parçacığı dokunabilir."""

    done = Signal(object, object)
    failed = Signal(str)
    question = Signal(str, dict, object)

    def __init__(self):
        super().__init__()
        self.ticket = 0
        self._stopped = False
        self._pool = ThreadPoolExecutor(max_workers=1)

    def run(self, job, on_done, on_late=None):
        self._pool.submit(self._execute, job, on_done, on_late, self.ticket)

    def _execute(self, job, on_done, on_late, ticket):
        try:
            result = job()
        except Exception as e:
            if ticket == self.ticket:
                self.failed.emit("" if isinstance(e, Cancelled) else str(e) or repr(e))
            return
        if ticket == self.ticket:
            self.done.emit(on_done, result)
        elif on_late:
            on_late(result)

    def abandon(self):
        """Bekleyen işten vazgeçer. Bilet (ticket) değiştiği için geç gelen sonuç dikkate alınmaz."""
        self.ticket += 1
        self._pool.shutdown(wait=False, cancel_futures=True)
        self._pool = ThreadPoolExecutor(max_workers=1)
        self.failed.emit("")

    def ask(self, kind, **info):
        """Arka plandan kullanıcıya soru sorar ve yanıt gelene kadar bekler."""
        answer = Future()
        self.question.emit(kind, info, answer)
        while not self._stopped:
            try:
                return answer.result(0.2)
            except NotYet:
                pass
        return None

    def silence(self):
        self._stopped = True

    def stop(self):
        self.silence()
        self._pool.shutdown(cancel_futures=True)
