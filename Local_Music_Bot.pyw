import importlib.util
import os
import shutil
import subprocess
import sys
import traceback

APP_VERSION = "1.0.2"
_REQUIRED_MODULES = ("PyQt6", "discord", "taglib", "aiohttp")


def _has_required_deps() -> bool:
    return all(importlib.util.find_spec(mod) is not None for mod in _REQUIRED_MODULES)


def _try_relaunch_with_working_python() -> bool:
    """Если pyw.exe выбрал пустой Python (например, свежий 3.15 без пакетов), переключается на venv или рабочий Python."""
    if getattr(sys, "frozen", False) or os.environ.get("_LMB_RELAUNCHED") == "1":
        return False

    script_path = os.path.abspath(__file__)
    root_dir = os.path.dirname(script_path)
    cur_exe = os.path.normcase(os.path.abspath(sys.executable))

    candidates: list[list[str]] = []
    for venv_dir in ("venv", ".venv"):
        pw = os.path.join(root_dir, venv_dir, "Scripts", "pythonw.exe")
        py = os.path.join(root_dir, venv_dir, "Scripts", "python.exe")
        if os.path.isfile(pw):
            candidates.append([pw])
        elif os.path.isfile(py):
            candidates.append([py])

    if sys.platform == "win32":
        path_pw = shutil.which("pythonw")
        if path_pw and os.path.normcase(os.path.abspath(path_pw)) != cur_exe:
            candidates.append([path_pw])
        pyw_launcher = shutil.which("pyw")
        if pyw_launcher:
            for ver in ("-3.14", "-3.13", "-3.12", "-3.11"):
                candidates.append([pyw_launcher, ver])

    env = os.environ.copy()
    env["_LMB_RELAUNCHED"] = "1"
    check_code = "import PyQt6, discord, taglib, aiohttp"

    for cmd_prefix in candidates:
        probe = list(cmd_prefix)
        exe_name = os.path.basename(probe[0]).lower()
        if exe_name == "pythonw.exe":
            sibling = os.path.join(os.path.dirname(probe[0]), "python.exe")
            if os.path.isfile(sibling):
                probe[0] = sibling
        elif exe_name == "pyw.exe":
            sibling = shutil.which("py")
            if sibling:
                probe[0] = sibling
        try:
            kwargs = {}
            if sys.platform == "win32":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            res = subprocess.run(
                probe + ["-c", check_code],
                capture_output=True,
                timeout=5,
                **kwargs,
            )
            if res.returncode == 0:
                subprocess.Popen(
                    cmd_prefix + [script_path] + sys.argv[1:],
                    cwd=root_dir,
                    env=env,
                    close_fds=True,
                )
                return True
        except Exception:
            continue
    return False


def _report_startup_error(err_text: str) -> None:
    try:
        base = (
            os.path.dirname(sys.executable)
            if getattr(sys, "frozen", False)
            else os.path.dirname(os.path.abspath(__file__))
        )
        log_path = os.path.join(base, "local_music_bot.log")
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(f"\n[STARTUP ERROR] ({sys.executable})\n{err_text}\n")
    except Exception:
        pass

    if sys.platform == "win32":
        try:
            import ctypes

            msg = (
                f"Не удалось запустить Local Music Bot.\n\n"
                f"Интерпретатор: {sys.executable}\n\n"
                f"{err_text[-900:]}"
            )
            ctypes.windll.user32.MessageBoxW(0, msg, "Local Music Bot — Startup Error", 0x10)
            return
        except Exception:
            pass
    sys.stderr.write(err_text + "\n")


def _bootstrap() -> None:
    if not getattr(sys, "frozen", False):
        root_dir = os.path.dirname(os.path.abspath(__file__))
        if root_dir not in sys.path:
            sys.path.insert(0, root_dir)
        if not _has_required_deps() and _try_relaunch_with_working_python():
            return

    try:
        import lmb
        from lmb.gui import main

        lmb.APP_VERSION = APP_VERSION
        main()
    except Exception:
        _report_startup_error(traceback.format_exc())
        raise SystemExit(1)


if __name__ == "__main__":
    _bootstrap()
