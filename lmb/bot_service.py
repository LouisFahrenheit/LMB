import asyncio
from collections import deque
import datetime
import os
import random
import time
import traceback
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands
from PyQt6.QtCore import QThread, pyqtSignal

from lmb.library import (
    get_track_duration,
    get_track_name_from_file,
    scan_music_folder_delta,
    scan_music_folder_files,
    search_tracks,
)
from lmb.player import (
    LOOP_MODES,
    GuildPlaybackState,
    clear_playback_session,
    create_ffmpeg_source,
    load_playback_session,
    next_loop_mode,
    parse_seek_seconds,
    save_playback_session,
)
from lmb.web_ui import BotWebServer

DISCORD_MAX_MESSAGE_LEN = 1950


def _truncate_discord_message(text: str, limit: int = DISCORD_MAX_MESSAGE_LEN) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 4].rstrip() + "\n..."


def _format_mmss(seconds: int) -> str:
    sec = max(0, int(seconds or 0))
    return f"{sec // 60}:{sec % 60:02d}"


def _is_voice_active(vc: Optional[discord.VoiceClient]) -> bool:
    return bool(vc and vc.is_connected() and (vc.is_playing() or vc.is_paused()))


def _collect_id_set(*sources) -> set[int]:
    ids: set[int] = set()
    for src in sources:
        if src is None:
            continue
        if isinstance(src, (list, tuple, set)):
            for val in src:
                try:
                    ids.add(int(val))
                except (TypeError, ValueError):
                    pass
        else:
            try:
                ids.add(int(src))
            except (TypeError, ValueError):
                pass
    return ids


def member_has_roles(member, guild, bot, required_role_id, admin_role_id=None, check_admin: bool = True) -> bool:
    if not guild:
        return False
    if not hasattr(bot, "config") or not bot.config.role_control_enabled:
        return True
    if member is not None and not isinstance(member, discord.Member):
        member = guild.get_member(member.id)
    if not member:
        return False

    cfg = bot.config
    admin_ids = _collect_id_set(
        admin_role_id,
        getattr(cfg, "admin_role_ids", None),
        getattr(cfg, "admin_user_ids", None),
    )

    if admin_ids:
        if member.id in admin_ids:
            return True
        for role in member.roles:
            if role.id in admin_ids:
                return True
    if check_admin:
        return False

    ctrl_ids = _collect_id_set(
        required_role_id,
        getattr(cfg, "control_role_ids", None),
        getattr(cfg, "control_user_ids", None),
    )
    if ctrl_ids:
        if member.id in ctrl_ids:
            return True
        for role in member.roles:
            if role.id in ctrl_ids:
                return True
    return False


async def check_user_roles(ctx, required_role_id, admin_role_id=None, check_admin: bool = True) -> bool:
    return member_has_roles(ctx.author, ctx.guild, ctx.bot, required_role_id, admin_role_id, check_admin)


def check_interaction_roles(interaction: discord.Interaction, required_role_id, admin_role_id=None, check_admin: bool = True) -> bool:
    if not interaction.guild:
        return False
    return member_has_roles(
        interaction.user, interaction.guild, interaction.client, required_role_id, admin_role_id, check_admin
    )


class InteractionReplyContext:
    """Обёртка под commands.Context для slash-команд."""

    __slots__ = ("bot", "guild", "author", "channel", "_interaction", "responded")

    def __init__(self, interaction: discord.Interaction):
        self._interaction = interaction
        self.bot = interaction.client
        self.guild = interaction.guild
        self.author = interaction.user
        self.channel = interaction.channel
        self.responded = False

    async def send(self, content=None, **kwargs):
        self.responded = True
        inter = self._interaction
        if isinstance(content, str):
            content = _truncate_discord_message(content)
        if inter.response.is_done():
            return await inter.followup.send(content, **kwargs)
        return await inter.response.send_message(content, **kwargs)


class HeadlessContext:
    """Контекст для фоновых действий (автостарт, пробуждение, GUI/Web UI)."""

    __slots__ = ("bot", "guild", "author", "channel")

    def __init__(self, bot, guild: discord.Guild, text_channel, voice_channel: Optional[discord.VoiceChannel]):
        self.bot = bot
        self.guild = guild
        self.channel = text_channel
        self.author = type(
            "_HeadlessAuthor",
            (),
            {"voice": type("_HeadlessVoice", (), {"channel": voice_channel})() if voice_channel else None},
        )()

    async def send(self, content=None, **kwargs):
        if self.channel and hasattr(self.channel, "send"):
            if isinstance(content, str):
                content = _truncate_discord_message(content)
            return await self.channel.send(content, **kwargs)
        return None


class TrackPickView(discord.ui.View):
    def __init__(self, bot_thread: "DiscordBotThread", matches: list[dict], *, playnext: bool = False, timeout: float = 60.0):
        super().__init__(timeout=timeout)
        self.bot_thread = bot_thread
        self.matches = matches[:25]
        self.playnext = playnext
        opts = []
        for i, m in enumerate(self.matches):
            raw = (m.get("display_name") or "").strip()
            label = (raw or f"#{i + 1}")[:100]
            desc = (m.get("relative") or "")[:100]
            opts.append(discord.SelectOption(label=label, value=str(i), description=desc if desc != label else None))
        self.pick = discord.ui.Select(
            placeholder=bot_thread.tr.t("pick_track_placeholder"),
            min_values=1,
            max_values=1,
            options=opts,
        )
        self.pick.callback = self._on_pick
        self.add_item(self.pick)

    async def _on_pick(self, interaction: discord.Interaction):
        if not check_interaction_roles(
            interaction,
            self.bot_thread.config.control_role_id,
            self.bot_thread.config.admin_role_id,
            check_admin=False,
        ):
            await interaction.response.send_message(self.bot_thread.tr.t("no_permission"), ephemeral=True)
            return
        idx = int(interaction.data["values"][0])
        match = self.matches[idx]
        await interaction.response.defer()
        ctx = InteractionReplyContext(interaction)
        await self.bot_thread.enqueue_or_play_user_track(
            ctx, match["path"], match["display_name"], playnext=self.playnext
        )
        for item in self.children:
            item.disabled = True
        try:
            await interaction.edit_original_response(view=self)
        except Exception:
            pass


class DeleteConfirmView(discord.ui.View):
    def __init__(self, bot_thread: "DiscordBotThread", display_name: str, file_path: str, guild_id: int, timeout: float = 60.0):
        super().__init__(timeout=timeout)
        self.bot_thread = bot_thread
        self.display_name = display_name
        self.file_path = file_path
        self.guild_id = guild_id
        b_ok = discord.ui.Button(label=bot_thread.tr.t("delete_button_confirm"), style=discord.ButtonStyle.danger, row=0)
        b_no = discord.ui.Button(label=bot_thread.tr.t("delete_button_cancel"), style=discord.ButtonStyle.secondary, row=0)
        b_ok.callback = self._on_confirm
        b_no.callback = self._on_cancel
        self.add_item(b_ok)
        self.add_item(b_no)

    async def _on_confirm(self, interaction: discord.Interaction):
        if not check_interaction_roles(interaction, None, self.bot_thread.config.admin_role_id, check_admin=True):
            await interaction.response.send_message(self.bot_thread.tr.t("no_permission"), ephemeral=True)
            return
        await interaction.response.defer()
        ctx = InteractionReplyContext(interaction)
        await self.bot_thread.delete_current_track_confirmed(ctx, self.file_path, self.display_name, self.guild_id)
        for item in self.children:
            item.disabled = True
        try:
            await interaction.edit_original_response(view=self)
        except Exception:
            pass

    async def _on_cancel(self, interaction: discord.Interaction):
        await interaction.response.edit_message(content=self.bot_thread.tr.t("delete_cancelled"), view=None)


class PlayerControlView(discord.ui.View):
    """Интерактивная панель управления плеером (1 ряд из 5 кнопок: Назад, Пауза, Пропустить, Повтор, Стоп)."""

    def __init__(
        self,
        bot_thread: "DiscordBotThread",
        guild_id: int,
        *,
        is_paused: bool = False,
        loop_mode: str = "off",
    ):
        super().__init__(timeout=None)
        self.bot_thread = bot_thread
        self.guild_id = guild_id
        tr = bot_thread.tr

        prev_btn = discord.ui.Button(
            label=tr.t("dc_btn_prev"),
            style=discord.ButtonStyle.secondary,
            row=0,
        )
        prev_btn.callback = self._on_prev
        self.add_item(prev_btn)

        pause_btn = discord.ui.Button(
            label=tr.t("dc_btn_resume") if is_paused else tr.t("dc_btn_pause"),
            style=discord.ButtonStyle.success if is_paused else discord.ButtonStyle.primary,
            row=0,
        )
        pause_btn.callback = self._on_pause
        self.add_item(pause_btn)

        skip_btn = discord.ui.Button(
            label=tr.t("dc_btn_skip"),
            style=discord.ButtonStyle.secondary,
            row=0,
        )
        skip_btn.callback = self._on_skip
        self.add_item(skip_btn)

        mode_key = loop_mode if loop_mode in LOOP_MODES else "off"
        loop_btn = discord.ui.Button(
            label=tr.t(f"dc_btn_loop_{mode_key}"),
            style=discord.ButtonStyle.success if mode_key != "off" else discord.ButtonStyle.secondary,
            row=0,
        )
        loop_btn.callback = self._on_loop
        self.add_item(loop_btn)

        stop_btn = discord.ui.Button(
            label=tr.t("dc_btn_stop"),
            style=discord.ButtonStyle.danger,
            row=0,
        )
        stop_btn.callback = self._on_stop
        self.add_item(stop_btn)

    async def _on_prev(self, interaction: discord.Interaction):
        cfg = self.bot_thread.config
        if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
            await interaction.response.send_message(self.bot_thread.tr.t("no_permission"), ephemeral=True)
            return
        guild = interaction.guild
        if not guild:
            return
        await interaction.response.defer(ephemeral=True)
        await self.bot_thread.prev_track(InteractionReplyContext(interaction), silent=True)

    async def _on_pause(self, interaction: discord.Interaction):
        cfg = self.bot_thread.config
        if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
            await interaction.response.send_message(self.bot_thread.tr.t("no_permission"), ephemeral=True)
            return
        guild = interaction.guild
        if not guild:
            return
        vc = guild.voice_client
        state = self.bot_thread._state(guild.id)
        if vc and vc.is_playing():
            vc.pause()
            state.manual_paused = True
            self.bot_thread.pause_state_signal.emit(True)
            self.bot_thread.log(self.bot_thread.tr.t("paused_log"))
        elif vc and vc.is_paused():
            vc.resume()
            state.manual_paused = False
            state.idle_sleeping = False
            state.sleep_mode = ""
            self.bot_thread.pause_state_signal.emit(False)
            self.bot_thread.log(self.bot_thread.tr.t("resumed_log"))
        else:
            await interaction.response.send_message(self.bot_thread.tr.t("nothing_playing"), ephemeral=True)
            return
        embed = self.bot_thread._build_player_embed(guild.id)
        view = self.bot_thread._build_player_view(guild.id)
        await interaction.response.edit_message(content=None, embed=embed, view=view)

    async def _on_skip(self, interaction: discord.Interaction):
        cfg = self.bot_thread.config
        if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
            await interaction.response.send_message(self.bot_thread.tr.t("no_permission"), ephemeral=True)
            return
        guild = interaction.guild
        if not guild:
            return
        await interaction.response.defer()
        vc = guild.voice_client
        ctx = self.bot_thread._make_headless_ctx(guild, vc.channel if vc else None)
        await self.bot_thread.skip_track(ctx, silent=True)

    async def _on_loop(self, interaction: discord.Interaction):
        cfg = self.bot_thread.config
        if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
            await interaction.response.send_message(self.bot_thread.tr.t("no_permission"), ephemeral=True)
            return
        guild = interaction.guild
        if not guild:
            return
        self.bot_thread.set_loop_mode(guild.id, update_discord_card=False)
        embed = self.bot_thread._build_player_embed(guild.id)
        view = self.bot_thread._build_player_view(guild.id)
        await interaction.response.edit_message(content=None, embed=embed, view=view)

    async def _on_stop(self, interaction: discord.Interaction):
        cfg = self.bot_thread.config
        if not check_interaction_roles(interaction, None, cfg.admin_role_id, check_admin=True):
            await interaction.response.send_message(self.bot_thread.tr.t("no_permission"), ephemeral=True)
            return
        guild = interaction.guild
        if not guild:
            return
        await interaction.response.defer()
        vc = guild.voice_client
        ctx = self.bot_thread._make_headless_ctx(guild, vc.channel if vc else None)
        await self.bot_thread.stop_playback(ctx, silent=True)


