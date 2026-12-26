"""Simgeler: SVG çizgilerinden üretilir, böylece renkleri temaya uyar."""
from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ui import theme

FOLDER = "M3 7a2 2 0 0 1 2-2h4l2.500 3H19a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"
PATHS = {
    "connect": "M9 15l6-6M10 6l2-2a5 5 0 0 1 7 7l-2 2M14 18l-2 2a5 5 0 0 1-7-7l2-2",
    "disconnect": "M12 4v8M7 6.500a8 8 0 1 0 10 0",
    "upload": "M12 16V4M7 9l5-5 5 5M4 20h16",
    "download": "M12 4v12M7 11l5 5 5-5M4 20h16",
    "stop": "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M9 9h6v6H9z",
    "resume": "M8 5l11 7-11 7z",
    "edit": "M4 20l1-5L16 4l4 4L9 19zM14 6l4 4",
    "pouch": "M5 9h14l-1 9a3 3 0 0 1-3 3H9a3 3 0 0 1-3-3zM8 9a4 4 0 0 1 8 0",
    "new_folder": FOLDER + "M12 11v5M9.500 13.500h5",
    "rename": "M5 8V5h14v3M12 5v14M9 19h6",
    "permissions": "M6 11h12v9H6zM8.500 11V8a3.500 3.500 0 0 1 7 0v3M12 14.500v2",
    "delete": "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5",
    "clear": "M6 6l12 12M18 6L6 18",
    "done": "M5 13l4 4L19 7",
    "refresh": "M20 11a8 8 0 1 0-2 6M20 5v6h-6",
    "moon": "M20 14A8 8 0 1 1 10 4a7 7 0 0 0 10 10z",
    "sun": "M12 8a4 4 0 1 0 0 8a4 4 0 1 0 0-8M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.500 1.500M17.500 17.500L19 19M19 5l-1.500 1.500M6.500 17.500L5 19",
    "search": "M10.500 4a6.500 6.500 0 1 0 0 13a6.500 6.500 0 1 0 0-13M15.500 15.500L20 20",
    "sync": "M4 9h14M14 5l4 4-4 4M20 15H6M10 11l-4 4 4 4",
    "up": "M12 19V6M6 12l6-6 6 6",
}
SYMBOLS = {
    "file": "",
    "text": "M8.500 12h7M8.500 15h7M8.500 18h4",
    "code": "M10 11.500l-2.500 3 2.500 3M14 11.500l2.500 3-2.500 3",
    "image": "M7.500 18l3.500-5 2.500 3 1.500-2 2 4zM8.800 10.800h.010",
    "media": "M10 11l5.500 3.500-5.500 3.500z",
    "archive": "M12 3.500v2M12 7.500v2M12 11.500v2M10.500 15.500h3v3h-3z",
}
KINDS = {
    ("text", "#1F7F79"): "txt md pdf doc docx odt rtf ppt pptx odp xls xlsx ods csv",
    ("code", "#2F6FB5"): "py js ts html css json xml yml yaml sh c cpp h java php sql ini conf",
    ("image", "#8450BE"): "png jpg jpeg gif svg webp bmp ico",
    ("media", "#C93E62"): "mp3 wav ogg flac mp4 mkv avi mov webm",
    ("archive", "#94552B"): "zip tar gz xz bz2 7z rar iso",
}
BY_SUFFIX = {suffix: kind for kind, names in KINDS.items() for suffix in names.split()}


def render(svg, size):
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg)).render(painter, QRectF(pixmap.rect()))
    painter.end()
    return pixmap


@lru_cache(maxsize=None)
def picture(name, width):
    return QPixmap(str(theme.ASSETS / f"{name}.png")).scaledToWidth(
        width, Qt.TransformationMode.SmoothTransformation)


@lru_cache(maxsize=None)
def _colored(name, color, disabled):
    def draw(c):
        return render(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{c}" '
            f'stroke-width="1.800" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="{PATHS[name]}"/></svg>'.encode(), 96)
    result = QIcon(draw(color))
    result.addPixmap(draw(disabled), QIcon.Mode.Disabled)
    return result


def icon(name, color="text"):
    return _colored(name, theme.current[color], theme.current["muted"])


@lru_cache(maxsize=None)
def _file_icon(kind, color):
    if kind == "folder":
        shape = f'<path d="{FOLDER}" fill="#BC8930"/><path d="M3 10h18v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" fill="#E2AB40"/>'
    else:
        shape = ('<path d="M6 2.500h8.500l4.500 4.500v14.500H6z" fill="#FFFFFF" stroke="#A8A19A" stroke-width="1.200"/>'
                 '<path d="M14.500 2.500v4.500h4.500" stroke="#A8A19A" stroke-width="1.200"/>'
                 f'<path d="{SYMBOLS[kind] or "M0 0"}" stroke="{color or "none"}" stroke-width="1.800"/>')
    return QIcon(render(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke-linecap="round" stroke-linejoin="round">{shape}</svg>'.encode(), 96))


def file_icon(name, is_dir):
    if is_dir:
        return _file_icon("folder", "")
    kind, color = BY_SUFFIX.get(name.rpartition(".")[2].lower(), ("file", ""))
    return _file_icon(kind, color)
