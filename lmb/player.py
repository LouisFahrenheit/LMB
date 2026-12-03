import asyncio
from typing import Optional
import discord


class PlaylistQueue:
    def __init__(self):
        self.user_queue: list[str] = []
        self.auto_queue: list[str] = []
        self.current_is_user: bool = False

    def add_user_track(self, file_path: str) -> None:
        self.user_queue.append(file_path)

    def add_user_track_next(self, file_path: str) -> None:
        self.user_queue.insert(0, file_path)

    def add_auto_track(self, file_path: str) -> None:
        self.auto_queue.append(file_path)

    def get_next_track(self) -> tuple[Optional[str], bool]:
        if self.user_queue:
            self.current_is_user = True
            return (self.user_queue.pop(0), True)
        if self.auto_queue:
            self.current_is_user = False
            return (self.auto_queue.pop(0), False)
        return (None, False)

    def clear_user_queue(self) -> int:
        count = len(self.user_queue)
        self.user_queue.clear()
        return count

    def clear_auto_queue(self) -> int:
        count = len(self.auto_queue)
        self.auto_queue.clear()
        return count

    def clear_all(self) -> int:
        total = len(self.user_queue) + len(self.auto_queue)
        self.user_queue.clear()
        self.auto_queue.clear()
        return total

    def remove_path(self, file_path: str) -> None:
        self.user_queue = [f for f in self.user_queue if f != file_path]
        self.auto_queue = [f for f in self.auto_queue if f != file_path]

    def get_queue_info(self) -> dict:
        return {
            "user": len(self.user_queue),
            "auto": len(self.auto_queue),
            "current_is_user": self.current_is_user,
        }

    def has_user_tracks(self) -> bool:
        return len(self.user_queue) > 0

    def has_auto_tracks(self) -> bool:
        return len(self.auto_queue) > 0

    def get_user_queue_list(self, limit: int = 10) -> list[str]:
        return self.user_queue[:limit]

    def get_auto_queue_list(self, limit: int = 10) -> list[str]:
        return self.auto_queue[:limit]


class TrackedAudioSource(discord.PCMVolumeTransformer):
    """Отслеживает реально прочитанные 20-мс PCM-фреймы для точного прогресса и реконнекта с -ss."""

    def __init__(self, original: discord.AudioSource, volume: float = 0.5, start_seconds: float = 0.0):
        super().__init__(original, volume=volume)
        self._start_seconds = max(0.0, float(start_seconds))
        self._frames_read = 0

    def read(self) -> bytes:
        data = super().read()
        if data:
            self._frames_read += 1
        return data

    @property
    def elapsed_seconds(self) -> int:
        return int(self._start_seconds + self._frames_read * 0.02)


def create_ffmpeg_source(
    file_path: str,
    ffmpeg_path: str,
    volume: float,
    normalize: bool = False,
    start_seconds: int = 0,
) -> TrackedAudioSource:
    before_parts = ["-nostdin"]
    if start_seconds > 0:
        before_parts.append(f"-ss {int(start_seconds)}")
    before_options = " ".join(before_parts)

    opt_parts = ["-vn", "-loglevel warning"]
    if normalize:
        opt_parts.append('-af "dynaudnorm=f=200:g=15:p=0.92"')
    options = " ".join(opt_parts)

    pcm = discord.FFmpegPCMAudio(
        file_path,
        executable=ffmpeg_path or "ffmpeg",
        before_options=before_options,
        options=options,
    )
    return TrackedAudioSource(pcm, volume=volume, start_seconds=start_seconds)


class GuildPlaybackState:
    """Единое состояние воспроизведения, паузы, сна и каналов для одной гильдии."""

    def __init__(self):
        self.queue = PlaylistQueue()
        self.play_lock = asyncio.Lock()
        self.play_generation: int = 0
        self.current_song: Optional[dict] = None

        self.manual_paused: bool = False
        self.idle_sleeping: bool = False
        self.sleep_mode: str = ""  # "" | "pause" | "sleep"
        self.sleeping_channel_id: Optional[int] = None

        self.last_active_voice_channel_id: Optional[int] = None
        self.text_channel_id: Optional[int] = None
        self.now_playing_message_id: Optional[int] = None
        self.now_playing_channel_id: Optional[int] = None

        self.startup_song_played: bool = False
        self.intentional_disconnect: bool = False
        self.recovering_voice: bool = False
        self.kick_timestamps: list[float] = []
        self.empty_watch_task: Optional[asyncio.Task] = None

    def cancel_empty_timer(self) -> bool:
        task = self.empty_watch_task
        if task is not None:
            self.empty_watch_task = None
            try:
                current = asyncio.current_task()
            except RuntimeError:
                current = None
            if task is not current and not task.done():
                task.cancel()
                return True
        return False

    @property
    def elapsed_seconds(self) -> int:
        if not self.current_song:
            return 0
        src = self.current_song.get("source")
        if isinstance(src, TrackedAudioSource):
            dur = self.current_song.get("duration", 0)
            pos = src.elapsed_seconds
            return min(pos, dur) if dur > 0 else pos
        return 0

