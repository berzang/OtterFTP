"""WebDAV ve Dropbox'ın ortak kullandığı indirme kodu."""
import http.client

from core.remote_client import RemoteError

BLOCK = 256 * 1024
LOST = (http.client.RemoteDisconnected, BrokenPipeError, ConnectionResetError, ConnectionAbortedError)


def receive(response, local, offset, progress):
    done = offset if response.status == 206 else 0
    total = done + response.length if response.length is not None else None
    with open(local, "ab" if done else "wb") as target:
        while block := response.read(BLOCK):
            target.write(block)
            done += len(block)
            if progress:
                progress(done, total or done)
    if total is not None and done != total:
        raise RemoteError("Dosya eksik indi.")
