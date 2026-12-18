import json
import logging
import os

from lmb.paths import CONFIG_FILE, find_ffmpeg, resource_path

VALID_EMPTY_ACTIONS = ("none", "pause", "sleep", "disconnect")


def _normalize_id_list(raw) -> list[int]:
    if raw is None:
        return []
    if isinstance(raw, (int, str)):
        raw = [raw]
    result: list[int] = []
    seen: set[int] = set()
    if isinstance(raw, (list, tuple, set)):
        for val in raw:
            if val is None or val == "":
                continue
            try:
                num = int(val)
            except (TypeError, ValueError):
                continue
            if num > 0 and num not in seen:
                seen.add(num)
                result.append(num)
    return result


def resolve_config_path(filename: str = CONFIG_FILE) -> str:
    if os.path.isabs(filename):
        return filename
    return resource_path(filename)


class BotConfig:
    def __init__(self):
        self.token = ""
        self.discord_enabled = True
        self.ffmpeg_path = find_ffmpeg()
        self.music_folder = ""
        self.volume = 0.5
        self.autoplay_enabled = True
        self.autoplay_mode = "shuffle"
        self.supported_formats = [".mp3", ".flac", ".m4a", ".wav", ".ogg", ".aac", ".mp4"]
        self.language = "en"
        self.autostart = False
        self.show_album_art = True
        self.auto_connect_enabled = False
        self.default_guild_id = None
        self.default_voice_channel_id = None
        self.default_text_channel_id = None
        self.exclude_repeats = True
        self.wallpaper_enabled = False
        self.wallpaper_path = ""
        self.web_wallpaper_enabled = False
        self.web_wallpaper_path = ""
        self.role_control_enabled = False
        self.control_role_ids: list[int] = []
        self.admin_role_ids: list[int] = []
        self.control_user_ids: list[int] = []
        self.admin_user_ids: list[int] = []
        self.access_labels: dict[str, str] = {}
        self.web_enabled = False
        self.web_port = 8080
        self.web_pin = ""
        self.reconnect_enabled = True
        self.reconnect_delay = 5
        self.reconnect_max = 0  # 0 = бесконечно
        self.empty_channel_action = "sleep"  # "none" | "pause" | "sleep" | "disconnect"
        self.empty_channel_timeout = 1
        self.startup_song_path = ""
        self.follow_mode = 0  # 0: None, 1: Last User, 2: Specific User
        self.follow_user_id = ""
        self.normalize_audio = False
        self.restore_session = False

    @property
    def control_role_id(self):
        return self.control_role_ids[0] if self.control_role_ids else None

    @control_role_id.setter
    def control_role_id(self, value) -> None:
        self.control_role_ids = _normalize_id_list(value)

    @property
    def admin_role_id(self):
        return self.admin_role_ids[0] if self.admin_role_ids else None

    @admin_role_id.setter
    def admin_role_id(self, value) -> None:
        self.admin_role_ids = _normalize_id_list(value)

    def to_dict(self) -> dict:
        return {
            "token": self.token,
            "discord_enabled": bool(self.discord_enabled),
            "ffmpeg_path": self.ffmpeg_path,
            "music_folder": self.music_folder.replace("\\", "/") if self.music_folder else "",
            "volume": max(0.0, min(1.0, float(self.volume))),
            "autoplay_enabled": bool(self.autoplay_enabled),
            "autoplay_mode": self.autoplay_mode if self.autoplay_mode in ("shuffle", "sequential") else "shuffle",
            "language": self.language if self.language in ("ru", "en") else "en",
            "autostart": bool(self.autostart),
            "show_album_art": bool(self.show_album_art),
            "auto_connect_enabled": bool(self.auto_connect_enabled),
            "default_guild_id": self.default_guild_id,
            "default_voice_channel_id": self.default_voice_channel_id,
            "default_text_channel_id": self.default_text_channel_id,
            "exclude_repeats": bool(self.exclude_repeats),
            "wallpaper_enabled": bool(self.wallpaper_enabled),
            "wallpaper_path": self.wallpaper_path.replace("\\", "/") if self.wallpaper_path else "",
            "web_wallpaper_enabled": bool(self.web_wallpaper_enabled),
            "web_wallpaper_path": self.web_wallpaper_path.replace("\\", "/") if self.web_wallpaper_path else "",
            "role_control_enabled": bool(self.role_control_enabled),
            "control_role_id": self.control_role_id,
            "admin_role_id": self.admin_role_id,
            "control_role_ids": _normalize_id_list(self.control_role_ids),
            "admin_role_ids": _normalize_id_list(self.admin_role_ids),
            "control_user_ids": _normalize_id_list(self.control_user_ids),
            "admin_user_ids": _normalize_id_list(self.admin_user_ids),
            "access_labels": {
                str(k): str(v) for k, v in (self.access_labels or {}).items() if str(k).strip() and str(v).strip()
            },
            "web_enabled": bool(self.web_enabled),
            "web_port": int(self.web_port),
            "web_pin": str(self.web_pin or "").strip(),
            "reconnect_enabled": bool(self.reconnect_enabled),
            "reconnect_delay": max(1, int(self.reconnect_delay)),
            "reconnect_max": max(0, int(self.reconnect_max)),
            "empty_channel_action": (
                self.empty_channel_action if self.empty_channel_action in VALID_EMPTY_ACTIONS else "sleep"
            ),
            "empty_channel_timeout": max(1, int(self.empty_channel_timeout)),
            "startup_song_path": self.startup_song_path.replace("\\", "/") if self.startup_song_path else "",
            "follow_mode": int(self.follow_mode) if self.follow_mode in (0, 1, 2) else 0,
            "follow_user_id": self.follow_user_id,
            "normalize_audio": bool(self.normalize_audio),
            "restore_session": bool(self.restore_session),
        }

    def save_to_file(self, filename: str = CONFIG_FILE) -> bool:
        target = resolve_config_path(filename)
        tmp = target + ".tmp"
        data = self.to_dict()
        try:
            parent = os.path.dirname(target)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, target)
            return True
        except Exception as err:
            logging.getLogger("LocalMusicBot").error("Failed to save config %s: %s", target, err)
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
            return False

    def load_from_file(self, filename: str = CONFIG_FILE) -> bool:
        target = resolve_config_path(filename)
        source = target
        if not os.path.isfile(source) and not os.path.isabs(filename):
            cwd_candidate = os.path.abspath(filename)
            if os.path.isfile(cwd_candidate):
                source = cwd_candidate

        if not os.path.isfile(source):
            return False

        try:
            with open(source, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.token = data.get("token", "")
            self.discord_enabled = bool(data.get("discord_enabled", True))
            self.ffmpeg_path = data.get("ffmpeg_path", "ffmpeg")
            self.music_folder = data.get("music_folder", "")
            self.volume = max(0.0, min(1.0, float(data.get("volume", 0.5))))
            self.autoplay_enabled = bool(data.get("autoplay_enabled", True))
            mode = data.get("autoplay_mode", "shuffle")
            self.autoplay_mode = mode if mode in ("shuffle", "sequential") else "shuffle"
            lang = data.get("language", "en")
            self.language = lang if lang in ("ru", "en") else "en"
            self.autostart = bool(data.get("autostart", False))
            self.show_album_art = bool(data.get("show_album_art", True))
            self.auto_connect_enabled = bool(data.get("auto_connect_enabled", False))
            self.default_guild_id = data.get("default_guild_id", None)
            self.default_voice_channel_id = data.get("default_voice_channel_id", None)
            self.default_text_channel_id = data.get("default_text_channel_id", None)
            self.exclude_repeats = bool(data.get("exclude_repeats", True))
            self.wallpaper_enabled = bool(data.get("wallpaper_enabled", False))
            self.wallpaper_path = data.get("wallpaper_path", "")
            self.web_wallpaper_enabled = bool(data.get("web_wallpaper_enabled", False))
            self.web_wallpaper_path = data.get("web_wallpaper_path", "")
            self.role_control_enabled = bool(data.get("role_control_enabled", False))
            ctrl_roles = _normalize_id_list(data.get("control_role_ids"))
            if not ctrl_roles and data.get("control_role_id") is not None:
                ctrl_roles = _normalize_id_list(data.get("control_role_id"))
            self.control_role_ids = ctrl_roles
            adm_roles = _normalize_id_list(data.get("admin_role_ids"))
            if not adm_roles and data.get("admin_role_id") is not None:
                adm_roles = _normalize_id_list(data.get("admin_role_id"))
            self.admin_role_ids = adm_roles
            self.control_user_ids = _normalize_id_list(data.get("control_user_ids"))
            self.admin_user_ids = _normalize_id_list(data.get("admin_user_ids"))
            raw_labels = data.get("access_labels")
            self.access_labels = (
                {str(k): str(v) for k, v in raw_labels.items() if str(k).strip() and str(v).strip()}
                if isinstance(raw_labels, dict)
                else {}
            )
            self.web_enabled = bool(data.get("web_enabled", False))
            self.web_port = int(data.get("web_port", 8080))
            self.web_pin = str(data.get("web_pin", "")).strip()
            self.reconnect_enabled = bool(data.get("reconnect_enabled", True))
            self.reconnect_delay = max(1, int(data.get("reconnect_delay", 5)))
            self.reconnect_max = max(0, int(data.get("reconnect_max", 0)))
            action = data.get("empty_channel_action", "sleep")
            self.empty_channel_action = action if action in VALID_EMPTY_ACTIONS else "sleep"
            self.empty_channel_timeout = max(1, int(data.get("empty_channel_timeout", 1)))
            self.startup_song_path = data.get("startup_song_path", "")
            fm = int(data.get("follow_mode", 0))
            self.follow_mode = fm if fm in (0, 1, 2) else 0
            self.follow_user_id = str(data.get("follow_user_id", ""))
            self.normalize_audio = bool(data.get("normalize_audio", False))
            self.restore_session = bool(data.get("restore_session", False))
            if source != target:
                self.save_to_file(filename)
            return True
        except Exception as err:
            logging.getLogger("LocalMusicBot").error("Failed to load config %s: %s", source, err)
            return False

