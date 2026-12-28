"""Aktarımın kalbi: önce adımları planlar (plan), sonra sırayla uygular (run)."""
import os
import posixpath
import re
import threading
import time
import uuid
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime

from core.remote_client import AuthError, Cancelled, RemoteError, explain, local_names, same_name

WAITING, RUNNING, DONE, STOPPED, FAILED = "Bekliyor", "Aktarılıyor", "Tamamlandı", "Durduruldu", "Hata"
PART = ".otterpart"
CLEAN_UP_TIME = 2
NEW, CHANGED, CONFLICT = "Yeni", "Değişmiş", "Hedefteki daha yeni"
OVERWRITE, COMPARE, RENAME, RENAME_OLD, SKIP = "overwrite", "compare", "rename", "rename_old", "skip"
VERSION_CONTROL = (r"\.DS_Store|\.svn|CVS|\.git|\.bzr|\.bzrignore|\.bzrtags|\.hg|\.hgignore|\.hgtags|.*~\..*")
IGNORED_UPLOADS = re.compile(rf"{VERSION_CONTROL}|\._.*|\.gitignore|\.gitattributes")
IGNORED_DOWNLOADS = re.compile(rf"{VERSION_CONTROL}|RCS|SCCS|_darcs|\.file-segments")


@dataclass(eq=False)
class Transfer:
    """Sıradaki bir aktarım: kaynak, hedef, durum ve yüzde."""

    upload: bool
    source: str
    target: str
    connect: object = None
    state: str = WAITING
    percent: int = 0
    detail: str = ""
    ticket: int = 0
    finished: set = field(default_factory=set)
    partial: dict = field(default_factory=dict)
    only: set | None = None
    ignored: set = field(default_factory=set)
    online_only: set = field(default_factory=set)
    failed: dict = field(default_factory=dict)
    action: str = OVERWRITE
    discard: object = None
    cancelled: threading.Event = field(default_factory=threading.Event)
    suffix: str = field(default_factory=lambda: f".{uuid.uuid4().hex[:8]}{PART}")

    @property
    def name(self):
        name = (os.path if self.upload else posixpath).basename(self.source)
        return name if self.only is None else f"Eşitleme: {name or self.source}"

    def check(self):
        if self.cancelled.is_set():
            raise Cancelled("Aktarım durduruldu.")

    def resume_offset(self, step, part):
        """Kaçıncı bayttan devam edileceğini söyler. Kaynak dosya değiştiyse baştan başlatır."""
        record = part, (step.size, step.version)
        resumable = self.partial.get(step.source) == record and step.part_size <= step.size
        self.partial[step.source] = record
        return step.part_size if resumable else 0


@dataclass(frozen=True)
class Step:
    """Planın tek bir adımı: bir dosyayı aktar ya da bir klasörü oluştur."""

    source: str
    target: str
    size: int = 0
    version: object = None
    is_dir: bool = False
    old: object = None
    part_size: int = 0
    mode: int | None = None


@contextmanager
def skip_refused(client, t, path):
    """Klasördeki bir öğe aktarılamazsa (izin yok gibi) onu not eder ve kalanlarla devam edilir.
    Bağlantı koptuysa, yer kalmadıysa ya da aktarılan tek öğe buysa hata olduğu gibi yükselir."""
    try:
        yield
    except (Cancelled, AuthError):
        raise
    except (RemoteError, OSError) as e:
        message = str(e) if isinstance(e, RemoteError) else explain(e)
        if path == t.source or message.endswith("yer kalmadı."):
            raise
        client.home()
        t.failed[path] = message
        if path in t.partial:
            part, _ = t.partial.pop(path)
            with suppress(RemoteError, OSError):
                (client.delete_file if t.upload else os.remove)(part)


def listing(client, folder):
    return {f.name: f for f in client.list_dir(folder)}