class DiscordBotThread(QThread):
    log_signal = pyqtSignal(str)
    error_signal = pyqtSignal(str)
    music_list_updated = pyqtSignal(list)
    status_changed = pyqtSignal(bool)
    now_playing = pyqtSignal(str, str, int)
    update_volume_signal = pyqtSignal(float)
    volume_synced_signal = pyqtSignal(int)
    playback_settings_synced_signal = pyqtSignal(bool, str)
    add_track_from_gui = pyqtSignal(str, str)
    add_track_next_from_gui = pyqtSignal(str, str)
    play_track_now_from_gui = pyqtSignal(str, str)
    bulk_tracks_from_gui = pyqtSignal(str, list)
    pause_signal = pyqtSignal()
    resume_signal = pyqtSignal()
    skip_signal = pyqtSignal()
    prev_signal = pyqtSignal()
    seek_signal = pyqtSignal(int)
    cycle_loop_signal = pyqtSignal()
    loop_mode_changed_signal = pyqtSignal(str)
    clear_queue_signal = pyqtSignal()
    stop_voice_signal = pyqtSignal()
    update_progress_signal = pyqtSignal(int, int)
    bot_info_signal = pyqtSignal(str, bool)
    guilds_updated = pyqtSignal(list)
    pause_state_signal = pyqtSignal(bool)
    reconnect_signal = pyqtSignal(int, int)
    web_stop_requested = pyqtSignal()
    queue_updated = pyqtSignal(dict)
    queue_item_action_signal = pyqtSignal(str, str, int, str)
    bulk_queue_action_signal = pyqtSignal(str, list)

    def __init__(self, config, translator, initial_files: Optional[list[dict]] = None):
        super().__init__()
        self.config = config
        self.tr = translator
        self.bot: Optional[commands.Bot] = None
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.is_running = False

        self.guild_states: dict[int, GuildPlaybackState] = {}
        self.played_history: dict[int, list[str]] = {}
        self.temp_playlist: dict[int, list[str]] = {}
        self.temp_playlist_index: dict[int, int] = {}

        self._ready = False
        self._slash_synced_once = False
        self._initial_connect_done = False
        self.current_guild_id: Optional[int] = None
        self.bot_name = "Unknown"

        self.sorted_music_files: list[dict] = list(initial_files) if initial_files else []
        self.sorted_music_paths: list[str] = [f["path"] for f in self.sorted_music_files]
        self._files_by_path: dict[str, dict] = {f["path"]: f for f in self.sorted_music_files}

        self._reconnect_attempt = 0
        self.recent_logs: deque[str] = deque(maxlen=50)
        self._web_server = BotWebServer(self)
        self._watchdog_task: Optional[asyncio.Task] = None
        self._library_watch_task: Optional[asyncio.Task] = None
        self._progress_task: Optional[asyncio.Task] = None
        self._stop_event: Optional[asyncio.Event] = None
        self._pending_session: Optional[dict] = load_playback_session() if config.restore_session else None
        self._session_saved_on_shutdown: bool = False

        self.update_volume_signal.connect(self.on_volume_update)
        self.add_track_from_gui.connect(self.on_add_track_from_gui)
        self.add_track_next_from_gui.connect(self.on_add_track_next_from_gui)
        self.play_track_now_from_gui.connect(self.on_play_track_now_from_gui)
        self.bulk_tracks_from_gui.connect(self.on_bulk_tracks_from_gui)
        self.pause_signal.connect(self.on_pause)
        self.resume_signal.connect(self.on_resume)
        self.skip_signal.connect(self.on_skip)
        self.prev_signal.connect(self.on_prev)
        self.seek_signal.connect(self.on_seek)
        self.cycle_loop_signal.connect(self.on_cycle_loop)
        self.clear_queue_signal.connect(self.on_clear_queue)
        self.stop_voice_signal.connect(self.on_stop_voice)
        self.queue_item_action_signal.connect(self.on_queue_item_action)
        self.bulk_queue_action_signal.connect(self.on_bulk_queue_action)

    def _state(self, guild_id: int) -> GuildPlaybackState:
        st = self.guild_states.get(guild_id)
        if st is None:
            st = GuildPlaybackState()
            self.guild_states[guild_id] = st
        return st

    def log(self, message: str, is_error: bool = False) -> None:
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")
        formatted = f"[{timestamp}] {message}"
        if not is_error:
            self.recent_logs.append(formatted)
        (self.error_signal if is_error else self.log_signal).emit(formatted)

    # ─────────────────────────────────────────────────────────────
    #  Фонотека и выбор треков
    # ─────────────────────────────────────────────────────────────
    def apply_scanned_files(self, files: list[dict], reset_playlists: bool = False) -> None:
        self.sorted_music_files = files
        new_paths = [f["path"] for f in files]
        valid_set = set(new_paths)
        self.sorted_music_paths = new_paths
        self._files_by_path = {f["path"]: f for f in files}
        if reset_playlists:
            self.temp_playlist.clear()
            self.temp_playlist_index.clear()
            self.played_history.clear()
        else:
            for gid, plist in list(self.temp_playlist.items()):
                self.temp_playlist[gid] = [p for p in plist if p in valid_set]
        if self.is_running:
            self.emit_queue_state()

    def get_sorted_music_files(self) -> list[dict]:
        try:
            files = scan_music_folder_files(self.config)
        except Exception as err:
            self.log(self.tr.t("error_scanning_folder").format(str(err)), is_error=True)
            files = []
        self.apply_scanned_files(files)
        return files

    def get_all_music_files(self) -> list[dict]:
        if not self.sorted_music_files:
            self.get_sorted_music_files()
        return self.sorted_music_files

    def get_random_song(self) -> Optional[str]:
        all_files = self.get_all_music_files()
        return random.choice(all_files)["path"] if all_files else None

    def _ensure_temp_playlist(self, guild_id: int) -> list[str]:
        if guild_id not in self.temp_playlist:
            self.temp_playlist[guild_id] = self.sorted_music_paths.copy()
            self.temp_playlist_index[guild_id] = 0
            if self.config.autoplay_mode == "shuffle":
                random.shuffle(self.temp_playlist[guild_id])
                self.log(self.tr.t("playlist_reset"))
        elif self.config.autoplay_mode == "shuffle" and not self.temp_playlist[guild_id] and self.sorted_music_paths:
            self.log(self.tr.t("all_songs_played"))
            self.temp_playlist[guild_id] = self.sorted_music_paths.copy()
            random.shuffle(self.temp_playlist[guild_id])
        return self.temp_playlist[guild_id]

    def _track_meta_fast(self, file_path: str) -> tuple[str, int]:
        cached = self._files_by_path.get(file_path)
        if cached is not None:
            return (cached.get("display_name") or os.path.basename(file_path), int(cached.get("duration") or 0))
        return (os.path.splitext(os.path.basename(file_path))[0], 0)

    def _resolve_active_guild_id(self, guild_id: Optional[int] = None) -> Optional[int]:
        if guild_id:
            return guild_id
        if self.current_guild_id:
            return self.current_guild_id
        if self.config.default_guild_id:
            return int(self.config.default_guild_id)
        if self.guild_states:
            return next(iter(self.guild_states.keys()))
        if self.bot and self.bot.guilds:
            return self.bot.guilds[0].id
        return None

    def build_queue_snapshot(self, guild_id: Optional[int] = None, preview_limit: int = 30) -> dict:
        gid = self._resolve_active_guild_id(guild_id)
        state = self.guild_states.get(gid) if gid else None

        user_items = []
        if state:
            for idx, p in enumerate(state.queue.user_queue):
                name, dur = self._track_meta_fast(p)
                user_items.append(
                    {"path": p, "name": name, "duration": dur, "source": "user", "index": idx}
                )

        auto_items = []
        auto_total = 0
        auto_random_live = False

        if state:
            for idx, p in enumerate(state.queue.auto_queue):
                name, dur = self._track_meta_fast(p)
                auto_items.append(
                    {"path": p, "name": name, "duration": dur, "source": "auto", "index": idx}
                )
            auto_total += len(state.queue.auto_queue)

        if self.config.autoplay_enabled and self.sorted_music_paths:
            slot_left = max(0, preview_limit - len(auto_items))
            if self.config.exclude_repeats and gid is not None:
                playlist = self._ensure_temp_playlist(gid)
                if self.config.autoplay_mode == "shuffle":
                    auto_total += len(playlist)
                    for i, p in enumerate(playlist[:slot_left]):
                        name, dur = self._track_meta_fast(p)
                        auto_items.append(
                            {"path": p, "name": name, "duration": dur, "source": "temp_playlist", "index": i}
                        )
                else:
                    start_i = self.temp_playlist_index.get(gid, 0)
                    if start_i >= len(playlist):
                        start_i = 0
                    auto_total += max(0, len(playlist) - start_i)
                    for offset, p in enumerate(playlist[start_i : start_i + slot_left]):
                        name, dur = self._track_meta_fast(p)
                        auto_items.append(
                            {
                                "path": p,
                                "name": name,
                                "duration": dur,
                                "source": "temp_playlist",
                                "index": start_i + offset,
                            }
                        )
            elif self.config.autoplay_mode == "sequential":
                total_lib = len(self.sorted_music_paths)
                auto_total += total_lib
                hist = self.played_history.get(gid, []) if gid else []
                start_i = 0
                if hist:
                    try:
                        start_i = (self.sorted_music_paths.index(hist[-1]) + 1) % total_lib
                    except ValueError:
                        start_i = 0
                for k in range(min(slot_left, total_lib)):
                    real_i = (start_i + k) % total_lib
                    p = self.sorted_music_paths[real_i]
                    name, dur = self._track_meta_fast(p)
                    auto_items.append(
                        {"path": p, "name": name, "duration": dur, "source": "seq_preview", "index": real_i}
                    )
            else:
                auto_random_live = True

        for item in user_items:
            item["rel"] = (self._files_by_path.get(item["path"]) or {}).get("relative", "")
        for item in auto_items:
            item["rel"] = (self._files_by_path.get(item["path"]) or {}).get("relative", "")

        return {
            "user_items": user_items,
            "user_total": len(user_items),
            "auto_items": auto_items,
            "auto_total": auto_total,
            "autoplay_enabled": bool(self.config.autoplay_enabled),
            "auto_random_live": auto_random_live,
        }

    def emit_queue_state(self, guild_id: Optional[int] = None) -> None:
        try:
            self.queue_updated.emit(self.build_queue_snapshot(guild_id))
        except Exception:
            pass

    def get_next_song_no_repeats(self, guild_id: int) -> Optional[str]:
        if not self.is_running:
            return None
        if not self.sorted_music_paths:
            self.get_sorted_music_files()
            if not self.sorted_music_paths:
                return None

        playlist = self._ensure_temp_playlist(guild_id)
        if self.config.autoplay_mode == "shuffle":
            return playlist.pop(0) if playlist else None

        current_index = self.temp_playlist_index.get(guild_id, 0)
        if current_index >= len(playlist):
            self.log(self.tr.t("all_songs_played"))
            current_index = 0
        if not playlist:
            return None
        song_path = playlist[current_index]
        self.temp_playlist_index[guild_id] = current_index + 1
        return song_path

    def get_next_auto_song(self, guild_id: int) -> Optional[str]:
        if not self.config.autoplay_enabled or not self.is_running:
            return None
        if not self.sorted_music_paths:
            self.get_sorted_music_files()
            if not self.sorted_music_paths:
                return None

        if self.config.exclude_repeats:
            return self.get_next_song_no_repeats(guild_id)

        history = self.played_history.setdefault(guild_id, [])
        if self.config.autoplay_mode == "shuffle":
            available = [p for p in self.sorted_music_paths if p not in history[-5:]]
            if not available:
                available = self.sorted_music_paths
                history.clear()
            selected = random.choice(available)
        else:
            if not history:
                selected = self.sorted_music_paths[0]
            else:
                try:
                    next_index = self.sorted_music_paths.index(history[-1]) + 1
                    selected = (
                        self.sorted_music_paths[next_index]
                        if next_index < len(self.sorted_music_paths)
                        else self.sorted_music_paths[0]
                    )
                except ValueError:
                    selected = self.sorted_music_paths[0]

        history.append(selected)
        return selected

    def refresh_music_list(self) -> list[dict]:
        files = self.get_sorted_music_files()
        self.apply_scanned_files(files, reset_playlists=True)
        return files

    def reset_temp_playlist(self, guild_id: Optional[int] = None) -> None:
        if guild_id is not None:
            self.temp_playlist.pop(guild_id, None)
            self.temp_playlist_index.pop(guild_id, None)
        else:
            self.temp_playlist.clear()
            self.temp_playlist_index.clear()

    # ─────────────────────────────────────────────────────────────
    #  Голосовое подключение и каналы
    # ─────────────────────────────────────────────────────────────
    def _matches_followed_user(self, member: discord.Member) -> bool:
        if self.config.follow_mode != 2 or not self.config.follow_user_id:
            return False
        uid = self.config.follow_user_id.strip().lower()
        if not uid:
            return False
        return (
            str(member.id) == uid
            or member.name.lower() == uid
            or member.display_name.lower() == uid
        )

    def _find_followed_user_channel(self, guild: discord.Guild) -> Optional[discord.VoiceChannel]:
        if self.config.follow_mode != 2 or not self.config.follow_user_id:
            return None
        for vc in guild.voice_channels:
            for member in vc.members:
                if not member.bot and self._matches_followed_user(member):
                    return vc
        return None

    def _resolve_text_channel(self, guild: discord.Guild, state: GuildPlaybackState):
        if state.text_channel_id:
            ch = guild.get_channel(state.text_channel_id)
            if ch and hasattr(ch, "send"):
                return ch
        if self.config.default_guild_id == guild.id and self.config.default_text_channel_id:
            ch = guild.get_channel(int(self.config.default_text_channel_id))
            if ch and hasattr(ch, "send"):
                state.text_channel_id = ch.id
                return ch
        return None

    async def _connect_voice_safe(
        self, guild: discord.Guild, channel: discord.VoiceChannel
    ) -> tuple[Optional[discord.VoiceClient], bool]:
        """Безопасное подключение к голосовому каналу с очисткой мёртвого VoiceClient."""
        state = self._state(guild.id)
        try:
            vc = guild.voice_client
            joined_fresh = False
            if vc is not None and not vc.is_connected():
                state.intentional_disconnect = True
                try:
                    await vc.disconnect(force=True)
                except Exception:
                    pass
                state.intentional_disconnect = False
                vc = None

            if vc is None:
                vc = await channel.connect(reconnect=True, timeout=20.0)
                joined_fresh = True
            elif vc.channel != channel:
                await vc.move_to(channel)
                joined_fresh = True

            state.last_active_voice_channel_id = channel.id
            self.current_guild_id = guild.id
            return (vc, joined_fresh)
        except Exception as err:
            self.log(self.tr.t("failed_connect_channel").format(str(err)), is_error=True)
            return (None, False)

    async def ensure_voice_connection(self, ctx) -> tuple[Optional[discord.VoiceClient], bool]:
        author_voice = getattr(ctx.author, "voice", None)
        if not author_voice or not author_voice.channel:
            await ctx.send(self.tr.t("not_in_voice"))
            return (None, False)
        return await self._connect_voice_safe(ctx.guild, author_voice.channel)

    def _make_headless_ctx(self, guild: discord.Guild, voice_channel: Optional[discord.VoiceChannel]) -> HeadlessContext:
        state = self._state(guild.id)
        text_ch = self._resolve_text_channel(guild, state)
        return HeadlessContext(self.bot, guild, text_ch, voice_channel)

    def _build_player_embed(self, guild_id: int, status_override: str = "") -> discord.Embed:
        state = self._state(guild_id)
        tr = self.tr
        guild = self.bot.get_guild(guild_id) if self.bot else None
        vc = guild.voice_client if guild else None

        if status_override == "sleeping" or state.idle_sleeping:
            embed = discord.Embed(
                title=tr.t("sleeping_status"),
                description=tr.t("dc_card_sleeping"),
                color=0x5C6BC0,
            )
            return embed

        if status_override == "stopped" or not state.current_song:
            embed = discord.Embed(
                title=tr.t("dc_card_stopped"),
                color=0x616161,
            )
            return embed

        cur = state.current_song
        is_paused = bool(state.manual_paused or (vc and vc.is_paused()))
        color = 0xFFA726 if is_paused else 0x2196F3
        status_label = tr.t("dc_card_paused") if is_paused else tr.t("dc_card_playing")
        source_label = tr.t("dc_source_user") if cur.get("is_user") else tr.t("dc_source_auto")

        embed = discord.Embed(
            title=cur.get("name") or "—",
            color=color,
        )
        embed.set_author(name=f"{status_label}  ·  {source_label}")

        dur = int(cur.get("duration") or 0)
        pos = state.elapsed_seconds
        dur_str = f"`{_format_mmss(pos)} / {_format_mmss(dur)}`" if dur > 0 else f"`{_format_mmss(pos)}`"
        vol_pct = int(round(self.config.volume * 100))
        mode_txt = tr.t("shuffle" if self.config.autoplay_mode == "shuffle" else "sequential")
        auto_txt = f"{mode_txt}" if self.config.autoplay_enabled else tr.t("follow_mode_0")
        if state.loop_mode in ("track", "queue"):
            auto_txt = f"{auto_txt} · {tr.t(f'dc_btn_loop_{state.loop_mode}')}"

        embed.add_field(name=tr.t("dc_field_duration"), value=dur_str, inline=True)
        embed.add_field(name=tr.t("dc_field_volume"), value=f"`{vol_pct}%`", inline=True)
        embed.add_field(name=tr.t("dc_field_mode"), value=auto_txt, inline=True)

        user_q = state.queue.user_queue
        if user_q:
            lines = [f"`{i}.` {get_track_name_from_file(p)}" for i, p in enumerate(user_q[:3], 1)]
            if len(user_q) > 3:
                lines.append(tr.t("and_more").format(len(user_q) - 3))
            embed.add_field(
                name=tr.t("dc_field_next").format(len(user_q)),
                value="\n".join(lines),
                inline=False,
            )

        if vc and vc.channel:
            embed.set_footer(text=tr.t("dc_footer_channel").format(vc.channel.name))
        return embed

    def _build_player_view(self, guild_id: int) -> PlayerControlView:
        state = self._state(guild_id)
        guild = self.bot.get_guild(guild_id) if self.bot else None
        vc = guild.voice_client if guild else None
        is_paused = bool(state.manual_paused or (vc and vc.is_paused()))
        return PlayerControlView(
            self,
            guild_id,
            is_paused=is_paused,
            loop_mode=state.loop_mode,
        )

    def set_loop_mode(
        self,
        guild_id: int,
        mode: Optional[str] = None,
        *,
        update_discord_card: bool = True,
    ) -> str:
        state = self._state(guild_id)
        state.loop_mode = mode if mode in LOOP_MODES else next_loop_mode(state.loop_mode)
        self.loop_mode_changed_signal.emit(state.loop_mode)
        self.log(self.tr.t(f"loop_changed_{state.loop_mode}"))
        self.emit_queue_state(guild_id)
        if update_discord_card and self.bot and self.loop and self.loop.is_running():
            guild = self.bot.get_guild(guild_id)
            if guild:
                asyncio.run_coroutine_threadsafe(self._update_existing_np_message(guild), self.loop)
        return state.loop_mode

    def _apply_pending_session(self, guild_id: int) -> None:
        if not self.config.restore_session:
            self._pending_session = None
            clear_playback_session()
            return
        sess = self._pending_session
        if not sess:
            return
        saved_gid = sess.get("guild_id")
        if saved_gid and int(saved_gid) != int(guild_id):
            return
        self._pending_session = None
        clear_playback_session()

        state = self._state(guild_id)
        saved_loop = str(sess.get("loop_mode") or "off")
        if saved_loop in LOOP_MODES:
            state.loop_mode = saved_loop
            self.loop_mode_changed_signal.emit(saved_loop)

        raw_queue = sess.get("user_queue")
        valid_q = [p for p in (raw_queue if isinstance(raw_queue, list) else []) if isinstance(p, str) and os.path.isfile(p)]
        for p in valid_q:
            state.queue.add_user_track(p)

        cur_path = str(sess.get("current_path") or "").strip()
        pos = max(0, int(sess.get("position") or 0))
        is_user = bool(sess.get("is_user", True))
        if cur_path and os.path.isfile(cur_path):
            state.restored_resume = {
                "path": cur_path,
                "position": pos,
                "is_user": is_user,
            }
            self.log(
                self.tr.t("session_restored_log").format(
                    get_track_name_from_file(cur_path), len(state.queue.user_queue)
                )
            )
        elif valid_q:
            self.log(self.tr.t("session_restored_log").format("—", len(state.queue.user_queue)))
        self.emit_queue_state(guild_id)

    def save_session_state(self) -> None:
        if self._session_saved_on_shutdown:
            return
        self._session_saved_on_shutdown = True
        if not self.config.restore_session:
            clear_playback_session()
            return
        gid = self._resolve_active_guild_id()
        if not gid:
            clear_playback_session()
            return
        state = self.guild_states.get(gid)
        if not state:
            clear_playback_session()
            return
        cur = state.current_song
        cur_path = str((cur or {}).get("path") or "")
        pos = int(state.elapsed_seconds) if cur_path else 0
        user_q = [p for p in state.queue.user_queue if isinstance(p, str) and os.path.isfile(p)]
        if not cur_path and not user_q and state.loop_mode == "off":
            clear_playback_session()
            return
        save_playback_session(
            {
                "guild_id": int(gid),
                "current_path": cur_path if os.path.isfile(cur_path) else "",
                "position": pos,
                "is_user": bool((cur or {}).get("is_user", True)),
                "user_queue": user_q,
                "loop_mode": state.loop_mode,
            }
        )

    async def _announce_now_playing(self, ctx, guild: discord.Guild, display_name: str) -> None:
        """Обновляет одну интерактивную карточку 'Сейчас играет' вместо спама в текстовый чат."""
        state = self._state(guild.id)
        embed = self._build_player_embed(guild.id)
        view = self._build_player_view(guild.id)

        target_channel = getattr(ctx, "channel", None) or self._resolve_text_channel(guild, state)

        if (
            state.now_playing_message_id
            and state.now_playing_channel_id
            and (target_channel is None or state.now_playing_channel_id == target_channel.id)
        ):
            ch = guild.get_channel(state.now_playing_channel_id) or target_channel
            if ch and hasattr(ch, "get_partial_message"):
                try:
                    await ch.get_partial_message(state.now_playing_message_id).edit(
                        content=None, embed=embed, view=view
                    )
                    if isinstance(ctx, InteractionReplyContext) and not ctx.responded:
                        try:
                            await ctx.send(
                                self.tr.t("track_play_now").format(display_name), ephemeral=True
                            )
                        except Exception:
                            pass
                    return
                except Exception:
                    state.now_playing_message_id = None

        if isinstance(ctx, InteractionReplyContext) and not ctx.responded:
            try:
                sent = await ctx.send(embed=embed, view=view)
                if sent and getattr(sent, "id", None) and getattr(sent, "channel", None):
                    state.now_playing_message_id = sent.id
                    state.now_playing_channel_id = sent.channel.id
                return
            except Exception:
                pass

        if not target_channel or not hasattr(target_channel, "send"):
            return

        try:
            sent = await target_channel.send(embed=embed, view=view)
            if sent and getattr(sent, "id", None):
                state.now_playing_message_id = sent.id
                state.now_playing_channel_id = target_channel.id
        except Exception:
            pass

    # ─────────────────────────────────────────────────────────────
    #  Автоподключение и режимы пустого канала / Сна
    # ─────────────────────────────────────────────────────────────
    def _arm_empty_channel_timer_if_needed(self, guild: discord.Guild) -> None:
        if self.config.empty_channel_action == "none":
            return
        vc = guild.voice_client
        if not vc or not vc.is_connected() or not vc.channel:
            return
        humans = [m for m in vc.channel.members if not m.bot]
        state = self._state(guild.id)
        if humans:
            state.cancel_empty_timer()
            return
        if state.idle_sleeping or state.empty_watch_task is not None:
            return
        mins = self.config.empty_channel_timeout
        self.log(self.tr.t("log_channel_empty").format(vc.channel.name, mins))
        state.empty_watch_task = asyncio.create_task(self._empty_channel_watch(guild.id))

    async def auto_connect_to_channel(self, is_reconnect: bool = False) -> bool:
        if not self.config.auto_connect_enabled:
            return False
        if (
            not self.config.default_guild_id
            or not self.config.default_voice_channel_id
            or not self.config.default_text_channel_id
        ):
            self.log(self.tr.t("select_server_and_channel"))
            return False

        try:
            guild = self.bot.get_guild(int(self.config.default_guild_id))
            if not guild:
                self.log(self.tr.t("server_not_found").format(self.config.default_guild_id))
                return False

            voice_channel = guild.get_channel(int(self.config.default_voice_channel_id))
            followed_vc = self._find_followed_user_channel(guild)
            if followed_vc is not None:
                voice_channel = followed_vc

            if not voice_channel or not isinstance(voice_channel, discord.VoiceChannel):
                self.log(self.tr.t("selected_channel_not_found"))
                return False

            text_channel = guild.get_channel(int(self.config.default_text_channel_id))
            if not text_channel or not hasattr(text_channel, "send"):
                self.log(self.tr.t("selected_channel_not_found"))
                return False

            state = self._state(guild.id)
            state.text_channel_id = text_channel.id
            state.last_active_voice_channel_id = voice_channel.id
            self.current_guild_id = guild.id
            self._apply_pending_session(guild.id)

            humans = [m for m in voice_channel.members if not m.bot]
            action = self.config.empty_channel_action

            # Не играем в пустоту при старте в пустой канал
            if not humans and action != "none":
                if action == "sleep":
                    state.idle_sleeping = True
                    state.sleep_mode = "sleep"
                    state.sleeping_channel_id = voice_channel.id
                    self.now_playing.emit(self.tr.t("sleeping_status"), "", 0)
                    self.log(self.tr.t("log_sleep_waiting").format(voice_channel.name))
                    return True
                if action == "pause":
                    vc, _ = await self._connect_voice_safe(guild, voice_channel)
                    if not vc:
                        return False
                    state.idle_sleeping = True
                    state.sleep_mode = "pause"
                    state.sleeping_channel_id = voice_channel.id
                    self.now_playing.emit(self.tr.t("sleeping_status"), "", 0)
                    self.log(self.tr.t("log_sleep_waiting").format(voice_channel.name))
                    return True
                if action == "disconnect":
                    self.log(self.tr.t("log_sleep_waiting").format(voice_channel.name))
                    return True

            vc, _ = await self._connect_voice_safe(guild, voice_channel)
            if not vc:
                return False

            state.idle_sleeping = False
            state.sleep_mode = ""
            self.log(self.tr.t("connected_to_channel").format(voice_channel.name, guild.name))

            if not is_reconnect and not _is_voice_active(vc):
                ctx = HeadlessContext(self.bot, guild, text_channel, voice_channel)
                sp = (self.config.startup_song_path or "").strip()
                has_startup = bool(not state.startup_song_played and sp and os.path.isfile(sp))
                if (
                    self.config.autoplay_enabled
                    or state.restored_resume
                    or state.queue.has_user_tracks()
                    or has_startup
                ) and not state.manual_paused:
                    await self._start_next_or_autoplay(ctx, guild.id, allow_startup_song=True)
            return True
        except Exception as err:
            self.log(self.tr.t("failed_connect_channel").format(str(err)), is_error=True)
            return False

    async def _update_existing_np_message(self, guild: discord.Guild, status_override: str = "") -> None:
        state = self._state(guild.id)
        if not state.now_playing_message_id or not state.now_playing_channel_id:
            return
        ch = guild.get_channel(state.now_playing_channel_id)
        if ch and hasattr(ch, "get_partial_message"):
            try:
                embed = self._build_player_embed(guild.id, status_override=status_override)
                view = None if status_override in ("sleeping", "stopped") else self._build_player_view(guild.id)
                await ch.get_partial_message(state.now_playing_message_id).edit(
                    content=None, embed=embed, view=view
                )
            except Exception:
                pass

    async def _enter_sleep_mode(self, guild: discord.Guild, channel_id: int, channel_name: str, reason_log: str) -> None:
        """Завершает текущий трек, сохраняет пользовательскую очередь, выходит из голоса и ждёт людей."""
        state = self._state(guild.id)
        async with state.play_lock:
            state.cancel_empty_timer()
            state.play_generation += 1
            state.idle_sleeping = True
            state.sleep_mode = "sleep"
            state.sleeping_channel_id = channel_id
            state.manual_paused = False
            state.queue.clear_auto_queue()
            state.current_song = None

            self.pause_state_signal.emit(False)
            self.update_progress_signal.emit(0, 0)
            self.now_playing.emit(self.tr.t("sleeping_status"), "", 0)
            self.emit_queue_state(guild.id)
            self.log(reason_log)

            vc = guild.voice_client
            if vc:
                state.intentional_disconnect = True
                try:
                    if vc.is_playing() or vc.is_paused():
                        vc.stop()
                    await vc.disconnect(force=False)
                except Exception:
                    pass

            asyncio.create_task(self._update_existing_np_message(guild, "sleeping"))

    async def _wake_from_sleep(self, guild: discord.Guild, target_channel: discord.VoiceChannel, member: discord.Member) -> None:
        state = self._state(guild.id)
        state.cancel_empty_timer()
        was_mode = state.sleep_mode
        state.idle_sleeping = False
        state.sleep_mode = ""

        if was_mode == "pause":
            vc = guild.voice_client
            if not vc or not vc.is_connected() or vc.channel != target_channel:
                vc, _ = await self._connect_voice_safe(guild, target_channel)
            if not vc:
                return
            self.log(self.tr.t("log_resuming").format(member.display_name, target_channel.name))
            if state.manual_paused:
                return
            if vc.is_paused() and state.current_song:
                vc.resume()
                self.pause_state_signal.emit(False)
                cur = state.current_song
                self.now_playing.emit(cur["name"], cur["path"], cur.get("duration", 0))
            elif not vc.is_playing():
                ctx = self._make_headless_ctx(guild, target_channel)
                await self._start_next_or_autoplay(ctx, guild.id, allow_startup_song=not state.startup_song_played)
            return

        # Режим "sleep" (бот был вне канала): заходим и начинаем следующий трек с 0:00
        self.log(self.tr.t("log_sleep_waking").format(member.display_name, target_channel.name))
        vc, _ = await self._connect_voice_safe(guild, target_channel)
        if not vc:
            state.idle_sleeping = True
            state.sleep_mode = "sleep"
            return
        ctx = self._make_headless_ctx(guild, target_channel)
        await self._start_next_or_autoplay(ctx, guild.id, allow_startup_song=False)

    async def _empty_channel_watch(self, guild_id: int) -> None:
        state = self._state(guild_id)
        try:
            timeout_sec = max(1, self.config.empty_channel_timeout) * 60
            await asyncio.sleep(timeout_sec)
            if not self.is_running or not self.bot:
                return
            guild = self.bot.get_guild(guild_id)
            if not guild:
                return
            vc = guild.voice_client
            if not vc or not vc.is_connected() or not vc.channel:
                return
            humans = [m for m in vc.channel.members if not m.bot]
            if humans:
                return

            ch_id = vc.channel.id
            ch_name = vc.channel.name
            mins = self.config.empty_channel_timeout
            action = self.config.empty_channel_action

            if action == "pause":
                state.idle_sleeping = True
                state.sleep_mode = "pause"
                state.sleeping_channel_id = ch_id
                if vc.is_playing():
                    vc.pause()
                    self.pause_state_signal.emit(True)
                elif not state.current_song:
                    self.now_playing.emit(self.tr.t("sleeping_status"), "", 0)
                self.log(self.tr.t("log_empty_pause").format(ch_name, mins))

            elif action == "sleep":
                await self._enter_sleep_mode(
                    guild,
                    ch_id,
                    ch_name,
                    self.tr.t("log_empty_sleep").format(ch_name, mins),
                )

            elif action == "disconnect":
                async with state.play_lock:
                    state.play_generation += 1
                    state.idle_sleeping = False
                    state.sleep_mode = ""
                    state.sleeping_channel_id = None
                    state.last_active_voice_channel_id = None
                    state.manual_paused = False
                    state.queue.clear_all()
                    state.current_song = None
                    self.pause_state_signal.emit(False)
                    self.update_progress_signal.emit(0, 0)
                    self.now_playing.emit(self.tr.t("stopped"), "", 0)
                    self.emit_queue_state(guild_id)
                    self.log(self.tr.t("log_empty_disconnect").format(ch_name, mins))
                    state.intentional_disconnect = True
                    try:
                        if vc.is_playing() or vc.is_paused():
                            vc.stop()
                        await vc.disconnect(force=False)
                    except Exception:
                        pass

        except asyncio.CancelledError:
            pass
        except Exception as err:
            self.log(self.tr.t("log_empty_error").format(err), is_error=True)
        finally:
            if state.empty_watch_task is asyncio.current_task():
                state.empty_watch_task = None

    # ─────────────────────────────────────────────────────────────
    #  Ядро воспроизведения (без блокировок AudioPlayer)
    # ─────────────────────────────────────────────────────────────
    async def enqueue_or_play_user_track(
        self, ctx, file_path: str, display_name: str, *, playnext: bool = False
    ) -> None:
        guild = ctx.guild
        state = self._state(guild.id)
        vc = guild.voice_client

        # Учитываем и воспроизведение, и паузу!
        if _is_voice_active(vc):
            if playnext:
                state.queue.add_user_track_next(file_path)
                msg = self.tr.t("track_added_next").format(display_name)
                self.log(self.tr.t("track_added_next_log").format(display_name))
            else:
                state.queue.add_user_track(file_path)
                msg = self.tr.t("track_added").format(display_name)
                self.log(self.tr.t("track_added_queue_log").format(display_name))
            if isinstance(ctx, InteractionReplyContext):
                await ctx.send(msg, ephemeral=True)
            else:
                await ctx.send(msg)
            self.emit_queue_state(guild.id)
            asyncio.create_task(self._update_existing_np_message(guild))
        else:
            await self.play_audio(ctx, file_path, is_user=True)

    async def _start_next_or_autoplay(
        self, ctx, guild_id: int, *, allow_startup_song: bool = False
    ) -> None:
        state = self._state(guild_id)
        if state.restored_resume:
            res = state.restored_resume
            state.restored_resume = None
            res_path = str(res.get("path") or "")
            if res_path and os.path.isfile(res_path):
                await self.play_audio(
                    ctx,
                    res_path,
                    is_user=bool(res.get("is_user", True)),
                    start_seconds=max(0, int(res.get("position") or 0)),
                    allow_startup_song=False,
                )
                return

        next_file, next_is_user = state.queue.get_next_track()
        if next_file:
            await self.play_audio(
                ctx, next_file, is_user=next_is_user, allow_startup_song=allow_startup_song
            )
            return

        if self.config.autoplay_enabled and self.is_running:
            next_song = self.get_next_auto_song(guild_id)
            if next_song:
                await self.play_audio(
                    ctx, next_song, is_user=False, allow_startup_song=allow_startup_song
                )
            else:
                self.log(self.tr.t("no_tracks_autoplay"))
                self.now_playing.emit(self.tr.t("stopped"), "", 0)
                self.emit_queue_state(guild_id)
        else:
            sp = (self.config.startup_song_path or "").strip()
            if allow_startup_song and not state.startup_song_played and sp and os.path.isfile(sp):
                state.startup_song_played = True
                await self.play_audio(ctx, sp, is_user=True, allow_startup_song=False)
                return
            self.log(self.tr.t("playback_finished"))
            self.now_playing.emit(self.tr.t("stopped"), "", 0)
            self.emit_queue_state(guild_id)

    def _schedule_track_finished(self, guild_id: int, generation: int, error: Optional[Exception]) -> None:
        if not self.loop or not self.loop.is_running():
            return
        self.loop.call_soon_threadsafe(
            lambda: asyncio.create_task(self._on_track_finished(guild_id, generation, error))
        )

    async def _on_track_finished(self, guild_id: int, generation: int, error: Optional[Exception]) -> None:
        if error:
            self.log(self.tr.t("playback_error_log").format(str(error)), is_error=True)

        if not self.is_running or not self.bot:
            return
        state = self._state(guild_id)
        if generation != state.play_generation:
            return

        guild = self.bot.get_guild(guild_id)
        if not guild:
            return

        interrupted_song = state.current_song
        interrupted_pos = state.elapsed_seconds

        vc = guild.voice_client
        if not vc or not vc.is_connected():
            # Голосовой сокет мигнул — пробуем мягко восстановить соединение и трек!
            self.log(self.tr.t("log_no_voice"))
            await self._recover_voice_and_playback(guild, interrupted_song, interrupted_pos)
            return

        state.current_song = None
        self.update_progress_signal.emit(0, 0)

        if state.idle_sleeping:
            return

        ctx = self._make_headless_ctx(guild, vc.channel)
        finished_path = str((interrupted_song or {}).get("path") or "")
        finished_is_user = bool((interrupted_song or {}).get("is_user", True))

        if state.loop_mode == "track" and finished_path and os.path.isfile(finished_path):
            await self.play_audio(
                ctx,
                finished_path,
                is_user=finished_is_user,
                allow_startup_song=False,
                record_previous=False,
            )
            return

        if finished_path:
            state.push_history(finished_path)
            if state.loop_mode == "queue" and (finished_is_user or state.queue.has_user_tracks()):
                state.queue.add_user_track(finished_path)

        await self._start_next_or_autoplay(ctx, guild_id, allow_startup_song=False)

    async def play_audio(
        self,
        ctx,
        file_path: str,
        is_user: bool = True,
        force_play: bool = False,
        start_seconds: int = 0,
        allow_startup_song: bool = True,
        record_previous: bool = True,
    ) -> None:
        guild: discord.Guild = ctx.guild
        guild_id = guild.id
        state = self._state(guild_id)

        if getattr(ctx, "channel", None) and hasattr(ctx.channel, "send"):
            state.text_channel_id = ctx.channel.id

        async with state.play_lock:
            vc = guild.voice_client

            if _is_voice_active(vc) and not force_play:
                display_name = await asyncio.to_thread(get_track_name_from_file, file_path)
                if is_user:
                    state.queue.add_user_track(file_path)
                    q_info = state.queue.get_queue_info()
                    self.log(self.tr.t("track_added_queue").format(q_info["user"], display_name))
                elif not state.queue.has_user_tracks():
                    state.queue.add_auto_track(file_path)
                else:
                    self.log(self.tr.t("skipping_auto").format(display_name))
                self.emit_queue_state(guild_id)
                return

            if force_play and vc and (vc.is_playing() or vc.is_paused()):
                prev_cur = (state.current_song or {}).get("path")
                if record_previous and prev_cur and prev_cur != file_path:
                    state.push_history(prev_cur)
                state.play_generation += 1
                if start_seconds == 0:
                    state.manual_paused = False
                vc.stop()

            if not os.path.isfile(file_path):
                missing_name = os.path.basename(file_path)
                self.log(self.tr.t("file_not_found_log").format(missing_name))
                await ctx.send(self.tr.t("file_not_found").format(missing_name))
                next_file, next_is_user = state.queue.get_next_track()
                if next_file:
                    asyncio.create_task(self.play_audio(ctx, next_file, is_user=next_is_user))
                elif self.config.autoplay_enabled and self.is_running:
                    auto_song = self.get_next_auto_song(guild_id)
                    if auto_song:
                        asyncio.create_task(self.play_audio(ctx, auto_song, is_user=False))
                return

            vc, joined_fresh = await self.ensure_voice_connection(ctx)
            if not vc:
                return

            state.idle_sleeping = False
            state.sleep_mode = ""

            sp = (self.config.startup_song_path or "").strip()
            if (
                allow_startup_song
                and not state.startup_song_played
                and (joined_fresh or not state.current_song)
                and sp
                and os.path.isfile(sp)
                and not force_play
                and start_seconds == 0
            ):
                state.startup_song_played = True
                try:
                    same = os.path.normcase(os.path.abspath(sp)) == os.path.normcase(os.path.abspath(file_path))
                except Exception:
                    same = False
                if not same:
                    if is_user:
                        state.queue.add_user_track_next(file_path)
                    else:
                        state.queue.add_auto_track(file_path)
                    file_path = sp
                    is_user = True
            elif joined_fresh:
                state.startup_song_played = True

            display_name, duration = await asyncio.to_thread(
                lambda p: (get_track_name_from_file(p), get_track_duration(p)), file_path
            )

            try:
                audio_source = await asyncio.to_thread(
                    create_ffmpeg_source,
                    file_path,
                    self.config.ffmpeg_path,
                    self.config.volume,
                    self.config.normalize_audio,
                    start_seconds,
                )
                state.play_generation += 1
                gen = state.play_generation

                vc.play(
                    audio_source,
                    after=lambda err, g=guild_id, expected=gen: self._schedule_track_finished(g, expected, err),
                )

                self.played_history.setdefault(guild_id, []).append(file_path)
                self.current_guild_id = guild_id
                state.restored_resume = None
                state.queue.current_is_user = is_user
                state.current_song = {
                    "path": file_path,
                    "name": display_name,
                    "is_user": is_user,
                    "duration": duration,
                    "source": audio_source,
                }

                self.now_playing.emit(display_name, file_path, duration)
                self.update_progress_signal.emit(start_seconds, duration)
                self.emit_queue_state(guild_id)

                if state.manual_paused:
                    vc.pause()
                    self.pause_state_signal.emit(True)
                else:
                    self.pause_state_signal.emit(False)

                self._arm_empty_channel_timer_if_needed(guild)
                self.log(self.tr.t("playing").format(display_name))
                asyncio.create_task(self._announce_now_playing(ctx, guild, display_name))

            except Exception as err:
                self.log(self.tr.t("playback_error_log").format(str(err)), is_error=True)
                await ctx.send(self.tr.t("playback_error"))
                next_file, next_is_user = state.queue.get_next_track()
                if next_file:
                    asyncio.create_task(self.play_audio(ctx, next_file, is_user=next_is_user))
                elif self.config.autoplay_enabled and self.is_running:
                    auto_song = self.get_next_auto_song(guild_id)
                    if auto_song:
                        asyncio.create_task(self.play_audio(ctx, auto_song, is_user=False))

    async def skip_track(self, ctx, *, silent: bool = False) -> None:
        guild = ctx.guild
        guild_id = guild.id
        state = self._state(guild_id)
        vc = guild.voice_client

        if vc and (vc.is_playing() or vc.is_paused()):
            prev_song = state.current_song or {}
            current_name = prev_song.get("name", "unknown track")
            prev_path = prev_song.get("path", "")
            prev_is_user = bool(prev_song.get("is_user", True))
            if prev_path:
                state.push_history(prev_path)
                if state.loop_mode == "queue" and (prev_is_user or state.queue.has_user_tracks()):
                    state.queue.add_user_track(prev_path)
            state.play_generation += 1
            state.manual_paused = False
            state.current_song = None
            vc.stop()
            self.pause_state_signal.emit(False)
            self.log(self.tr.t("skipping_log").format(current_name))
            if not silent:
                if isinstance(ctx, InteractionReplyContext):
                    await ctx.send(self.tr.t("skipping").format(current_name), ephemeral=True)
                elif not state.now_playing_message_id:
                    await ctx.send(self.tr.t("skipping").format(current_name))
            head_ctx = self._make_headless_ctx(guild, vc.channel)
            await self._start_next_or_autoplay(head_ctx, guild_id, allow_startup_song=False)
        else:
            if isinstance(ctx, InteractionReplyContext):
                await ctx.send(self.tr.t("nothing_playing"), ephemeral=True)
            elif not silent:
                await ctx.send(self.tr.t("nothing_playing"))

    async def prev_track(self, ctx, *, silent: bool = False) -> None:
        guild = ctx.guild
        guild_id = guild.id
        state = self._state(guild_id)
        vc = guild.voice_client

        prev_path = state.pop_previous()
        if not prev_path:
            if state.current_song and vc and (vc.is_playing() or vc.is_paused()) and state.elapsed_seconds > 3:
                await self.seek_track(ctx, 0, silent=silent)
                return
            if isinstance(ctx, InteractionReplyContext):
                await ctx.send(self.tr.t("prev_no_history"), ephemeral=True)
            elif not silent:
                await ctx.send(self.tr.t("prev_no_history"))
            else:
                self.log(self.tr.t("prev_no_history"))
            return

        cur_song = state.current_song
        if cur_song and cur_song.get("path") and os.path.isfile(cur_song["path"]):
            if cur_song["path"] != prev_path:
                state.queue.add_user_track_next(cur_song["path"])
        state.current_song = None

        display_name = get_track_name_from_file(prev_path)
        self.log(self.tr.t("prev_playing_log").format(display_name))
        head_ctx = self._make_headless_ctx(guild, vc.channel if vc else None) if silent else ctx
        await self.play_audio(
            head_ctx,
            prev_path,
            is_user=True,
            force_play=True,
            allow_startup_song=False,
            record_previous=False,
        )

    async def seek_track(self, ctx, seconds: int, *, silent: bool = False) -> None:
        guild = ctx.guild
        guild_id = guild.id
        state = self._state(guild_id)
        vc = guild.voice_client
        cur = state.current_song

        if not cur or not vc or not (vc.is_playing() or vc.is_paused()):
            if isinstance(ctx, InteractionReplyContext):
                await ctx.send(self.tr.t("nothing_playing"), ephemeral=True)
            elif not silent:
                await ctx.send(self.tr.t("nothing_playing"))
            return

        dur = int(cur.get("duration") or 0)
        target_sec = max(0, int(seconds))
        if dur > 1 and target_sec >= dur:
            target_sec = dur - 1

        was_paused = bool(state.manual_paused or vc.is_paused())
        file_path = cur["path"]
        is_user = bool(cur.get("is_user", True))
        state.manual_paused = was_paused

        head_ctx = self._make_headless_ctx(guild, vc.channel)
        await self.play_audio(
            head_ctx,
            file_path,
            is_user=is_user,
            force_play=True,
            start_seconds=target_sec,
            allow_startup_song=False,
            record_previous=False,
        )
        time_str = _format_mmss(target_sec)
        self.log(self.tr.t("seek_done_log").format(time_str))
        if not silent:
            if isinstance(ctx, InteractionReplyContext):
                await ctx.send(self.tr.t("seek_done").format(time_str), ephemeral=True)
            elif not state.now_playing_message_id:
                await ctx.send(self.tr.t("seek_done").format(time_str))

    async def stop_playback(self, ctx, *, silent: bool = False) -> None:
        guild = ctx.guild
        guild_id = guild.id
        state = self._state(guild_id)
        vc = guild.voice_client

        async with state.play_lock:
            state.cancel_empty_timer()
            state.play_generation += 1
            state.queue.clear_all()
            state.manual_paused = False
            state.idle_sleeping = False
            state.sleep_mode = ""
            state.sleeping_channel_id = None
            state.last_active_voice_channel_id = None
            state.current_song = None
            state.restored_resume = None
            clear_playback_session()
            self.pause_state_signal.emit(False)
            self.update_progress_signal.emit(0, 0)

            if vc:
                state.intentional_disconnect = True
                if vc.is_playing() or vc.is_paused():
                    vc.stop()
                await vc.disconnect(force=False)

            self.now_playing.emit(self.tr.t("stopped"), "", 0)
            self.emit_queue_state(guild_id)
            self.log(self.tr.t("stopped_and_cleared_log"))
            asyncio.create_task(self._update_existing_np_message(guild, "stopped"))
            if not silent:
                if isinstance(ctx, InteractionReplyContext):
                    await ctx.send(self.tr.t("stopped_and_cleared"), ephemeral=True)
                elif not state.now_playing_message_id:
                    await ctx.send(self.tr.t("stopped_and_cleared"))

    def _format_queue_text(self, guild_id: int) -> str:
        state = self._state(guild_id)
        queue_info = state.queue.get_queue_info()
        if queue_info["user"] == 0 and queue_info["auto"] == 0 and not state.current_song:
            return self.tr.t("queue_empty")

        response = self.tr.t("queue_header") + "\n"
        current = state.current_song
        if current:
            pos_str = _format_mmss(state.elapsed_seconds)
            dur_str = _format_mmss(current.get("duration", 0))
            response += f"{self.tr.t('now_header')} {current['name']} (`{pos_str}/{dur_str}`)\n\n"
        if queue_info["user"] > 0:
            user_tracks = state.queue.get_user_queue_list(10)
            response += self.tr.t("user_queue_header").format(queue_info["user"]) + "\n"
            for i, track in enumerate(user_tracks, 1):
                response += f"{i}. {get_track_name_from_file(track)}\n"
            if queue_info["user"] > 10:
                response += self.tr.t("and_more").format(queue_info["user"] - 10) + "\n"
            response += "\n"
        if queue_info["auto"] > 0:
            auto_tracks = state.queue.get_auto_queue_list(10)
            response += self.tr.t("auto_queue_header").format(queue_info["auto"]) + "\n"
            for i, track in enumerate(auto_tracks, 1):
                response += f"{i}. {get_track_name_from_file(track)}\n"
            if queue_info["auto"] > 10:
                response += self.tr.t("and_more").format(queue_info["auto"] - 10) + "\n"
        return response

    async def show_queue(self, ctx) -> None:
        response = self._format_queue_text(ctx.guild.id)
        if isinstance(ctx, InteractionReplyContext):
            await ctx.send(_truncate_discord_message(response), ephemeral=True)
        else:
            await ctx.send(_truncate_discord_message(response))

    async def clear_queue(self, ctx) -> None:
        guild_id = ctx.guild.id
        state = self._state(guild_id)
        user_count = len(state.queue.user_queue)
        total = user_count + len(state.queue.auto_queue)
        if total == 0:
            await ctx.send(self.tr.t("queue_empty"))
            return
        state.queue.clear_all()
        self.emit_queue_state(guild_id)
        asyncio.create_task(self._update_existing_np_message(ctx.guild))
        msg = self.tr.t("queue_cleared").format(user_count)
        if isinstance(ctx, InteractionReplyContext):
            await ctx.send(msg, ephemeral=True)
        else:
            await ctx.send(msg)
        self.log(self.tr.t("queue_cleared_log").format(user_count))

    async def delete_file_from_disk(self, file_path: str, ctx=None) -> bool:
        try:
            if not os.path.exists(file_path):
                if ctx:
                    await ctx.send(self.tr.t("delete_file_not_found"))
                self.log(self.tr.t("delete_file_not_found"), is_error=True)
                return False

            display_name = get_track_name_from_file(file_path)
            for gid, st in self.guild_states.items():
                st.queue.remove_path(file_path)
                if st.current_song and st.current_song.get("path") == file_path:
                    guild = self.bot.get_guild(gid) if self.bot else None
                    vc = guild.voice_client if guild else None
                    st.play_generation += 1
                    st.current_song = None
                    if vc and (vc.is_playing() or vc.is_paused()):
                        vc.stop()

            await asyncio.sleep(0.3)
            os.remove(file_path)
            files = await asyncio.to_thread(scan_music_folder_files, self.config)
            self.apply_scanned_files(files)
            self.music_list_updated.emit(files)

            if ctx:
                await ctx.send(self.tr.t("delete_success").format(display_name))
            self.log(self.tr.t("delete_success").format(display_name))
            return True
        except Exception as err:
            error_msg = self.tr.t("delete_error").format(str(err))
            if ctx:
                await ctx.send(error_msg)
            self.log(error_msg, is_error=True)
            return False

    async def delete_current_track_confirmed(self, ctx, file_path: str, display_name: str, guild_id: int) -> None:
        await ctx.send(self.tr.t("delete_current"))
        state = self._state(guild_id)
        vc = ctx.guild.voice_client
        state.play_generation += 1
        if vc:
            if vc.is_playing() or vc.is_paused():
                vc.stop()
            if vc.source:
                try:
                    vc.source.cleanup()
                except Exception:
                    pass
                vc.source = None
            await asyncio.sleep(0.5)

        state.current_song = None
        state.queue.remove_path(file_path)
        if guild_id in self.played_history:
            self.played_history[guild_id] = [f for f in self.played_history[guild_id] if f != file_path]
        if guild_id in self.temp_playlist:
            self.temp_playlist[guild_id] = [f for f in self.temp_playlist[guild_id] if f != file_path]
        self.now_playing.emit(self.tr.t("stopped"), "", 0)
        await asyncio.sleep(0.3)

        try:
            os.remove(file_path)
            self.log(self.tr.t("delete_success").format(display_name))
            await ctx.send(self.tr.t("delete_success").format(display_name))
            files = await asyncio.to_thread(scan_music_folder_files, self.config)
            self.apply_scanned_files(files)
            self.music_list_updated.emit(files)
        except Exception as err:
            error_msg = self.tr.t("delete_error").format(str(err))
            await ctx.send(error_msg)
            self.log(error_msg, is_error=True)
            return

        if vc and vc.is_connected():
            head_ctx = self._make_headless_ctx(ctx.guild, vc.channel)
            await self._start_next_or_autoplay(head_ctx, guild_id, allow_startup_song=False)

    # ─────────────────────────────────────────────────────────────
    #  Восстановление голоса (Voice Watchdog) и фоновые задачи
    # ─────────────────────────────────────────────────────────────
    async def _recover_voice_and_playback(
        self,
        guild: discord.Guild,
        interrupted_song: Optional[dict],
        interrupted_pos: int,
    ) -> None:
        state = self._state(guild.id)
        if state.recovering_voice or state.idle_sleeping or not self.is_running:
            return
        if not self.config.reconnect_enabled:
            state.current_song = None
            self.now_playing.emit(self.tr.t("stopped"), "", 0)
            return

        target_id = state.last_active_voice_channel_id or (
            int(self.config.default_voice_channel_id)
            if self.config.auto_connect_enabled
            and self.config.default_guild_id == guild.id
            and self.config.default_voice_channel_id
            else None
        )
        if not target_id:
            self.log(self.tr.t("log_no_saved_channel"))
            state.current_song = None
            self.now_playing.emit(self.tr.t("stopped"), "", 0)
            return

        state.recovering_voice = True
        try:
            # Даём внутреннему реконнекту discord.py несколько секунд
            for _ in range(6):
                if not self.is_running or state.idle_sleeping:
                    return
                vc = guild.voice_client
                if vc and vc.is_connected():
                    break
                await asyncio.sleep(1.0)

            vc = guild.voice_client
            target_ch = guild.get_channel(target_id)
            if not isinstance(target_ch, discord.VoiceChannel):
                return

            humans = [m for m in target_ch.members if not m.bot]
            if not humans and self.config.empty_channel_action == "sleep":
                await self._enter_sleep_mode(
                    guild,
                    target_ch.id,
                    target_ch.name,
                    self.tr.t("log_sleep_waiting").format(target_ch.name),
                )
                return

            if not vc or not vc.is_connected():
                delay = max(1, self.config.reconnect_delay)
                self.log(self.tr.t("log_reconnect_voice").format(delay))
                await asyncio.sleep(delay)
                if not self.is_running or state.idle_sleeping:
                    return
                vc, _ = await self._connect_voice_safe(guild, target_ch)

            if not vc or not vc.is_connected():
                return

            self.log(self.tr.t("log_voice_recovered").format(vc.channel.name))
            ctx = self._make_headless_ctx(guild, vc.channel)

            if interrupted_song and os.path.isfile(interrupted_song["path"]):
                dur = interrupted_song.get("duration", 0)
                resume_at = interrupted_pos if (dur == 0 or interrupted_pos < max(0, dur - 3)) else 0
                state.current_song = None
                await self.play_audio(
                    ctx,
                    interrupted_song["path"],
                    is_user=interrupted_song.get("is_user", False),
                    start_seconds=resume_at,
                    allow_startup_song=False,
                )
            elif not _is_voice_active(vc):
                state.current_song = None
                await self._start_next_or_autoplay(ctx, guild.id, allow_startup_song=False)
        finally:
            state.recovering_voice = False

    async def _voice_watchdog_loop(self) -> None:
        while self.is_running:
            await asyncio.sleep(10.0)
            if not self.is_running or not self.bot or not self._ready:
                continue
            for guild_id, state in list(self.guild_states.items()):
                if state.idle_sleeping or state.recovering_voice or state.play_lock.locked():
                    continue
                guild = self.bot.get_guild(guild_id)
                if not guild:
                    continue
                vc = guild.voice_client
                if state.current_song:
                    if not vc or not vc.is_connected():
                        asyncio.create_task(
                            self._recover_voice_and_playback(guild, state.current_song, state.elapsed_seconds)
                        )
                    elif not vc.is_playing() and not vc.is_paused() and not state.manual_paused:
                        # Плеер остановился после мгновенного переподключения сокета
                        cur = state.current_song
                        pos = state.elapsed_seconds
                        dur = cur.get("duration", 0)
                        ctx = self._make_headless_ctx(guild, vc.channel)
                        state.current_song = None
                        if dur > 0 and pos < max(0, dur - 4):
                            asyncio.create_task(
                                self.play_audio(
                                    ctx,
                                    cur["path"],
                                    is_user=cur.get("is_user", False),
                                    start_seconds=pos,
                                    allow_startup_song=False,
                                )
                            )
                        else:
                            asyncio.create_task(
                                self._start_next_or_autoplay(ctx, guild_id, allow_startup_song=False)
                            )

    async def _library_watch_loop(self) -> None:
        while self.is_running:
            await asyncio.sleep(15.0)
            if not self.is_running or not self._ready or not self.config.music_folder:
                continue
            try:
                files, added, removed = await asyncio.to_thread(scan_music_folder_delta, self.config)
                if added > 0 or removed > 0:
                    self.apply_scanned_files(files)
                    self.music_list_updated.emit(files)
                    self.log(self.tr.t("log_library_updated").format(len(files), added, removed))
            except Exception:
                pass

    async def _progress_broadcast_loop(self) -> None:
        while self.is_running:
            await asyncio.sleep(1.0)
            if not self.is_running or not self.current_guild_id:
                continue
            state = self.guild_states.get(self.current_guild_id)
            if state and state.current_song:
                dur = state.current_song.get("duration", 0)
                self.update_progress_signal.emit(state.elapsed_seconds, dur)

    # ─────────────────────────────────────────────────────────────
    #  Громкость и синхронизация настроек
    # ─────────────────────────────────────────────────────────────
    async def update_volume_all_channels(self) -> None:
        try:
            updated_count = 0
            if not self.bot:
                return
            for guild in self.bot.guilds:
                vc = guild.voice_client
                if vc and vc.source and hasattr(vc.source, "volume"):
                    vc.source.volume = self.config.volume
                    updated_count += 1
            if updated_count > 1:
                self.log(self.tr.t("volume_updated_all").format(updated_count))
        except Exception as err:
            self.log(self.tr.t("error_updating_all_volume").format(str(err)), is_error=True)

    def set_volume_from_remote(self, new_volume: float) -> None:
        self.config.volume = max(0.0, min(1.0, float(new_volume)))
        self.volume_synced_signal.emit(int(round(self.config.volume * 100)))
        self.on_volume_update(self.config.volume)

    def get_guilds_and_channels(self) -> list[dict]:
        guilds_data = []
        if not self.bot or not self._ready:
            return guilds_data

        for guild in self.bot.guilds:
            voice_channels = []
            text_channels = []
            for channel in guild.channels:
                if isinstance(channel, discord.VoiceChannel):
                    voice_channels.append(
                        {"id": channel.id, "name": channel.name, "user_count": len(channel.members)}
                    )
                if hasattr(channel, "send"):
                    is_vc = isinstance(channel, discord.VoiceChannel)
                    text_channels.append(
                        {
                            "id": channel.id,
                            "name": channel.name,
                            "type": "voice" if is_vc else "text",
                            "voice_channel": is_vc,
                        }
                    )
            roles = []
            for role in sorted(getattr(guild, "roles", []), key=lambda r: getattr(r, "position", 0), reverse=True):
                if getattr(role, "is_default", lambda: False)():
                    continue
                color_val = getattr(getattr(role, "color", None), "value", 0)
                roles.append(
                    {
                        "id": role.id,
                        "name": role.name,
                        "color": f"#{color_val:06x}" if color_val else "",
                    }
                )

            members_map: dict[int, dict] = {}
            for m in list(getattr(guild, "members", [])):
                if getattr(m, "bot", False):
                    continue
                members_map[m.id] = {
                    "id": m.id,
                    "name": getattr(m, "display_name", m.name),
                    "username": m.name,
                }
            for vc in getattr(guild, "voice_channels", []):
                for m in getattr(vc, "members", []):
                    if getattr(m, "bot", False) or m.id in members_map:
                        continue
                    members_map[m.id] = {
                        "id": m.id,
                        "name": getattr(m, "display_name", m.name),
                        "username": m.name,
                    }
            members = sorted(members_map.values(), key=lambda x: x["name"].lower())

            guilds_data.append(
                {
                    "id": guild.id,
                    "name": guild.name,
                    "voice_channels": voice_channels,
                    "text_channels": text_channels,
                    "roles": roles,
                    "members": members,
                }
            )
        return guilds_data

    def _build_help_text(self) -> str:
        tr = self.tr
        o = tr.t("help_alias_or")
        return f"""
{tr.t('help_title')}
{tr.t('help_intro')}

{tr.t('help_main')}
{tr.t('cmd_play_random')} ({o} !p)
{tr.t('cmd_play_search')} ({o} !p {tr.t('help_plus_query')})
{tr.t('cmd_playnext')} ({o} !pn, !next)
{tr.t('cmd_prev')} ({o} !back, !b)
{tr.t('cmd_skip')} ({o} !s, !n)
{tr.t('cmd_seek')} ({o} !sk)
{tr.t('cmd_loop')} ({o} !repeat, !lp)
{tr.t('cmd_stop')} ({o} !st, !leave)
{tr.t('cmd_pause')} ({o} !pa)
{tr.t('cmd_resume')} ({o} !res, !r)

{tr.t('help_queue')}
{tr.t('cmd_queue')} ({o} !q, !list)
{tr.t('cmd_current')} ({o} !now, !np)
{tr.t('cmd_clear')} ({o} !cl, !cq)

{tr.t('help_settings')}
{tr.t('cmd_volume')} ({o} !vol, !v)
{tr.t('cmd_shuffle')} ({o} !sh, !rand)
{tr.t('cmd_sequential')} ({o} !seq, !order)
{tr.t('cmd_autoplay')} ({o} !ap, !auto)

{tr.t('cmd_delete')} ({o} !del, !rm)

{tr.t('help_slash')}

{tr.t('help_shorts')}

{tr.t('help_footer')}
""".strip()

    # ─────────────────────────────────────────────────────────────
    #  События и команды Discord
    # ─────────────────────────────────────────────────────────────
    def setup_commands(self) -> None:
        self.bot.remove_command("help")
        self.bot.config = self.config

        @self.bot.event
        async def on_ready():
            self.bot_name = self.bot.user.name
            self._reconnect_attempt = 0
            self.reconnect_signal.emit(0, self.config.reconnect_max)

            is_first_ready = not self._initial_connect_done
            self._ready = True
            self._initial_connect_done = True

            if is_first_ready:
                self.log(self.tr.t("bot_ready").format(self.bot.user.name))
                self.log(self.tr.t("music_folder_log").format(self.config.music_folder))
                if self.config.autoplay_enabled:
                    mode_text = (
                        self.tr.t("shuffle") if self.config.autoplay_mode == "shuffle" else self.tr.t("sequential")
                    )
                    self.log(self.tr.t("auto_mode_log").format(mode_text))
                self.log(self.tr.t("volume_log").format(int(self.config.volume * 100)))
            else:
                self.log(self.tr.t("log_discord_resumed"))

            guilds_data = self.get_guilds_and_channels()
            self.guilds_updated.emit(guilds_data)
            self.status_changed.emit(True)
            self.bot_info_signal.emit(self.bot_name, self.config.autoplay_enabled)

            if is_first_ready and not self.sorted_music_files:
                try:
                    files = await asyncio.to_thread(scan_music_folder_files, self.config)
                except Exception as err:
                    self.log(self.tr.t("error_scanning_folder").format(str(err)), is_error=True)
                    files = []
                self.apply_scanned_files(files)
                self.music_list_updated.emit(files)
                self.log(self.tr.t("found_files_log").format(len(files)))
            elif is_first_ready:
                self.log(self.tr.t("found_files_log").format(len(self.sorted_music_files)))
            self.emit_queue_state()

            if is_first_ready:
                target_gid = (
                    int(self.config.default_guild_id)
                    if self.config.default_guild_id
                    else (self.bot.guilds[0].id if len(self.bot.guilds) == 1 else None)
                )
                if target_gid:
                    self._apply_pending_session(target_gid)
                if self.config.auto_connect_enabled:
                    self.log(self.tr.t("auto_connect_enabled"))
                    await self.auto_connect_to_channel(is_reconnect=False)
            else:
                # Восстанавливаем голос после реконнекта сессии Gateway
                recovered_any = False
                for gid, st in list(self.guild_states.items()):
                    guild = self.bot.get_guild(gid)
                    if guild and st.last_active_voice_channel_id and not st.idle_sleeping:
                        vc = guild.voice_client
                        if not vc or not vc.is_connected():
                            await self._recover_voice_and_playback(guild, st.current_song, st.elapsed_seconds)
                            recovered_any = True
                if not recovered_any and self.config.auto_connect_enabled:
                    await self.auto_connect_to_channel(is_reconnect=True)

            try:
                await self.bot.change_presence(activity=discord.Game(name="/help | !help | Music"))
            except Exception:
                pass

            if not self._slash_synced_once:
                try:
                    synced = await self.bot.tree.sync()
                    self._slash_synced_once = True
                    self.log(self.tr.t("log_slash_synced").format(len(synced)))
                except Exception as err:
                    self.log(self.tr.t("log_slash_sync_fail").format(err), is_error=True)

        @self.bot.event
        async def on_voice_state_update(member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
            guild = member.guild
            guild_id = guild.id
            state = self._state(guild_id)

            # ── Движения самого БОТА ─────────────────────────────────────
            if member == self.bot.user:
                if before.channel is not None and after.channel is None:
                    if state.intentional_disconnect or not self.is_running:
                        if state.intentional_disconnect:
                            self.log(self.tr.t("log_disconnected_intentional").format(before.channel.name))
                        state.intentional_disconnect = False
                        return

                    state.cancel_empty_timer()
                    now = time.monotonic()
                    state.kick_timestamps = [ts for ts in state.kick_timestamps if now - ts <= 30.0]
                    state.kick_timestamps.append(now)

                    # Защита от спора с модератором: 2 выброса подряд за 30 с -> тихий Сон
                    if len(state.kick_timestamps) >= 2:
                        await self._enter_sleep_mode(
                            guild,
                            before.channel.id,
                            before.channel.name,
                            self.tr.t("log_double_kick_sleep").format(before.channel.name),
                        )
                        return

                    self.log(self.tr.t("log_kicked").format(before.channel.name), is_error=True)
                    interrupted = state.current_song
                    pos = state.elapsed_seconds
                    await self._recover_voice_and_playback(guild, interrupted, pos)
                elif before.channel is not None and after.channel is not None and before.channel != after.channel:
                    state.last_active_voice_channel_id = after.channel.id
                    self.log(self.tr.t("log_moved").format(before.channel.name, after.channel.name))
                    self._arm_empty_channel_timer_if_needed(guild)
                return

            if member.bot:
                return

            # ── Движения ПОЛЬЗОВАТЕЛЕЙ ───────────────────────────────────
            vc = guild.voice_client
            bot_connected = bool(vc and vc.is_connected() and vc.channel is not None)

            # 1) Если бот в режиме Сна вне канала — ждём возвращения людей!
            if not bot_connected:
                if state.idle_sleeping and after.channel is not None and before.channel != after.channel:
                    watched_ids: set[int] = set()
                    if state.sleeping_channel_id:
                        watched_ids.add(state.sleeping_channel_id)
                    if (
                        self.config.auto_connect_enabled
                        and self.config.default_guild_id == guild_id
                        and self.config.default_voice_channel_id
                    ):
                        watched_ids.add(int(self.config.default_voice_channel_id))

                    if after.channel.id in watched_ids or self._matches_followed_user(member):
                        await self._wake_from_sleep(guild, after.channel, member)
                return

            # 2) Следование за конкретным пользователем, даже если он зашёл с нуля в другой канал
            if (
                after.channel is not None
                and after.channel != vc.channel
                and before.channel != after.channel
                and self._matches_followed_user(member)
            ):
                self.log(self.tr.t("log_follow_moving").format(member.display_name, after.channel.name))
                try:
                    await vc.move_to(after.channel)
                    state.last_active_voice_channel_id = after.channel.id
                    state.cancel_empty_timer()
                    if state.idle_sleeping:
                        await self._wake_from_sleep(guild, after.channel, member)
                except Exception as err:
                    self.log(self.tr.t("log_follow_error").format(err), is_error=True)
                return

            # 3) Пользователь вышел из канала бота
            if before.channel == vc.channel and after.channel != vc.channel:
                humans = [m for m in vc.channel.members if not m.bot]
                if after.channel is not None and self.config.follow_mode == 1 and not humans:
                    self.log(self.tr.t("log_follow_moving").format(member.display_name, after.channel.name))
                    try:
                        await vc.move_to(after.channel)
                        state.last_active_voice_channel_id = after.channel.id
                        state.cancel_empty_timer()
                    except Exception as err:
                        self.log(self.tr.t("log_follow_error").format(err), is_error=True)
                    return

                if not humans and self.config.empty_channel_action != "none":
                    self._arm_empty_channel_timer_if_needed(guild)

            # 4) Пользователь зашёл в канал бота
            elif after.channel == vc.channel and before.channel != vc.channel:
                if state.cancel_empty_timer():
                    self.log(self.tr.t("log_user_returned").format(member.display_name, vc.channel.name))
                if state.idle_sleeping:
                    await self._wake_from_sleep(guild, vc.channel, member)

        @self.bot.event
        async def on_error(event, *_args, **_kwargs):
            err = traceback.format_exc()
            self.log(self.tr.t("log_discord_error").format(event, err), is_error=True)

        @self.bot.event
        async def on_disconnect():
            if self.is_running:
                self.log(self.tr.t("log_discord_disconnected"), is_error=True)

        @self.bot.event
        async def on_resumed():
            self.log(self.tr.t("log_discord_resumed"))
            self._reconnect_attempt = 0
            self.reconnect_signal.emit(0, self.config.reconnect_max)

        # ── Префиксные команды (!) ───────────────────────────────────────
        async def _handle_prefix_search_and_play(ctx, query: str, *, playnext: bool = False):
            all_files = self.get_all_music_files()
            matches = search_tracks(all_files, query)
            if not matches:
                await ctx.send(self.tr.t("tracks_not_found").format(query))
                return
            if len(matches) == 1:
                await self.enqueue_or_play_user_track(
                    ctx, matches[0]["path"], matches[0]["display_name"], playnext=playnext
                )
                return

            response = self.tr.t("search_results") + "\n"
            for i, match in enumerate(matches[:10], 1):
                response += f"{i}. {match['display_name']}\n"
            if len(matches) > 10:
                response += self.tr.t("and_more").format(len(matches) - 10) + "\n"
            response += "\n" + self.tr.t("enter_number")
            await ctx.send(_truncate_discord_message(response))

            def check(m):
                return m.author == ctx.author and m.channel == ctx.channel

            try:
                msg = await self.bot.wait_for("message", timeout=30.0, check=check)
                txt = msg.content.strip().lower()
                if txt in ("cancel", "отмена"):
                    await ctx.send(self.tr.t("cancelled"))
                    return
                if txt.isdigit():
                    idx = int(txt) - 1
                    if 0 <= idx < len(matches[:10]):
                        chosen = matches[idx]
                        await self.enqueue_or_play_user_track(
                            ctx, chosen["path"], chosen["display_name"], playnext=playnext
                        )
                    else:
                        await ctx.send(self.tr.t("invalid_number"))
            except asyncio.TimeoutError:
                await ctx.send(self.tr.t("timeout"))

        @self.bot.command(name="play", aliases=["p", "pl"])
        @commands.guild_only()
        async def play(ctx, *, query: Optional[str] = None):
            if not await check_user_roles(ctx, self.config.control_role_id, self.config.admin_role_id, check_admin=False):
                await ctx.send(self.tr.t("no_permission"))
                return
            if not self.config.music_folder:
                await ctx.send(self.tr.t("folder_not_specified"))
                return
            if not query or not query.strip():
                self.log(self.tr.t("selecting_random"))
                random_song = (
                    self.get_next_auto_song(ctx.guild.id) if self.config.exclude_repeats else self.get_random_song()
                )
                if not random_song:
                    random_song = self.get_random_song()
                if random_song:
                    await self.enqueue_or_play_user_track(
                        ctx, random_song, get_track_name_from_file(random_song), playnext=False
                    )
                else:
                    await ctx.send(self.tr.t("no_tracks"))
                return
            await _handle_prefix_search_and_play(ctx, query.strip(), playnext=False)

        @self.bot.command(name="playnext", aliases=["pn", "next", "pnx"])
        @commands.guild_only()
        async def play_next_cmd(ctx, *, query: Optional[str] = None):
            if not await check_user_roles(ctx, self.config.control_role_id, self.config.admin_role_id, check_admin=False):
                await ctx.send(self.tr.t("no_permission"))
                return
            if not query or not query.strip():
                await ctx.send(self.tr.t("slash_playnext_need_query"))
                return
            if not self.config.music_folder:
                await ctx.send(self.tr.t("folder_not_specified"))
                return
            await _handle_prefix_search_and_play(ctx, query.strip(), playnext=True)

        @self.bot.command(name="volume", aliases=["vol", "v"])
        @commands.guild_only()
        async def volume(ctx, vol_pct: Optional[int] = None):
            if not await check_user_roles(ctx, self.config.control_role_id, self.config.admin_role_id, check_admin=False):
                await ctx.send(self.tr.t("no_permission"))
                return
            if vol_pct is None:
                await ctx.send(self.tr.t("current_volume").format(int(round(self.config.volume * 100))))
                return
            if 0 <= vol_pct <= 100:
                old_vol = int(round(self.config.volume * 100))
                self.config.volume = vol_pct / 100.0
                self.volume_synced_signal.emit(vol_pct)
                vc = ctx.guild.voice_client
                if vc and vc.source and hasattr(vc.source, "volume"):
                    vc.source.volume = self.config.volume
                    await ctx.send(self.tr.t("volume_changed_discord").format(old_vol, vol_pct))
                    self.log(self.tr.t("volume_changed_track").format(vol_pct))
                    await self.update_volume_all_channels()
                else:
                    await ctx.send(self.tr.t("volume_set").format(vol_pct))
                    self.log(self.tr.t("volume_set_next").format(vol_pct))
            else:
                await ctx.send(self.tr.t("volume_range"))

        @self.bot.command(name="skip", aliases=["s", "n"])
        @commands.guild_only()
        async def skip(ctx):
            if not await check_user_roles(ctx, self.config.control_role_id, self.config.admin_role_id, check_admin=False):
                await ctx.send(self.tr.t("no_permission"))
                return
            await self.skip_track(ctx)

        @self.bot.command(name="prev", aliases=["back", "b", "previous"])
        @commands.guild_only()
        async def prev_cmd(ctx):
            if not await check_user_roles(ctx, self.config.control_role_id, self.config.admin_role_id, check_admin=False):
                await ctx.send(self.tr.t("no_permission"))
                return
            await self.prev_track(ctx)

        @self.bot.command(name="seek", aliases=["sk"])
        @commands.guild_only()
        async def seek_cmd(ctx, *, timestamp: str = ""):
            if not await check_user_roles(ctx, self.config.control_role_id, self.config.admin_role_id, check_admin=False):
                await ctx.send(self.tr.t("no_permission"))
                return
            sec = parse_seek_seconds(timestamp)
            if sec is None:
                await ctx.send(self.tr.t("seek_invalid"))
                return
            await self.seek_track(ctx, sec)

        @self.bot.command(name="loop", aliases=["repeat", "lp"])
        @commands.guild_only()
        async def loop_cmd(ctx, mode: Optional[str] = None):
            if not await check_user_roles(ctx, self.config.control_role_id, self.config.admin_role_id, check_admin=False):
                await ctx.send(self.tr.t("no_permission"))
                return
            arg = (mode or "").strip().lower()
            mapped = {"off": "off", "0": "off", "track": "track", "1": "track", "one": "track", "queue": "queue", "all": "queue"}.get(arg)
            new_mode = self.set_loop_mode(ctx.guild.id, mapped)
            if not self._state(ctx.guild.id).now_playing_message_id:
                await ctx.send(self.tr.t(f"loop_changed_{new_mode}"))

        @self.bot.command(name="stop", aliases=["st", "leave", "dc"])
        @commands.guild_only()
        async def stop(ctx):
            if not await check_user_roles(ctx, None, self.config.admin_role_id, check_admin=True):
                await ctx.send(self.tr.t("no_permission"))
                return
            await self.stop_playback(ctx)

        @self.bot.command(name="pause", aliases=["pa", "pau"])
        @commands.guild_only()
        async def pause(ctx):
            if not await check_user_roles(ctx, self.config.control_role_id, self.config.admin_role_id, check_admin=False):
                await ctx.send(self.tr.t("no_permission"))
                return
            vc = ctx.guild.voice_client
            state = self._state(ctx.guild.id)
            if vc and vc.is_playing():
                vc.pause()
                state.manual_paused = True
                await ctx.send(self.tr.t("paused_discord"))
                self.log(self.tr.t("paused_log"))
                self.pause_state_signal.emit(True)
            else:
                await ctx.send(self.tr.t("nothing_playing"))

        @self.bot.command(name="resume", aliases=["res", "r", "continue"])
        @commands.guild_only()
        async def resume(ctx):
            if not await check_user_roles(ctx, self.config.control_role_id, self.config.admin_role_id, check_admin=False):
                await ctx.send(self.tr.t("no_permission"))
                return
            vc = ctx.guild.voice_client
            state = self._state(ctx.guild.id)
            if vc and vc.is_paused():
                vc.resume()
                state.manual_paused = False
                state.idle_sleeping = False
                state.sleep_mode = ""
                await ctx.send(self.tr.t("resumed_discord"))
                self.log(self.tr.t("resumed_log"))
                self.pause_state_signal.emit(False)
            else:
                await ctx.send(self.tr.t("nothing_playing"))

        @self.bot.command(name="queue", aliases=["q", "list", "ls"])
        @commands.guild_only()
        async def queue_cmd(ctx):
            if not await check_user_roles(ctx, self.config.control_role_id, self.config.admin_role_id, check_admin=False):
                await ctx.send(self.tr.t("no_permission"))
                return
            await self.show_queue(ctx)

        @self.bot.command(name="current", aliases=["now", "c", "np"])
        @commands.guild_only()
        async def current(ctx):
            if not await check_user_roles(ctx, self.config.control_role_id, self.config.admin_role_id, check_admin=False):
                await ctx.send(self.tr.t("no_permission"))
                return
            state = self._state(ctx.guild.id)
            if state.current_song:
                q_info = state.queue.get_queue_info()
                await ctx.send(
                    self.tr.t("current_playing_fmt").format(
                        state.current_song["name"],
                        _format_mmss(state.elapsed_seconds),
                        _format_mmss(state.current_song.get("duration", 0)),
                        q_info["user"],
                        q_info["auto"],
                    )
                )
            else:
                await ctx.send(self.tr.t("nothing_playing"))

        @self.bot.command(name="clear", aliases=["cl", "cq"])
        @commands.guild_only()
        async def clear(ctx):
            if not await check_user_roles(ctx, self.config.control_role_id, self.config.admin_role_id, check_admin=False):
                await ctx.send(self.tr.t("no_permission"))
                return
            await self.clear_queue(ctx)

        @self.bot.command(name="shuffle", aliases=["sh", "rand"])
        @commands.guild_only()
        async def shuffle(ctx):
            if not await check_user_roles(ctx, self.config.control_role_id, self.config.admin_role_id, check_admin=False):
                await ctx.send(self.tr.t("no_permission"))
                return
            self.config.autoplay_mode = "shuffle"
            if self.config.exclude_repeats:
                self.reset_temp_playlist(ctx.guild.id)
            self.playback_settings_synced_signal.emit(self.config.autoplay_enabled, self.config.autoplay_mode)
            self.emit_queue_state(ctx.guild.id)
            await ctx.send(self.tr.t("shuffle_mode"))
            self.log(self.tr.t("shuffle_mode_log"))

        @self.bot.command(name="sequential", aliases=["seq", "order"])
        @commands.guild_only()
        async def sequential(ctx):
            if not await check_user_roles(ctx, self.config.control_role_id, self.config.admin_role_id, check_admin=False):
                await ctx.send(self.tr.t("no_permission"))
                return
            self.config.autoplay_mode = "sequential"
            if self.config.exclude_repeats:
                self.reset_temp_playlist(ctx.guild.id)
            self.playback_settings_synced_signal.emit(self.config.autoplay_enabled, self.config.autoplay_mode)
            self.emit_queue_state(ctx.guild.id)
            await ctx.send(self.tr.t("sequential_mode"))
            self.log(self.tr.t("sequential_mode_log"))

        @self.bot.command(name="autoplay", aliases=["ap", "auto"])
        @commands.guild_only()
        async def autoplay(ctx):
            if not await check_user_roles(ctx, self.config.control_role_id, self.config.admin_role_id, check_admin=False):
                await ctx.send(self.tr.t("no_permission"))
                return
            self.config.autoplay_enabled = not self.config.autoplay_enabled
            if self.config.autoplay_enabled:
                await ctx.send(self.tr.t("autoplay_enabled"))
                self.log(self.tr.t("autoplay_enabled_log"))
            else:
                await ctx.send(self.tr.t("autoplay_disabled"))
                self.log(self.tr.t("autoplay_disabled_log"))
            self.bot_info_signal.emit(self.bot_name, self.config.autoplay_enabled)
            self.playback_settings_synced_signal.emit(self.config.autoplay_enabled, self.config.autoplay_mode)
            self.emit_queue_state(ctx.guild.id)

        @self.bot.command(name="delete", aliases=["del", "remove", "rm"])
        @commands.guild_only()
        async def delete_cmd(ctx):
            if not await check_user_roles(ctx, None, self.config.admin_role_id, check_admin=True):
                await ctx.send(self.tr.t("no_permission"))
                return
            state = self._state(ctx.guild.id)
            if not state.current_song:
                await ctx.send(self.tr.t("nothing_playing"))
                return
            file_path = state.current_song["path"]
            display_name = state.current_song["name"]
            if not os.path.exists(file_path):
                await ctx.send(self.tr.t("delete_file_not_found"))
                return
            await ctx.send(
                f"**{self.tr.t('delete_confirm').format(display_name)}**\n{self.tr.t('delete_type_atomic')}"
            )

            def check(m):
                return m.author == ctx.author and m.channel == ctx.channel and m.content.strip().lower() == "atomic"

            try:
                await self.bot.wait_for("message", timeout=30.0, check=check)
                await self.delete_current_track_confirmed(ctx, file_path, display_name, ctx.guild.id)
            except asyncio.TimeoutError:
                await ctx.send(self.tr.t("delete_timeout"))
            except Exception as err:
                await ctx.send(self.tr.t("delete_error").format(str(err)))
                self.log(self.tr.t("delete_error").format(str(err)), is_error=True)

        @self.bot.command(name="help", aliases=["h", "commands", "?"])
        async def help_command(ctx):
            await ctx.send(_truncate_discord_message(self._build_help_text()))

        # ── Slash-команды (/) ────────────────────────────────────────────
        @self.bot.tree.error
        async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
            if isinstance(error, app_commands.CommandInvokeError) and error.original:
                err = error.original
                self.log(self.tr.t("log_discord_error").format("slash", f"{type(err).__name__}: {err}"), is_error=True)
            try:
                msg = self.tr.t("slash_user_error")
                if interaction.response.is_done():
                    await interaction.followup.send(msg, ephemeral=True)
                else:
                    await interaction.response.send_message(msg, ephemeral=True)
            except Exception:
                pass

        tr = self.tr
        cfg = self.config

        @self.bot.tree.command(name="play", description="Play a track or random song / Воспроизвести трек")
        @app_commands.describe(query="Track search query (leave empty for random)")
        @app_commands.guild_only()
        async def slash_play(interaction: discord.Interaction, query: Optional[str] = None):
            if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
                await interaction.response.send_message(tr.t("no_permission"), ephemeral=True)
                return
            if not cfg.music_folder:
                await interaction.response.send_message(tr.t("folder_not_specified"), ephemeral=True)
                return
            q = (query or "").strip()
            if not q:
                await interaction.response.defer()
                ctx = InteractionReplyContext(interaction)
                self.log(tr.t("selecting_random"))
                random_song = (
                    self.get_next_auto_song(interaction.guild.id) if cfg.exclude_repeats else self.get_random_song()
                )
                if not random_song:
                    random_song = self.get_random_song()
                if random_song:
                    await self.enqueue_or_play_user_track(
                        ctx, random_song, get_track_name_from_file(random_song), playnext=False
                    )
                else:
                    await ctx.send(tr.t("no_tracks"))
                return
            matches = search_tracks(self.get_all_music_files(), q)
            if not matches:
                await interaction.response.send_message(tr.t("tracks_not_found").format(q), ephemeral=True)
                return
            if len(matches) == 1:
                await interaction.response.defer()
                ctx = InteractionReplyContext(interaction)
                await self.enqueue_or_play_user_track(
                    ctx, matches[0]["path"], matches[0]["display_name"], playnext=False
                )
                return
            view = TrackPickView(self, matches, playnext=False)
            await interaction.response.send_message(tr.t("slash_pick_track_prompt"), view=view)

        @self.bot.tree.command(name="playnext", description="Play track next in queue / Добавить следующим")
        @app_commands.describe(query="Track search query")
        @app_commands.guild_only()
        async def slash_playnext(interaction: discord.Interaction, query: Optional[str] = None):
            if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
                await interaction.response.send_message(tr.t("no_permission"), ephemeral=True)
                return
            q = (query or "").strip()
            if not q:
                await interaction.response.send_message(tr.t("slash_playnext_need_query"), ephemeral=True)
                return
            if not cfg.music_folder:
                await interaction.response.send_message(tr.t("folder_not_specified"), ephemeral=True)
                return
            matches = search_tracks(self.get_all_music_files(), q)
            if not matches:
                await interaction.response.send_message(tr.t("tracks_not_found").format(q), ephemeral=True)
                return
            if len(matches) == 1:
                await interaction.response.defer()
                ctx = InteractionReplyContext(interaction)
                await self.enqueue_or_play_user_track(
                    ctx, matches[0]["path"], matches[0]["display_name"], playnext=True
                )
                return
            view = TrackPickView(self, matches, playnext=True)
            await interaction.response.send_message(tr.t("slash_pick_track_prompt"), view=view)

        @self.bot.tree.command(name="skip", description="Skip current track / Пропустить трек")
        @app_commands.guild_only()
        async def slash_skip(interaction: discord.Interaction):
            if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
                await interaction.response.send_message(tr.t("no_permission"), ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True)
            await self.skip_track(InteractionReplyContext(interaction))

        @self.bot.tree.command(name="stop", description="Stop playback and leave voice / Остановить и выйти")
        @app_commands.guild_only()
        async def slash_stop(interaction: discord.Interaction):
            if not check_interaction_roles(interaction, None, cfg.admin_role_id, check_admin=True):
                await interaction.response.send_message(tr.t("no_permission"), ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True)
            await self.stop_playback(InteractionReplyContext(interaction))

        @self.bot.tree.command(name="pause", description="Pause playback / Пауза")
        @app_commands.guild_only()
        async def slash_pause(interaction: discord.Interaction):
            if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
                await interaction.response.send_message(tr.t("no_permission"), ephemeral=True)
                return
            vc = interaction.guild.voice_client
            state = self._state(interaction.guild.id)
            if vc and vc.is_playing():
                vc.pause()
                state.manual_paused = True
                await interaction.response.send_message(tr.t("paused_discord"), ephemeral=True)
                self.log(tr.t("paused_log"))
                self.pause_state_signal.emit(True)
                asyncio.create_task(self._update_existing_np_message(interaction.guild))
            else:
                await interaction.response.send_message(tr.t("nothing_playing"), ephemeral=True)

        @self.bot.tree.command(name="resume", description="Resume playback / Продолжить")
        @app_commands.guild_only()
        async def slash_resume(interaction: discord.Interaction):
            if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
                await interaction.response.send_message(tr.t("no_permission"), ephemeral=True)
                return
            vc = interaction.guild.voice_client
            state = self._state(interaction.guild.id)
            if vc and vc.is_paused():
                vc.resume()
                state.manual_paused = False
                state.idle_sleeping = False
                state.sleep_mode = ""
                await interaction.response.send_message(tr.t("resumed_discord"), ephemeral=True)
                self.log(tr.t("resumed_log"))
                self.pause_state_signal.emit(False)
                asyncio.create_task(self._update_existing_np_message(interaction.guild))
            else:
                await interaction.response.send_message(tr.t("nothing_playing"), ephemeral=True)

        @self.bot.tree.command(name="queue", description="Show playback queue / Показать очередь")
        @app_commands.guild_only()
        async def slash_queue(interaction: discord.Interaction):
            if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
                await interaction.response.send_message(tr.t("no_permission"), ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True)
            await self.show_queue(InteractionReplyContext(interaction))

        @self.bot.tree.command(name="current", description="Show current track / Сейчас играет")
        @app_commands.guild_only()
        async def slash_current(interaction: discord.Interaction):
            if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
                await interaction.response.send_message(tr.t("no_permission"), ephemeral=True)
                return
            state = self._state(interaction.guild.id)
            if state.current_song:
                q_info = state.queue.get_queue_info()
                await interaction.response.send_message(
                    tr.t("current_playing_fmt").format(
                        state.current_song["name"],
                        _format_mmss(state.elapsed_seconds),
                        _format_mmss(state.current_song.get("duration", 0)),
                        q_info["user"],
                        q_info["auto"],
                    )
                )
            else:
                await interaction.response.send_message(tr.t("nothing_playing"), ephemeral=True)

        @self.bot.tree.command(name="clear", description="Clear playback queue / Очистить очередь")
        @app_commands.guild_only()
        async def slash_clear(interaction: discord.Interaction):
            if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
                await interaction.response.send_message(tr.t("no_permission"), ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True)
            await self.clear_queue(InteractionReplyContext(interaction))

        @self.bot.tree.command(name="volume", description="Show or set volume / Громкость (0-100)")
        @app_commands.describe(percent="0–100 (omit to check current volume)")
        @app_commands.guild_only()
        async def slash_volume(interaction: discord.Interaction, percent: Optional[int] = None):
            if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
                await interaction.response.send_message(tr.t("no_permission"), ephemeral=True)
                return
            if percent is None:
                await interaction.response.send_message(tr.t("current_volume").format(int(round(cfg.volume * 100))))
                return
            if 0 <= percent <= 100:
                old_vol = int(round(cfg.volume * 100))
                cfg.volume = percent / 100.0
                self.volume_synced_signal.emit(percent)
                vc = interaction.guild.voice_client
                if vc and vc.source and hasattr(vc.source, "volume"):
                    vc.source.volume = cfg.volume
                    await interaction.response.send_message(tr.t("volume_changed_discord").format(old_vol, percent))
                    self.log(tr.t("volume_changed_track").format(percent))
                    await self.update_volume_all_channels()
                else:
                    await interaction.response.send_message(tr.t("volume_set").format(percent))
                    self.log(tr.t("volume_set_next").format(percent))
            else:
                await interaction.response.send_message(tr.t("volume_range"), ephemeral=True)

        @self.bot.tree.command(name="shuffle", description="Shuffle autoplay mode / Перемешивание")
        @app_commands.guild_only()
        async def slash_shuffle(interaction: discord.Interaction):
            if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
                await interaction.response.send_message(tr.t("no_permission"), ephemeral=True)
                return
            cfg.autoplay_mode = "shuffle"
            if cfg.exclude_repeats:
                self.reset_temp_playlist(interaction.guild.id)
            self.playback_settings_synced_signal.emit(cfg.autoplay_enabled, cfg.autoplay_mode)
            self.emit_queue_state(interaction.guild.id)
            await interaction.response.send_message(tr.t("shuffle_mode"))
            self.log(tr.t("shuffle_mode_log"))

        @self.bot.tree.command(name="sequential", description="Sequential autoplay mode / По порядку")
        @app_commands.guild_only()
        async def slash_sequential(interaction: discord.Interaction):
            if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
                await interaction.response.send_message(tr.t("no_permission"), ephemeral=True)
                return
            cfg.autoplay_mode = "sequential"
            if cfg.exclude_repeats:
                self.reset_temp_playlist(interaction.guild.id)
            self.playback_settings_synced_signal.emit(cfg.autoplay_enabled, cfg.autoplay_mode)
            self.emit_queue_state(interaction.guild.id)
            await interaction.response.send_message(tr.t("sequential_mode"))
            self.log(tr.t("sequential_mode_log"))

        @self.bot.tree.command(name="autoplay", description="Toggle autoplay / Вкл/Выкл автоплейлист")
        @app_commands.guild_only()
        async def slash_autoplay(interaction: discord.Interaction):
            if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
                await interaction.response.send_message(tr.t("no_permission"), ephemeral=True)
                return
            cfg.autoplay_enabled = not cfg.autoplay_enabled
            if cfg.autoplay_enabled:
                await interaction.response.send_message(tr.t("autoplay_enabled"))
                self.log(tr.t("autoplay_enabled_log"))
            else:
                await interaction.response.send_message(tr.t("autoplay_disabled"))
                self.log(tr.t("autoplay_disabled_log"))
            self.bot_info_signal.emit(self.bot_name, cfg.autoplay_enabled)
            self.playback_settings_synced_signal.emit(cfg.autoplay_enabled, cfg.autoplay_mode)
            self.emit_queue_state(interaction.guild.id)

        @self.bot.tree.command(name="delete", description="Delete current track from disk (admin) / Удалить с диска")
        @app_commands.guild_only()
        async def slash_delete(interaction: discord.Interaction):
            if not check_interaction_roles(interaction, None, cfg.admin_role_id, check_admin=True):
                await interaction.response.send_message(tr.t("no_permission"), ephemeral=True)
                return
            state = self._state(interaction.guild.id)
            if not state.current_song:
                await interaction.response.send_message(tr.t("nothing_playing"), ephemeral=True)
                return
            file_path = state.current_song["path"]
            display_name = state.current_song["name"]
            if not os.path.exists(file_path):
                await interaction.response.send_message(tr.t("delete_file_not_found"), ephemeral=True)
                return
            warn = tr.t("delete_confirm").format(display_name)
            view = DeleteConfirmView(self, display_name, file_path, interaction.guild.id)
            await interaction.response.send_message(f"**{warn}**", view=view, ephemeral=True)

        @self.bot.tree.command(name="help", description="Show command list / Список команд")
        @app_commands.guild_only()
        async def slash_help(interaction: discord.Interaction):
            await interaction.response.send_message(
                _truncate_discord_message(self._build_help_text()), ephemeral=True
            )

        @self.bot.tree.command(name="prev", description="Previous track / Предыдущий трек")
        @app_commands.guild_only()
        async def slash_prev(interaction: discord.Interaction):
            if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
                await interaction.response.send_message(tr.t("no_permission"), ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True)
            await self.prev_track(InteractionReplyContext(interaction))

        @self.bot.tree.command(name="seek", description="Seek position (e.g. 1:30 or 90) / Перемотка по времени")
        @app_commands.describe(time="Timestamp like 1:30 or seconds like 90")
        @app_commands.guild_only()
        async def slash_seek(interaction: discord.Interaction, time: str):
            if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
                await interaction.response.send_message(tr.t("no_permission"), ephemeral=True)
                return
            sec = parse_seek_seconds(time)
            if sec is None:
                await interaction.response.send_message(tr.t("seek_invalid"), ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True)
            await self.seek_track(InteractionReplyContext(interaction), sec)

        @self.bot.tree.command(name="loop", description="Cycle or set loop mode / Режим повтора (off, track, queue)")
        @app_commands.describe(mode="off / track / queue (omit to cycle)")
        @app_commands.choices(
            mode=[
                app_commands.Choice(name="Off / Выкл", value="off"),
                app_commands.Choice(name="Single Track / Один трек", value="track"),
                app_commands.Choice(name="Queue / Очередь", value="queue"),
            ]
        )
        @app_commands.guild_only()
        async def slash_loop(interaction: discord.Interaction, mode: Optional[app_commands.Choice[str]] = None):
            if not check_interaction_roles(interaction, cfg.control_role_id, cfg.admin_role_id, check_admin=False):
                await interaction.response.send_message(tr.t("no_permission"), ephemeral=True)
                return
            chosen = mode.value if mode is not None else None
            new_mode = self.set_loop_mode(interaction.guild.id, chosen)
            await interaction.response.send_message(tr.t(f"loop_changed_{new_mode}"), ephemeral=True)

    # ─────────────────────────────────────────────────────────────
    #  Слоты управления из GUI и Web UI
    # ─────────────────────────────────────────────────────────────
    def _resolve_guild_and_voice_for_remote(self) -> tuple[Optional[discord.Guild], Optional[discord.VoiceChannel]]:
        if not self.bot:
            return (None, None)

        # 1. Уже подключённый голосовой клиент
        for guild in self.bot.guilds:
            vc = guild.voice_client
            if vc and vc.is_connected() and vc.channel:
                return (guild, vc.channel)

        # 2. Канал отслеживаемого пользователя (Follow Mode 2)
        if self.config.follow_mode == 2 and self.config.follow_user_id:
            for guild in self.bot.guilds:
                fvc = self._find_followed_user_channel(guild)
                if fvc:
                    return (guild, fvc)

        # 3. Канал, где бот спал или играл в последний раз
        for gid, st in self.guild_states.items():
            ch_id = st.sleeping_channel_id or st.last_active_voice_channel_id
            if ch_id:
                guild = self.bot.get_guild(gid)
                if guild:
                    ch = guild.get_channel(ch_id)
                    if isinstance(ch, discord.VoiceChannel):
                        return (guild, ch)

        # 4. Сохранённый канал по умолчанию из Настроек
        if self.config.default_guild_id and self.config.default_voice_channel_id:
            guild = self.bot.get_guild(int(self.config.default_guild_id))
            if guild:
                ch = guild.get_channel(int(self.config.default_voice_channel_id))
                if isinstance(ch, discord.VoiceChannel):
                    return (guild, ch)

        # 5. Любой голосовой канал сервера, где сейчас сидят живые люди
        for guild in self.bot.guilds:
            for ch in guild.voice_channels:
                if any(not m.bot for m in ch.members):
                    return (guild, ch)

        return (None, None)

    def on_pause(self) -> None:
        if not self.bot or not self.loop or not self.loop.is_running() or not self.current_guild_id:
            self.log(self.tr.t("bot_not_active"))
            return

        async def _pause():
            try:
                guild = self.bot.get_guild(self.current_guild_id)
                if not guild:
                    self.log(self.tr.t("guild_not_found"))
                    return
                vc = guild.voice_client
                state = self._state(guild.id)
                if vc and vc.is_playing():
                    vc.pause()
                    state.manual_paused = True
                    self.pause_state_signal.emit(True)
                    self.log(self.tr.t("pause_from_gui"))
                    asyncio.create_task(self._update_existing_np_message(guild))
                else:
                    self.log(self.tr.t("nothing_playing_log"))
            except Exception as err:
                self.log(self.tr.t("error_pausing").format(str(err)), is_error=True)

        asyncio.run_coroutine_threadsafe(_pause(), self.loop)

    def on_resume(self) -> None:
        if not self.bot or not self.loop or not self.loop.is_running() or not self.current_guild_id:
            self.log(self.tr.t("bot_not_active"))
            return

        async def _resume():
            try:
                guild = self.bot.get_guild(self.current_guild_id)
                if not guild:
                    self.log(self.tr.t("guild_not_found"))
                    return
                vc = guild.voice_client
                state = self._state(guild.id)
                if vc and vc.is_paused():
                    vc.resume()
                    state.manual_paused = False
                    state.idle_sleeping = False
                    state.sleep_mode = ""
                    self.pause_state_signal.emit(False)
                    self.log(self.tr.t("resumed_from_gui"))
                    asyncio.create_task(self._update_existing_np_message(guild))
                else:
                    self.log(self.tr.t("not_paused"))
            except Exception as err:
                self.log(self.tr.t("error_resuming").format(str(err)), is_error=True)

        asyncio.run_coroutine_threadsafe(_resume(), self.loop)

    def on_skip(self) -> None:
        if not self.bot or not self.loop or not self.loop.is_running() or not self.current_guild_id:
            self.log(self.tr.t("bot_not_active"))
            return

        async def _skip():
            try:
                guild = self.bot.get_guild(self.current_guild_id)
                if not guild:
                    self.log(self.tr.t("guild_not_found"))
                    return
                vc = guild.voice_client
                ctx = self._make_headless_ctx(guild, vc.channel if vc else None)
                await self.skip_track(ctx)
            except Exception as err:
                self.log(self.tr.t("error_skipping").format(str(err)), is_error=True)

        asyncio.run_coroutine_threadsafe(_skip(), self.loop)

    def on_prev(self) -> None:
        if not self.bot or not self.loop or not self.loop.is_running():
            self.log(self.tr.t("bot_not_active"))
            return

        async def _prev():
            try:
                guild, vc_ch = self._resolve_guild_and_voice_for_remote()
                if not guild:
                    self.log(self.tr.t("guild_not_found"))
                    return
                ctx = self._make_headless_ctx(guild, vc_ch)
                await self.prev_track(ctx, silent=True)
            except Exception as err:
                self.log(self.tr.t("playback_error_log").format(str(err)), is_error=True)

        asyncio.run_coroutine_threadsafe(_prev(), self.loop)

    def on_seek(self, seconds: int) -> None:
        gid = self._resolve_active_guild_id()
        if not self.bot or not self.loop or not self.loop.is_running() or not gid:
            return

        async def _seek():
            try:
                guild = self.bot.get_guild(gid)
                if not guild:
                    return
                vc = guild.voice_client
                ctx = self._make_headless_ctx(guild, vc.channel if vc else None)
                await self.seek_track(ctx, seconds, silent=True)
            except Exception as err:
                self.log(self.tr.t("playback_error_log").format(str(err)), is_error=True)

        asyncio.run_coroutine_threadsafe(_seek(), self.loop)

    def on_cycle_loop(self) -> None:
        gid = self._resolve_active_guild_id()
        if not gid:
            return
        self.set_loop_mode(gid)

    def on_clear_queue(self) -> None:
        if not self.bot or not self.loop or not self.loop.is_running() or not self.current_guild_id:
            self.log(self.tr.t("bot_not_active"))
            return

        async def _clear():
            try:
                guild = self.bot.get_guild(self.current_guild_id)
                if not guild:
                    self.log(self.tr.t("guild_not_found"))
                    return
                vc = guild.voice_client
                ctx = self._make_headless_ctx(guild, vc.channel if vc else None)
                await self.clear_queue(ctx)
            except Exception as err:
                self.log(self.tr.t("error_clearing").format(str(err)), is_error=True)

        asyncio.run_coroutine_threadsafe(_clear(), self.loop)

    def on_stop_voice(self) -> None:
        """Мягкий выход из голосового канала (из Web UI), не останавливающий сам поток бота."""
        if not self.bot or not self.loop or not self.loop.is_running():
            return

        async def _leave():
            guild = self.bot.get_guild(self.current_guild_id) if self.current_guild_id else None
            if not guild:
                for g in self.bot.guilds:
                    if g.voice_client:
                        guild = g
                        break
            if not guild:
                return
            vc = guild.voice_client
            ctx = self._make_headless_ctx(guild, vc.channel if vc else None)
            await self.stop_playback(ctx)

        asyncio.run_coroutine_threadsafe(_leave(), self.loop)

    def on_volume_update(self, new_volume: float) -> None:
        if not self.bot or not self.loop or not self.loop.is_running():
            return

        async def _update():
            try:
                for guild in self.bot.guilds:
                    vc = guild.voice_client
                    if vc and vc.source and hasattr(vc.source, "volume"):
                        vc.source.volume = new_volume
            except Exception as err:
                self.log(self.tr.t("error_updating_volume").format(str(err)), is_error=True)

        asyncio.run_coroutine_threadsafe(_update(), self.loop)

    def _dispatch_gui_track(self, file_path: str, display_name: str, *, mode: str) -> None:
        if not self.bot or not self.loop or not self.loop.is_running():
            self.log(self.tr.t("bot_not_active_track"))
            return

        async def _run():
            try:
                guild, target_vc = self._resolve_guild_and_voice_for_remote()
                if not guild or not target_vc:
                    self.log(self.tr.t("no_voice_connections"))
                    return

                self.current_guild_id = guild.id
                state = self._state(guild.id)
                vc = guild.voice_client
                ctx = self._make_headless_ctx(guild, target_vc)

                if mode == "now":
                    self.log(self.tr.t("track_playing_gui").format(display_name, guild.name))
                    await self.play_audio(ctx, file_path, is_user=True, force_play=True)
                    return

                if _is_voice_active(vc):
                    if mode == "next":
                        state.queue.add_user_track_next(file_path)
                        self.log(self.tr.t("track_added_next").format(display_name))
                    else:
                        state.queue.add_user_track(file_path)
                        q_info = state.queue.get_queue_info()
                        self.log(self.tr.t("track_added_queue").format(q_info["user"], display_name))
                    self.emit_queue_state(guild.id)
                else:
                    self.log(self.tr.t("track_playing_gui").format(display_name, guild.name))
                    await self.play_audio(ctx, file_path, is_user=True)
            except Exception as err:
                self.log(self.tr.t("error_adding_track").format(str(err)), is_error=True)

        asyncio.run_coroutine_threadsafe(_run(), self.loop)

    def on_add_track_from_gui(self, file_path: str, display_name: str) -> None:
        self._dispatch_gui_track(file_path, display_name, mode="queue")

    def on_add_track_next_from_gui(self, file_path: str, display_name: str) -> None:
        self._dispatch_gui_track(file_path, display_name, mode="next")

    def on_play_track_now_from_gui(self, file_path: str, display_name: str) -> None:
        self._dispatch_gui_track(file_path, display_name, mode="now")

    def on_bulk_tracks_from_gui(self, mode: str, tracks: list) -> None:
        if not tracks:
            return
        if not self.bot or not self.loop or not self.loop.is_running():
            self.log(self.tr.t("bot_not_active_track"))
            return

        valid_tracks = [(p, name) for p, name in tracks if p and os.path.isfile(p)]
        if not valid_tracks:
            return

        async def _run():
            try:
                guild, target_vc = self._resolve_guild_and_voice_for_remote()
                if not guild or not target_vc:
                    self.log(self.tr.t("no_voice_connections"))
                    return

                self.current_guild_id = guild.id
                state = self._state(guild.id)
                vc = guild.voice_client
                ctx = self._make_headless_ctx(guild, target_vc)

                if _is_voice_active(vc):
                    if mode == "next":
                        for p, _name in reversed(valid_tracks):
                            state.queue.add_user_track_next(p)
                        self.log(self.tr.t("tracks_added_next_bulk").format(len(valid_tracks)))
                    else:
                        for p, _name in valid_tracks:
                            state.queue.add_user_track(p)
                        self.log(self.tr.t("tracks_added_queue_bulk").format(len(valid_tracks)))
                    self.emit_queue_state(guild.id)
                else:
                    first_path, first_name = valid_tracks[0]
                    rest = valid_tracks[1:]
                    if mode == "next":
                        for p, _name in reversed(rest):
                            state.queue.add_user_track_next(p)
                    else:
                        for p, _name in rest:
                            state.queue.add_user_track(p)
                    self.log(self.tr.t("track_playing_gui").format(first_name, guild.name))
                    if rest:
                        key = "tracks_added_next_bulk" if mode == "next" else "tracks_added_queue_bulk"
                        self.log(self.tr.t(key).format(len(rest)))
                    await self.play_audio(ctx, first_path, is_user=True)
            except Exception as err:
                self.log(self.tr.t("error_adding_track").format(str(err)), is_error=True)

        asyncio.run_coroutine_threadsafe(_run(), self.loop)

    def _pop_queue_occurrence(self, guild_id: int, source: str, index: int, file_path: str) -> None:
        state = self._state(guild_id)
        if source == "user":
            uq = state.queue.user_queue
            if 0 <= index < len(uq) and uq[index] == file_path:
                uq.pop(index)
            elif file_path in uq:
                uq.remove(file_path)
        elif source == "auto":
            aq = state.queue.auto_queue
            if 0 <= index < len(aq) and aq[index] == file_path:
                aq.pop(index)
            elif file_path in aq:
                aq.remove(file_path)
        elif source == "temp_playlist":
            plist = self.temp_playlist.get(guild_id)
            if plist:
                if 0 <= index < len(plist) and plist[index] == file_path:
                    plist.pop(index)
                    cur_i = self.temp_playlist_index.get(guild_id, 0)
                    if index < cur_i:
                        self.temp_playlist_index[guild_id] = max(0, cur_i - 1)
                elif file_path in plist:
                    rm_i = plist.index(file_path)
                    plist.pop(rm_i)
                    cur_i = self.temp_playlist_index.get(guild_id, 0)
                    if rm_i < cur_i:
                        self.temp_playlist_index[guild_id] = max(0, cur_i - 1)

    def on_queue_item_action(self, action: str, source: str, index: int, file_path: str) -> None:
        if not self.bot or not self.loop or not self.loop.is_running():
            return

        async def _act():
            try:
                gid = self._resolve_active_guild_id()
                if not gid:
                    return
                if action == "remove":
                    self._pop_queue_occurrence(gid, source, index, file_path)
                    self.emit_queue_state(gid)
                    return

                display_name, _ = self._track_meta_fast(file_path)
                self._pop_queue_occurrence(gid, source, index, file_path)

                guild, target_vc = self._resolve_guild_and_voice_for_remote()
                if not guild or not target_vc:
                    state = self._state(gid)
                    if action == "move_next":
                        state.queue.add_user_track_next(file_path)
                    else:
                        state.queue.add_user_track(file_path)
                    self.emit_queue_state(gid)
                    return

                self.current_guild_id = guild.id
                state = self._state(guild.id)
                vc = guild.voice_client
                ctx = self._make_headless_ctx(guild, target_vc)

                if action == "play_now":
                    self.log(self.tr.t("track_playing_gui").format(display_name, guild.name))
                    await self.play_audio(ctx, file_path, is_user=True, force_play=True)
                elif action == "move_next":
                    if _is_voice_active(vc):
                        state.queue.add_user_track_next(file_path)
                        self.log(self.tr.t("track_added_next").format(display_name))
                        self.emit_queue_state(guild.id)
                    else:
                        await self.play_audio(ctx, file_path, is_user=True)
            except Exception as err:
                self.log(self.tr.t("error_adding_track").format(str(err)), is_error=True)

        asyncio.run_coroutine_threadsafe(_act(), self.loop)

    def on_bulk_queue_action(self, action: str, items: list) -> None:
        if not items or action not in ("remove", "move_next"):
            return
        if not self.bot or not self.loop or not self.loop.is_running():
            return

        normalized = []
        for entry in items:
            if not isinstance(entry, dict):
                continue
            path = str(entry.get("path") or "")
            if not path:
                continue
            src = str(entry.get("source") or "user")
            try:
                idx = int(entry.get("index") or 0)
            except (TypeError, ValueError):
                idx = 0
            normalized.append((src, idx, path))
        if not normalized:
            return

        async def _act():
            try:
                gid = self._resolve_active_guild_id()
                if not gid:
                    return

                # Pop from highest index downward within each source so earlier indices stay valid.
                by_pop_order = sorted(normalized, key=lambda x: (x[0], -x[1]))
                for src, idx, path in by_pop_order:
                    self._pop_queue_occurrence(gid, src, idx, path)

                if action == "remove":
                    self.emit_queue_state(gid)
                    return

                ordered_paths = [p for _s, _i, p in normalized]
                guild, target_vc = self._resolve_guild_and_voice_for_remote()
                if not guild or not target_vc:
                    state = self._state(gid)
                    for p in reversed(ordered_paths):
                        state.queue.add_user_track_next(p)
                    self.emit_queue_state(gid)
                    return

                self.current_guild_id = guild.id
                state = self._state(guild.id)
                vc = guild.voice_client
                ctx = self._make_headless_ctx(guild, target_vc)
                if _is_voice_active(vc):
                    for p in reversed(ordered_paths):
                        state.queue.add_user_track_next(p)
                    self.log(self.tr.t("tracks_added_next_bulk").format(len(ordered_paths)))
                    self.emit_queue_state(guild.id)
                else:
                    first_path = ordered_paths[0]
                    for p in reversed(ordered_paths[1:]):
                        state.queue.add_user_track_next(p)
                    await self.play_audio(ctx, first_path, is_user=True)
            except Exception as err:
                self.log(self.tr.t("error_adding_track").format(str(err)), is_error=True)

        asyncio.run_coroutine_threadsafe(_act(), self.loop)

    def on_autoplay_settings_changed_from_gui(self, reset_temp: bool = False) -> None:
        if not self.loop or not self.loop.is_running():
            return

        async def _sync():
            if reset_temp:
                self.reset_temp_playlist()
            self.bot_info_signal.emit(self.bot_name, self.config.autoplay_enabled)
            self.emit_queue_state()

        asyncio.run_coroutine_threadsafe(_sync(), self.loop)

    def on_empty_channel_settings_changed(self) -> None:
        """Перевзводит или отменяет таймер пустого канала при смене настройки на лету."""
        if not self.bot or not self.loop or not self.loop.is_running():
            return

        async def _recheck():
            for guild in self.bot.guilds:
                st = self._state(guild.id)
                if self.config.empty_channel_action == "none":
                    st.cancel_empty_timer()
                else:
                    self._arm_empty_channel_timer_if_needed(guild)

        asyncio.run_coroutine_threadsafe(_recheck(), self.loop)

    # ─────────────────────────────────────────────────────────────
    #  Жизненный цикл потока и бесконечный реконнект
    # ─────────────────────────────────────────────────────────────
    def _compute_backoff(self, attempt: int) -> int:
        base = max(1, int(self.config.reconnect_delay))
        factor = min(2 ** max(0, attempt - 1), 12)
        return min(60, base * factor)

    def _exceeded_reconnect_limit(self) -> bool:
        if not self.config.reconnect_enabled:
            return True
        max_att = int(self.config.reconnect_max)
        return max_att > 0 and self._reconnect_attempt > max_att

    def run_bot(self) -> None:
        discord_on = bool(self.config.discord_enabled)
        if discord_on and not self.config.token:
            self.log(self.tr.t("token_not_specified"), is_error=True)
            return

        async def start_bot():
            self._reconnect_attempt = 0
            self._stop_event = asyncio.Event()

            if not discord_on:
                await self._web_server.start()
                self._library_watch_task = asyncio.create_task(self._library_watch_loop())
                if not self.sorted_music_files:
                    try:
                        files = await asyncio.to_thread(scan_music_folder_files, self.config)
                    except Exception as err:
                        self.log(self.tr.t("error_scanning_folder").format(str(err)), is_error=True)
                        files = []
                    self.apply_scanned_files(files)
                    self.music_list_updated.emit(files)
                    self.log(self.tr.t("found_files_log").format(len(files)))
                else:
                    self.log(self.tr.t("found_files_log").format(len(self.sorted_music_files)))

                self.bot_name = self.tr.t("web_only_badge")
                self.status_changed.emit(True)
                self.bot_info_signal.emit(self.bot_name, self.config.autoplay_enabled)
                self.log(self.tr.t("log_web_only_started"))
                while self.is_running and not self._stop_event.is_set():
                    await self._stop_event.wait()
                await shutdown_bot()
                self.status_changed.emit(False)
                return

            if self.config.web_enabled:
                await self._web_server.start()

            self._watchdog_task = asyncio.create_task(self._voice_watchdog_loop())
            self._library_watch_task = asyncio.create_task(self._library_watch_loop())
            self._progress_task = asyncio.create_task(self._progress_broadcast_loop())

            try_members_intent = True
            while self.is_running:
                try:
                    intents = discord.Intents.default()
                    intents.message_content = True
                    intents.voice_states = True
                    intents.members = try_members_intent
                    self.bot = commands.Bot(command_prefix="!", intents=intents)
                    self.setup_commands()

                    if self._reconnect_attempt > 0:
                        max_att = int(self.config.reconnect_max)
                        if max_att > 0:
                            self.log(self.tr.t("log_reconnect_attempt").format(self._reconnect_attempt, max_att))
                        else:
                            self.log(self.tr.t("log_reconnect_attempt_inf").format(self._reconnect_attempt))
                        self.reconnect_signal.emit(self._reconnect_attempt, max_att)
                    else:
                        self.log(self.tr.t("starting_bot"))

                    await self.bot.start(self.config.token, reconnect=True)

                except discord.errors.LoginFailure as err:
                    self.log(self.tr.t("log_invalid_token").format(err), is_error=True)
                    break

                except discord.errors.PrivilegedIntentsRequired as err:
                    if try_members_intent:
                        try_members_intent = False
                        try:
                            if self.bot and not self.bot.is_closed():
                                await self.bot.close()
                        except Exception:
                            pass
                        continue
                    self.log(self.tr.t("log_critical_bot").format(err), is_error=True)
                    self.log(self.tr.t("log_privileged_intents_hint"), is_error=True)
                    break

                except Exception as err:
                    if not self.is_running:
                        break
                    if "privileged intent" in str(err).lower():
                        self.log(self.tr.t("log_critical_bot").format(err), is_error=True)
                        self.log(self.tr.t("log_privileged_intents_hint"), is_error=True)
                        break

                    self._reconnect_attempt += 1
                    self.log(self.tr.t("log_connection_lost").format(err), is_error=True)
                    try:
                        if self.bot and not self.bot.is_closed():
                            await self.bot.close()
                    except Exception:
                        pass

                    if self._exceeded_reconnect_limit():
                        self.log(self.tr.t("log_reconnect_exceeded"), is_error=True)
                        break

                    delay = self._compute_backoff(self._reconnect_attempt)
                    max_att = int(self.config.reconnect_max)
                    if max_att > 0:
                        self.log(self.tr.t("log_retry").format(delay, self._reconnect_attempt, max_att), is_error=True)
                    else:
                        self.log(self.tr.t("log_retry_inf").format(delay, self._reconnect_attempt), is_error=True)
                    self.reconnect_signal.emit(self._reconnect_attempt, max_att)
                    await asyncio.sleep(delay)
                else:
                    break

            await shutdown_bot()
            self.status_changed.emit(False)

        async def shutdown_bot():
            self.save_session_state()
            for t in (self._watchdog_task, self._library_watch_task, self._progress_task):
                if t is not None:
                    t.cancel()
            for st in self.guild_states.values():
                st.cancel_empty_timer()
                st.intentional_disconnect = True
                st.play_generation += 1
            await self._web_server.stop()
            if self.bot and not self.bot.is_closed():
                try:
                    for g in self.bot.guilds:
                        vc = g.voice_client
                        if vc:
                            if vc.is_playing() or vc.is_paused():
                                vc.stop()
                            await vc.disconnect(force=True)
                except Exception:
                    pass
                try:
                    await self.bot.close()
                except Exception:
                    pass

        try:
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)
            self.loop.run_until_complete(start_bot())
        except Exception as err:
            self.log(self.tr.t("critical_error").format(str(err)), is_error=True)
        finally:
            try:
                if self.loop and not self.loop.is_closed():
                    self.loop.run_until_complete(shutdown_bot())
                    self.loop.close()
            except Exception:
                pass
            self.status_changed.emit(False)

    def run(self) -> None:
        self.is_running = True
        self.run_bot()

    def stop(self) -> None:
        """Неблокирующая команда остановки для потока бота (без time.sleep в UI-потоке)."""
        self.save_session_state()
        self.log(self.tr.t("stopping_bot"))
        self.is_running = False
        for st in self.guild_states.values():
            st.intentional_disconnect = True
            st.play_generation += 1

        if self.loop and self.loop.is_running():
            async def _graceful_shutdown():
                if self._stop_event is not None:
                    self._stop_event.set()
                for t in (self._watchdog_task, self._library_watch_task, self._progress_task):
                    if t is not None:
                        t.cancel()
                await self._web_server.stop()
                if self.bot and not self.bot.is_closed():
                    for g in self.bot.guilds:
                        vc = g.voice_client
                        if vc:
                            try:
                                if vc.is_playing() or vc.is_paused():
                                    vc.stop()
                                await vc.disconnect(force=True)
                            except Exception:
                                pass
                    try:
                        await self.bot.close()
                    except Exception:
                        pass

            asyncio.run_coroutine_threadsafe(_graceful_shutdown(), self.loop)

