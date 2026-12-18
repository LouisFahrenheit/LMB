import os
import threading
from typing import Optional


def _fallback_name(file_path: str) -> str:
    return os.path.splitext(os.path.basename(file_path))[0]


def _fix_tag_encoding(value: Optional[str]) -> Optional[str]:
    """Исправляет кириллицу в ID3-тегах, прочитанных как Latin-1 вместо CP1251."""
    if not value:
        return value
    text = value.strip()
    if not text or any("\u0400" <= ch <= "\u04ff" for ch in text):
        return text or None
    high = [ch for ch in text if ord(ch) > 0x7F]
    if not high:
        return text
    try:
        raw = text.encode("latin1")
        candidate = raw.decode("cp1251")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text
    cyr_count = sum(1 for ch in candidate if "\u0400" <= ch <= "\u04ff")
    if cyr_count >= 2 and (cyr_count / len(high)) >= 0.7:
        return candidate.strip()
    return text


def read_audio_tags(file_path: str) -> dict:
    """Читает теги и длительность за один проход (taglib с резервом на mutagen для длительности)."""
    title = None
    artist = None
    album = None
    duration = 0
    try:
        import taglib

        with taglib.File(file_path) as song:
            t_list = song.tags.get("TITLE")
            a_list = song.tags.get("ARTIST")
            al_list = song.tags.get("ALBUM")
            title = _fix_tag_encoding(t_list[0]) if t_list and t_list[0] else None
            artist = _fix_tag_encoding(a_list[0]) if a_list and a_list[0] else None
            album = _fix_tag_encoding(al_list[0]) if al_list and al_list[0] else None
            if getattr(song, "length", None):
                duration = max(0, int(song.length))
    except Exception:
        pass

    if duration <= 0:
        try:
            import mutagen

            audio = mutagen.File(file_path)
            if audio and getattr(audio, "info", None) and getattr(audio.info, "length", None):
                duration = max(0, int(audio.info.length))
        except Exception:
            pass

    if title and artist:
        display_name = f"{artist} - {title}"
    elif title:
        display_name = title
    else:
        display_name = _fallback_name(file_path)

    return {
        "display_name": display_name,
        "title": title or _fallback_name(file_path),
        "artist": artist or "—",
        "album": album or "—",
        "duration": duration,
    }


def get_track_name_from_file(file_path: str) -> str:
    return _global_library.get_display_name(file_path)


def get_track_duration(file_path: str) -> int:
    return _global_library.get_duration(file_path)


def get_track_info(file_path: str) -> dict:
    meta = _global_library.get_or_read_meta(file_path)
    return {
        "title": meta["title"],
        "artist": meta["artist"],
        "album": meta["album"],
        "duration": meta["duration"],
        "file": file_path,
    }


def get_album_art_bytes(file_path: str) -> Optional[tuple[bytes, str]]:
    if not file_path or not os.path.isfile(file_path):
        return None
    try:
        import taglib

        with taglib.File(file_path) as song:
            if hasattr(song, "pictures") and song.pictures:
                for picture in song.pictures:
                    raw = getattr(picture, "data", None)
                    if raw:
                        data = bytes(raw)
                        mime = getattr(picture, "mimeType", "") or ""
                        if not mime:
                            mime = "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
                        return (data, mime)
    except Exception:
        pass
    return None


def get_album_art(file_path: str):
    art = get_album_art_bytes(file_path)
    if not art:
        return None
    try:
        from PyQt6.QtCore import QByteArray
        from PyQt6.QtGui import QPixmap

        pixmap = QPixmap()
        pixmap.loadFromData(QByteArray(art[0]))
        if not pixmap.isNull():
            return pixmap
    except Exception:
        pass
    return None