def plan_upload(client, t, local, remote, siblings):
    """Gönderilecekleri klasörlerin içine girerek (özyineleme) adım adım listeler."""
    t.check()
    name = posixpath.basename(remote)
    old = siblings.get(name)
    is_dir = os.path.isdir(local)
    if old and old.is_dir != is_dir:
        raise RemoteError(f"Hedefte aynı adda başka türde bir öğe var: {name}")
    if not is_dir:
        info, part = os.stat(local), siblings.get(name + t.suffix)
        yield Step(local, remote, info.st_size, info.st_mtime_ns, old=old, part_size=part.size if part else 0)
        return
    yield Step(local, remote, is_dir=True, old=old)
    yield from plan_upload_inside(client, t, local, remote, listing(client, remote) if old else {})


def plan_upload_inside(client, t, local, remote, children):
    with os.scandir(local) as entries:
        for entry in sorted(entries, key=lambda e: e.name):
            if IGNORED_UPLOADS.fullmatch(entry.name):
                t.ignored.add(entry.path)
                continue
            wanted = entry.is_file() or entry.is_dir(follow_symlinks=False)
            if wanted and not entry.name.endswith(PART):
                with skip_refused(client, t, entry.path):
                    yield from plan_upload(client, t, entry.path, posixpath.join(remote, entry.name), children)


def plan_download(client, t, remote, local, info):
    """İndirilecekleri klasörlerin içine girerek (özyineleme) adım adım listeler."""
    t.check()
    if os.path.isfile(local) if info.is_dir else os.path.isdir(local):
        raise RemoteError(f"Hedefte aynı adda başka türde bir öğe var: {info.name}")
    if not info.is_dir:
        part = local + t.suffix
        yield Step(remote, local, info.size, info.modified, mode=None if info.is_link else info.mode,
                   part_size=os.path.getsize(part) if os.path.exists(part) else 0)
        return
    yield Step(remote, local, is_dir=True, mode=None if info.is_link else info.mode)
    yield from plan_download_inside(client, t, remote, local)


def plan_download_inside(client, t, remote, local):
    files = client.list_dir(remote)
    names = local_names(f.name for f in files)
    for f in files:
        if IGNORED_DOWNLOADS.fullmatch(f.name):
            t.ignored.add(posixpath.join(remote, f.name))
        elif not f.downloadable:
            t.online_only.add(posixpath.join(remote, f.name))
        elif not (f.is_dir and f.is_link) and not f.name.endswith(PART):
            path = posixpath.join(remote, f.name)
            with skip_refused(client, t, path):
                yield from plan_download(client, t, path, os.path.join(local, names[f.name]), f)


