import logging
from logging.handlers import RotatingFileHandler
import os
import shutil
import subprocess
import sys
import tempfile

from lmb import APP_VERSION

CONFIG_FILE = "bot_settings.json"
SESSION_FILE = "playback_session.json"
LOG_FILE_NAME = "local_music_bot.log"
LOG_MAX_BYTES = 2 * 1024 * 1024
LOG_BACKUP_COUNT = 5
_file_logging_initialized = False


def app_base_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resource_path(relative_name: str) -> str:
    """Возвращает путь к файлу рядом с .exe или рядом с корневым скриптом."""
    base = app_base_dir()
    return os.path.join(base, relative_name) if relative_name else base


def resolve_icon_path() -> str:
    """icon.ico: рядом с .exe или из распаковки PyInstaller onefile (sys._MEIPASS)."""
    name = "icon.ico"
    if getattr(sys, "frozen", False):
        exe_side = os.path.join(os.path.dirname(sys.executable), name)
        if os.path.isfile(exe_side):
            return exe_side
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            bundled = os.path.join(meipass, name)
            if os.path.isfile(bundled):
                return bundled
        return exe_side
    return os.path.join(app_base_dir(), name)


def ensure_app_file_logging() -> logging.Logger:
    """Один раз настраивает RotatingFileHandler рядом с exe/скриптом."""
    global _file_logging_initialized
    logger = logging.getLogger("LocalMusicBot")
    if _file_logging_initialized:
        return logger
    _file_logging_initialized = True
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    try:
        path = resource_path(LOG_FILE_NAME)
        fh = RotatingFileHandler(
            path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8"
        )
        fh.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
        )
        logger.addHandler(fh)
        discord_logger = logging.getLogger("discord")
        discord_logger.setLevel(logging.WARNING)
        discord_logger.addHandler(fh)
    except Exception:
        pass
    return logger


def find_ffmpeg() -> str:
    candidates = []
    script_dir = resource_path("")
    for rel in [
        os.path.join("node_modules", "ffmpeg-static", "ffmpeg.exe"),
        os.path.join("node_modules", "ffmpeg-static", "ffmpeg"),
        os.path.join("..", "node_modules", "ffmpeg-static", "ffmpeg.exe"),
        os.path.join("..", "node_modules", "ffmpeg-static", "ffmpeg"),
    ]:
        candidates.append(os.path.normpath(os.path.join(script_dir, rel)))

    try:
        kwargs = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        result = subprocess.run(
            ["node", "-e", "process.stdout.write(require('ffmpeg-static'))"],
            capture_output=True,
            text=True,
            timeout=3,
            **kwargs,
        )
        if result.returncode == 0 and result.stdout.strip():
            node_path = result.stdout.strip()
            if os.path.isfile(node_path):
                return node_path
    except Exception:
        pass

    for name in ["ffmpeg.exe", "ffmpeg"]:
        candidates.append(resource_path(name))

    for path in candidates:
        if os.path.isfile(path):
            return path

    found = shutil.which("ffmpeg")
    if found:
        return found

    return "ffmpeg"


def set_taskbar_icon(icon_path: str):
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from PyQt6.QtGui import QPixmap

        app_id = f"LocalMusicBot.App.{APP_VERSION}"
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)

        if not os.path.isfile(icon_path):
            return None

        pixmap = QPixmap(icon_path)
        if pixmap.isNull():
            return None

        tmp = tempfile.NamedTemporaryFile(suffix=".ico", delete=False)
        tmp_path = tmp.name
        tmp.close()
        pixmap.save(tmp_path, "ICO")

        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x00000010

        hicon_big = ctypes.windll.user32.LoadImageW(
            None, tmp_path, IMAGE_ICON, 256, 256, LR_LOADFROMFILE
        )
        hicon_small = ctypes.windll.user32.LoadImageW(
            None, tmp_path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE
        )

        try:
            os.unlink(tmp_path)
        except Exception:
            pass

        return (hicon_big, hicon_small)
    except Exception:
        return None


def apply_taskbar_icon(hwnd: int, icons) -> None:
    if sys.platform != "win32" or not icons:
        return
    try:
        import ctypes

        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1
        hicon_big, hicon_small = icons
        if hicon_big:
            ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, hicon_big)
        if hicon_small:
            ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, hicon_small)
    except Exception:
        pass


def reveal_file_in_explorer(file_path: str) -> None:
    norm_path = os.path.abspath(os.path.normpath(file_path.replace("/", os.sep)))
    if not os.path.exists(norm_path):
        raise FileNotFoundError(norm_path)
    if sys.platform == "win32":
        if os.path.isdir(norm_path):
            os.startfile(norm_path)
            return
        try:
            import ctypes
            from ctypes import wintypes

            ole32 = ctypes.windll.ole32
            shell32 = ctypes.windll.shell32
            ole32.CoInitialize(None)

            il_create = shell32.ILCreateFromPathW
            il_create.argtypes = [wintypes.LPCWSTR]
            il_create.restype = ctypes.c_void_p

            il_free = shell32.ILFree
            il_free.argtypes = [ctypes.c_void_p]
            il_free.restype = None

            sh_open = shell32.SHOpenFolderAndSelectItems
            sh_open.argtypes = [ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, wintypes.DWORD]
            sh_open.restype = ctypes.c_long

            pidl = il_create(norm_path)
            if pidl:
                try:
                    if sh_open(pidl, 0, None, 0) == 0:
                        return
                finally:
                    il_free(pidl)
        except Exception:
            pass
        subprocess.Popen(f'explorer.exe /select,"{norm_path}"')
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", norm_path])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(norm_path)])