def search_tracks(files: list[dict], query: str) -> list[dict]:
    """Многословный регистронезависимый поиск по display_name, имени файла и подпапкам."""
    q = (query or "").strip().lower()
    if not q:
        return list(files)
    tokens = [tok for tok in q.split() if tok]
    if not tokens:
        return list(files)

    exact_or_prefix = []
    substring_matches = []
    for entry in files:
        disp = (entry.get("display_name") or "").lower()
        rel = (entry.get("relative") or entry.get("name") or "").lower()
        haystack = f"{disp} {rel}"
        if all(tok in haystack for tok in tokens):
            if disp == q or disp.startswith(q):
                exact_or_prefix.append(entry)
            else:
                substring_matches.append(entry)
    return exact_or_prefix + substring_matches


class MusicLibrary:
    """Потокобезопасный кэш фонотеки по (normpath -> (mtime_ns, size, meta))."""

    def __init__(self):
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[int, int, dict]] = {}
        self._last_folder: str = ""
        self._last_files: list[dict] = []

    def _norm(self, path: str) -> str:
        return os.path.normcase(os.path.abspath(path))

    def get_or_read_meta(self, file_path: str) -> dict:
        if not file_path or not os.path.isfile(file_path):
            name = _fallback_name(file_path or "")
            return {
                "display_name": name,
                "title": name or "—",
                "artist": "—",
                "album": "—",
                "duration": 0,
            }
        key = self._norm(file_path)
        try:
            st = os.stat(file_path)
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            return read_audio_tags(file_path)

        with self._lock:
            cached = self._cache.get(key)
            if cached and cached[0] == sig[0] and cached[1] == sig[1]:
                return cached[2]

        meta = read_audio_tags(file_path)
        with self._lock:
            self._cache[key] = (sig[0], sig[1], meta)
        return meta

    def get_display_name(self, file_path: str) -> str:
        return self.get_or_read_meta(file_path)["display_name"]

    def get_duration(self, file_path: str) -> int:
        return self.get_or_read_meta(file_path)["duration"]

    def scan(
        self,
        music_folder: str,
        supported_formats: list[str],
        force: bool = False,
    ) -> tuple[list[dict], int, int]:
        """Возвращает (sorted_files, added_count, removed_count)."""
        if not music_folder or not os.path.isdir(music_folder):
            with self._lock:
                removed = len(self._last_files)
                self._last_files = []
                self._last_folder = music_folder or ""
            return ([], 0, removed)

        exts = tuple(fmt.lower() for fmt in supported_formats)
        seen_keys: set[str] = set()
        results: list[dict] = []

        if force:
            with self._lock:
                self._cache.clear()

        for root, dirs, filenames in os.walk(music_folder):
            dirs.sort(key=lambda x: x.lower())
            filenames.sort(key=lambda x: x.lower())
            for filename in filenames:
                if filename.lower().endswith(exts):
                    full_path = os.path.join(root, filename)
                    key = self._norm(full_path)
                    seen_keys.add(key)
                    meta = self.get_or_read_meta(full_path)
                    results.append(
                        {
                            "path": full_path,
                            "name": filename,
                            "relative": os.path.relpath(full_path, music_folder),
                            "display_name": meta["display_name"],
                            "duration": meta["duration"],
                        }
                    )

        results.sort(key=lambda x: (x["display_name"].lower(), x["relative"].lower()))

        with self._lock:
            prev_folder = self._last_folder
            prev_keys = {self._norm(f["path"]) for f in self._last_files} if prev_folder == music_folder else set()
            stale = [k for k in self._cache if k not in seen_keys]
            for k in stale:
                del self._cache[k]
            added = len(seen_keys - prev_keys) if prev_folder == music_folder else len(seen_keys)
            removed = len(prev_keys - seen_keys) if prev_folder == music_folder else 0
            self._last_folder = music_folder
            self._last_files = results

        return (results, added, removed)


_global_library = MusicLibrary()


def scan_music_folder_files(config, force: bool = False) -> list[dict]:
    files, _, _ = _global_library.scan(config.music_folder, config.supported_formats, force=force)
    return files


def scan_music_folder_delta(config, force: bool = False) -> tuple[list[dict], int, int]:
    return _global_library.scan(config.music_folder, config.supported_formats, force=force)