def upload_step(client, t, step, progress):
    """Bir adımı gönderir: önce geçici ada yükler, bitince asıl adını verir."""
    if step.is_dir:
        if not step.old:
            client.mkdir(step.target)
        return
    if client.uploads_whole or step.old and step.old.is_link:
        (client.upload if step.old else client.upload_new)(step.source, step.target, progress)
        return
    part = step.target + t.suffix
    client.upload(step.source, part, progress, t.resume_offset(step, part))
    if step.old and step.old.mode is not None:
        with suppress(RemoteError):
            client.chmod(part, step.old.mode)
    with suppress(RemoteError):
        client.set_modified(part, step.version // 10 ** 9)
    client.replace(part, step.target)


def keep_mode(path, mode, least):
    if mode is not None:
        with suppress(OSError):
            os.chmod(path, mode & 0o777 | least)


def download_step(client, t, step, progress):
    """Bir adımı indirir: önce geçici dosyaya yazar, bitince asıl adını verir."""
    if step.is_dir:
        if not os.path.isdir(step.target):
            os.makedirs(step.target)
            keep_mode(step.target, step.mode, 0o700)
        return
    part = step.target + t.suffix
    client.download(step.source, part, progress, t.resume_offset(step, part))
    if step.version:
        with suppress(OSError):
            os.utime(part, (step.version.timestamp(),) * 2)
    keep_mode(part, step.mode, 0o600)
    if t.discard and os.path.exists(step.target):
        t.discard(step.target)
    os.replace(part, step.target)


def save(client, local, remote):
    """Editörde değişen dosyayı sunucudakinin yerine koyar."""
    old = listing(client, posixpath.dirname(remote)).get(posixpath.basename(remote))
    if client.uploads_whole or old and old.is_link:
        return client.upload(local, remote)
    part = f"{remote}.{uuid.uuid4().hex[:8]}{PART}"
    try:
        client.upload(local, part)
        if old and old.mode is not None:
            with suppress(RemoteError):
                client.chmod(part, old.mode)
        client.replace(part, remote)
    except BaseException:
        with suppress(RemoteError):
            client.delete_file(part)
        raise


def target_info(t, step):
    if t.upload:
        if step.old is None:
            return None
        return step.old.size, step.old.modified.timestamp() if step.old.modified else None
    try:
        info = os.stat(step.target)
    except FileNotFoundError:
        return None
    return info.st_size, info.st_mtime


def difference(t, step):
    """Kaynak ile hedefi tarih ve boyuta göre karşılaştırır: yeni, değişmiş, çakışma ya da aynı (None)."""
    target = target_info(t, step)
    if target is None:
        return NEW
    if step.is_dir:
        return None
    size, target_time = target
    if step.version is None or target_time is None:
        return CHANGED if step.size != size else None
    source_time = step.version / 1e9 if t.upload else step.version.timestamp()
    if source_time > target_time + 1:
        return CHANGED
    return CONFLICT if step.size != size else None


def split_name(name, is_dir):
    return (name, "") if is_dir else os.path.splitext(name)


def free_name(name, taken, is_dir, key=str):
    stem, ext = split_name(name, is_dir)
    number = 1
    while key(f"{stem}-{number}{ext}") in taken:
        number += 1
    return f"{stem}-{number}{ext}"


def dated_name(name, taken, is_dir, key=str):
    stem, ext = split_name(name, is_dir)
    dated = f"{stem} ({datetime.now():%d.%m.%Y %H.%M.%S}){ext}"
    return free_name(dated, taken, is_dir, key) if key(dated) in taken else dated


def settle_name(client, t):
    """'Yeni adla aktar' ve 'Eskisinin adını değiştir' seçeneklerini uygular."""
    if t.action not in (RENAME, RENAME_OLD):
        return
    path, key = (posixpath, str) if t.upload else (os.path, same_name)
    folder, name = path.split(t.target)
    if t.upload:
        files = listing(client, folder)
        is_dir = name in files and files[name].is_dir
    else:
        files, is_dir = os.listdir(folder), os.path.isdir(t.target)
    taken = set(map(key, files))
    if key(name) in taken:
        if t.action == RENAME:
            is_dir = os.path.isdir(t.source) if t.upload else is_dir
            t.target = path.join(folder, free_name(name, taken, is_dir, key))
        else:
            (client.rename if t.upload else os.rename)(
                t.target, path.join(folder, dated_name(name, taken, is_dir, key)))
    t.action = OVERWRITE


def wanted(t, step):
    """Bu adım, kullanıcının seçimine göre aktarılmalı mı?"""
    if t.only is not None:
        return step.source in t.only
    if step.is_dir or t.action == OVERWRITE:
        return True
    target = target_info(t, step)
    if t.action == SKIP:
        return target is None
    if target and not target[0]:
        return step.size > 0
    return difference(t, step) in (NEW, CHANGED)


def plan(client, t):
    if t.only is not None:
        if t.upload:
            return plan_upload_inside(client, t, t.source, t.target, listing(client, t.target))
        return plan_download_inside(client, t, t.source, t.target)
    if t.upload:
        return plan_upload(client, t, t.source, t.target, listing(client, posixpath.dirname(t.target)))
    info = listing(client, posixpath.dirname(t.source)).get(t.name)
    if info is None:
        raise RemoteError("Dosya veya klasör bulunamadı.")
    return plan_download(client, t, t.source, t.target, info)


def run(client, t, notify):
    """Aktarımı baştan sona yürütür. notify, ekrandaki yüzdeyi güncellemek için çağrılır."""
    t.detail = "Hazırlanıyor"
    t.failed.clear()
    notify(t)
    settle_name(client, t)
    found = list(plan(client, t))
    steps = [step for step in found if wanted(t, step)]
    skipped = 0 if t.only is not None else sum(
        not step.is_dir and step.source not in t.finished for step in found) - sum(
        not step.is_dir and step.source not in t.finished for step in steps)
    total = sum(step.size for step in steps)
    files = sum(not step.is_dir for step in steps)
    done = number = 0

    def progress(current, _=None):
        t.check()
        percent = min(100, (done + current) * 100 // total) if total else 0
        if percent != t.percent:
            t.percent = percent
            notify(t)

    for step in steps:
        number += not step.is_dir
        if step.source not in t.finished:
            name = posixpath.basename(step.target if t.upload else step.source)
            t.detail = f"{name} ({number}/{files})" if files > 1 and not step.is_dir else ""
            progress(0)
            notify(t)
            with skip_refused(client, t, step.source):
                (upload_step if t.upload else download_step)(client, t, step, progress)
                t.partial.pop(step.source, None)
                t.finished.add(step.source)
        done += step.size
    if t.failed:
        path, message = next(iter(t.failed.items()))
        raise RemoteError(f"{len(t.failed)} öğe aktarılamadı, kalanlar tamam. "
                          f"{(os.path if t.upload else posixpath).basename(path)}: {message}")
    notes = []
    if skipped:
        notes.append(f"{skipped} dosya atlandı")
    if t.ignored:
        notes.append(f"{len(t.ignored)} sistem öğesi atlandı (.git gibi)")
    if t.online_only:
        notes.append(f"{len(t.online_only)} belge indirilemedi, yalnızca sitede açılıyor")
    t.percent, t.detail = 100, ", ".join(notes)


def delete_tree(client, path, is_dir):
    """Klasörü içindekilerle siler. Çoğu protokol yalnızca boş klasörü sildiği için önce içi boşaltılır."""
    if is_dir:
        try:
            client.delete_file(path)
            return
        except RemoteError:
            pass
        for f in client.list_dir(path):
            delete_tree(client, posixpath.join(path, f.name), f.is_dir)
        client.delete_dir(path)
    else:
        client.delete_file(path)


def new_mode(file, bits, mask, inside=False):
    old = file.mode if file.mode is not None else 0o755 if file.is_dir else 0o644
    if inside and not file.is_dir:
        bits &= old | ~0o111
    return old & ~mask | bits & mask


def change_mode(client, path, file, bits, mask=0o777, recursive=False, inside=False):
    """İzinleri değiştirir, istenirse klasörün içindekilere de uygular."""
    mode = new_mode(file, bits, mask, inside)
    deeper = recursive and file.is_dir and not file.is_link
    stays_open = mode & 0o500 == 0o500
    if stays_open or not deeper:
        client.chmod(path, mode)
    if deeper:
        for f in client.list_dir(path):
            if not f.is_link:
                change_mode(client, posixpath.join(path, f.name), f, bits, mask, True, True)
        if not stays_open:
            client.chmod(path, mode)


def delete_part(client, part):
    """Sunucudaki yarım dosyayı siler. Sunucu dosyayı hemen bırakmayabilir (Windows), o yüzden kısa süre dener."""
    end = time.monotonic() + CLEAN_UP_TIME
    while True:
        try:
            return client.delete_file(part)
        except (RemoteError, OSError):
            if time.monotonic() >= end:
                return
            time.sleep(0.1)


def clean_up(client, t):
    """Yarım kalan geçici dosyaları siler."""
    for part, _ in t.partial.values():
        if t.upload:
            if client:
                delete_part(client, part)
        else:
            with suppress(OSError):
                os.remove(part)
    t.partial.clear()
