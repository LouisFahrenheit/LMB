import asyncio
import cmath
import json
import math
import os
import struct
import time
from typing import Optional
import discord

from lmb.paths import SESSION_FILE, resource_path

LOOP_MODES = ("off", "track", "queue")


def next_loop_mode(current: str) -> str:
    if current not in LOOP_MODES:
        return "track"
    return LOOP_MODES[(LOOP_MODES.index(current) + 1) % len(LOOP_MODES)]


def parse_seek_seconds(raw: object) -> Optional[int]:
    """Разбирает секунды ('90') или таймкод ('1:30', '01:02:03') в целые секунды >= 0."""
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        val = int(raw)
        return val if val >= 0 else None
    text = str(raw or "").strip()
    if not text:
        return None
    if ":" in text:
        parts = text.split(":")
        if len(parts) not in (2, 3):
            return None
        try:
            nums = [int(p) for p in parts]
        except ValueError:
            return None
        if any(n < 0 for n in nums):
            return None
        if len(nums) == 2:
            if nums[1] >= 60:
                return None
            return nums[0] * 60 + nums[1]
        if nums[1] >= 60 or nums[2] >= 60:
            return None
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    try:
        sec = int(float(text))
    except ValueError:
        return None
    return sec if sec >= 0 else None


def save_playback_session(data: dict, session_path: Optional[str] = None) -> None:
    target = session_path or resource_path(SESSION_FILE)
    tmp_path = f"{target}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp_path, target)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass


def load_playback_session(session_path: Optional[str] = None) -> Optional[dict]:
    target = session_path or resource_path(SESSION_FILE)
    if not os.path.isfile(target):
        return None
    try:
        with open(target, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def clear_playback_session(session_path: Optional[str] = None) -> None:
    target = session_path or resource_path(SESSION_FILE)
    try:
        if os.path.exists(target):
            os.remove(target)
    except Exception:
        pass

_FFT_N = 128
_SPECTRUM_BANDS = 26
_HANN_WINDOW = tuple(0.5 * (1.0 - math.cos(2.0 * math.pi * i / (_FFT_N - 1))) for i in range(_FFT_N))
_BITREV = tuple(int(f"{i:07b}"[::-1], 2) for i in range(_FFT_N))
_TWIDDLES = tuple(
    tuple(cmath.exp(-2j * math.pi * k / size) for k in range(size // 2))
    for size in (2, 4, 8, 16, 32, 64, 128)
)
_BAND_BINS = (
    (1, 2), (2, 3), (3, 4), (4, 5), (5, 6), (6, 7), (7, 8), (8, 9),
    (9, 10), (10, 12), (12, 14), (14, 16), (16, 18), (18, 20), (20, 23),
    (23, 26), (26, 29), (29, 32), (32, 36), (36, 40), (40, 44), (44, 48),
    (48, 52), (52, 56), (56, 60), (60, 64),
)
_latest_spectrum: tuple[float, tuple[float, ...]] = (0.0, (0.0,) * _SPECTRUM_BANDS)


def compute_spectrum_bars(pcm_bytes: bytes, volume: float = 1.0) -> tuple[float, ...]:
    """Вычисляет 26 полос спектра (0.0..1.0) из 16-битного стерео PCM-фрейма (48 кГц)."""
    if len(pcm_bytes) < _FFT_N * 16:
        return (0.0,) * _SPECTRUM_BANDS

    inv_scale = 1.0 / (32768.0 * max(volume, 0.05)) if volume > 0.0 else 0.0
    if inv_scale == 0.0:
        return (0.0,) * _SPECTRUM_BANDS

    # Берем каждый 4-й стерео-сэмпл (~12 кГц) и смешиваем L+R в моно с окном Ханна
    samples = [0j] * _FFT_N
    for i in range(_FFT_N):
        left, right = struct.unpack_from("<hh", pcm_bytes, i * 16)
        mono = (left + right) * 0.5 * inv_scale
        samples[_BITREV[i]] = complex(mono * _HANN_WINDOW[i], 0.0)

    size = 2
    for stage_twiddles in _TWIDDLES:
        half = size // 2
        for start in range(0, _FFT_N, size):
            for k in range(half):
                t = stage_twiddles[k] * samples[start + k + half]
                u = samples[start + k]
                samples[start + k] = u + t
                samples[start + k + half] = u - t
        size *= 2

    mags = [abs(samples[b]) for b in range(64)]
    bars: list[float] = []
    for idx, (lo, hi) in enumerate(_BAND_BINS):
        peak = max(mags[lo:hi]) if hi > lo else mags[lo]
        # Легкая коррекция ВЧ и нелинейное усиление для выразительной динамики
        tilt = 1.0 + idx * 0.055
        val = math.log1p(peak * 0.85 * tilt) / math.log1p(12.0)
        if val > 0.0:
            val = val ** 0.78
        bars.append(min(1.0, max(0.0, val)))
    return tuple(bars)


def get_latest_spectrum(max_age: float = 0.25) -> Optional[tuple[float, ...]]:
    ts, bars = _latest_spectrum
    if (time.monotonic() - ts) > max_age:
        return None
    return bars


def clear_latest_spectrum() -> None:
    global _latest_spectrum
    _latest_spectrum = (0.0, (0.0,) * _SPECTRUM_BANDS)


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
        global _latest_spectrum
        data = super().read()
        if data:
            self._frames_read += 1
            if (self._frames_read & 1) == 0 and len(data) >= 2048:
                _latest_spectrum = (time.monotonic(), compute_spectrum_bars(data, self.volume))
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
        self.loop_mode: str = "off"  # "off" | "track" | "queue"
        self.history: list[str] = []
        self.restored_resume: Optional[dict] = None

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

    def push_history(self, file_path: str, max_items: int = 30) -> None:
        if not file_path:
            return
        if self.history and self.history[-1] == file_path:
            return
        self.history.append(file_path)
        if len(self.history) > max_items:
            del self.history[:-max_items]

    def pop_previous(self) -> Optional[str]:
        while self.history:
            candidate = self.history.pop()
            if candidate and os.path.isfile(candidate):
                return candidate
        return None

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

