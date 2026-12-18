import asyncio
import os
import re
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import build_release
from lmb.config import BotConfig
from lmb.i18n import Translator
from lmb.library import MusicLibrary, search_tracks


class DummyAudioSource(discord.AudioSource):
    def __init__(self, frame_bytes: bytes = b"\x00" * 3840):
        self._frame = frame_bytes

    def read(self) -> bytes:
        return self._frame

    def is_opus(self) -> bool:
        return False


class CoreLogicTests(unittest.TestCase):
    def test_build_release_version_regex(self):
        version = build_release.read_app_version()
        self.assertTrue(version)
        self.assertRegex(version, r"^\d+\.\d+\.\d+")

    def test_i18n_ru_en_parity_and_placeholders(self):
        tr = Translator("ru")
        ru_keys = set(tr.translations["ru"].keys())
        en_keys = set(tr.translations["en"].keys())
        self.assertEqual(ru_keys, en_keys, f"Diff: {ru_keys ^ en_keys}")

        placeholder_re = re.compile(r"\{\}")
        for key in ru_keys:
            ru_cnt = len(placeholder_re.findall(tr.translations["ru"][key]))
            en_cnt = len(placeholder_re.findall(tr.translations["en"][key]))
            self.assertEqual(
                ru_cnt,
                en_cnt,
                f"Placeholder mismatch for '{key}': ru={ru_cnt}, en={en_cnt}",
            )

    def test_config_atomic_save_and_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = os.path.join(tmp, "bot_settings.json")
            cfg = BotConfig()
            cfg.token = "secret-token"
            cfg.volume = 0.75
            cfg.empty_channel_action = "sleep"
            cfg.normalize_audio = True
            cfg.reconnect_max = 0
            cfg.follow_mode = 2
            cfg.follow_user_id = "123456"
            self.assertTrue(cfg.save_to_file(cfg_path))
            self.assertFalse(os.path.exists(cfg_path + ".tmp"))

            loaded = BotConfig()
            self.assertTrue(loaded.load_from_file(cfg_path))
            self.assertEqual(loaded.token, "secret-token")
            self.assertAlmostEqual(loaded.volume, 0.75)
            self.assertEqual(loaded.empty_channel_action, "sleep")
            self.assertTrue(loaded.normalize_audio)
            self.assertEqual(loaded.reconnect_max, 0)
            self.assertEqual(loaded.follow_mode, 2)
            self.assertEqual(loaded.follow_user_id, "123456")

    def test_library_incremental_scan_and_smart_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            rock_dir = os.path.join(tmp, "Rock")
            os.makedirs(rock_dir, exist_ok=True)
            f1 = os.path.join(rock_dir, "Linkin Park - Numb.mp3")
            f2 = os.path.join(tmp, "Daft Punk - Harder Better.flac")
            for p in (f1, f2):
                with open(p, "wb") as fh:
                    fh.write(b"fake-audio")

            lib = MusicLibrary()
            with patch(
                "lmb.library.read_audio_tags",
                side_effect=lambda p: {
                    "display_name": os.path.splitext(os.path.basename(p))[0],
                    "title": os.path.splitext(os.path.basename(p))[0],
                    "artist": "—",
                    "album": "—",
                    "duration": 180,
                },
            ) as mock_read:
                files, added, removed = lib.scan(tmp, [".mp3", ".flac"])
                self.assertEqual(len(files), 2)
                self.assertEqual(added, 2)
                self.assertEqual(removed, 0)
                self.assertEqual(mock_read.call_count, 2)

                # Повторный скан не должен перечитывать теги с диска
                files2, added2, removed2 = lib.scan(tmp, [".mp3", ".flac"])
                self.assertEqual(len(files2), 2)
                self.assertEqual(added2, 0)
                self.assertEqual(removed2, 0)
                self.assertEqual(mock_read.call_count, 2)

                # Многословный поиск и поиск по подпапке
                res = search_tracks(files2, "linkin numb")
                self.assertEqual(len(res), 1)
                self.assertIn("Numb", res[0]["display_name"])

                res_folder = search_tracks(files2, "rock numb")
                self.assertEqual(len(res_folder), 1)

                # Удаление файла фиксируется дельтой
                os.remove(f2)
                files3, added3, removed3 = lib.scan(tmp, [".mp3", ".flac"])
                self.assertEqual(len(files3), 1)
                self.assertEqual(added3, 0)
                self.assertEqual(removed3, 1)

    def test_queue_and_tracked_audio_source(self):
        from lmb.player import PlaylistQueue, TrackedAudioSource

        q = PlaylistQueue()
        q.add_auto_track("auto1.mp3")
        q.add_user_track("user1.mp3")
        q.add_user_track("user2.mp3")
        q.add_user_track_next("urgent.mp3")

        # При уходе в Сон очищается только авто-очередь, заказы пользователей остаются
        q.clear_auto_queue()
        self.assertEqual(q.get_queue_info()["auto"], 0)
        self.assertEqual(q.get_queue_info()["user"], 3)

        self.assertEqual(q.get_next_track(), ("urgent.mp3", True))
        self.assertEqual(q.get_next_track(), ("user1.mp3", True))
        self.assertEqual(q.get_next_track(), ("user2.mp3", True))
        self.assertEqual(q.get_next_track(), (None, False))

        src = TrackedAudioSource(DummyAudioSource(), volume=0.5, start_seconds=30)
        for _ in range(250):  # 250 * 20ms = 5s
            chunk = src.read()
            self.assertTrue(chunk)
        self.assertEqual(src.elapsed_seconds, 35)

    def test_pcm_spectrum_computation(self):
        import math
        import struct
        from lmb.player import clear_latest_spectrum, compute_spectrum_bars, get_latest_spectrum

        clear_latest_spectrum()
        self.assertIsNone(get_latest_spectrum())

        silence = b"\x00" * 3840
        self.assertEqual(compute_spectrum_bars(silence, volume=1.0), (0.0,) * 26)

        # 440 Hz stereo sine at 48 kHz (960 frames)
        pcm = bytearray(3840)
        for i in range(960):
            sample = int(16000 * math.sin(2.0 * math.pi * 440.0 * i / 48000.0))
            struct.pack_into("<hh", pcm, i * 4, sample, sample)
        bars = compute_spectrum_bars(bytes(pcm), volume=0.5)
        self.assertEqual(len(bars), 26)
        self.assertTrue(all(0.0 <= b <= 1.0 for b in bars))
        self.assertGreater(max(bars), 0.1)

    def test_seek_parser_loop_history_and_session_persistence(self):
        from lmb.player import (
            GuildPlaybackState,
            clear_playback_session,
            load_playback_session,
            next_loop_mode,
            parse_seek_seconds,
            save_playback_session,
        )

        self.assertEqual(parse_seek_seconds("90"), 90)
        self.assertEqual(parse_seek_seconds("1:30"), 90)
        self.assertEqual(parse_seek_seconds("01:02:03"), 3723)
        self.assertEqual(parse_seek_seconds(45), 45)
        self.assertIsNone(parse_seek_seconds("1:75"))
        self.assertIsNone(parse_seek_seconds("-5"))
        self.assertIsNone(parse_seek_seconds("abc"))

        self.assertEqual(next_loop_mode("off"), "track")
        self.assertEqual(next_loop_mode("track"), "queue")
        self.assertEqual(next_loop_mode("queue"), "off")

        with tempfile.TemporaryDirectory() as tmp:
            existing_paths = []
            for idx in range(35):
                p = os.path.join(tmp, f"t{idx}.mp3")
                with open(p, "wb") as fh:
                    fh.write(b"x")
                existing_paths.append(p)

            st = GuildPlaybackState()
            for p in existing_paths:
                st.push_history(p)
            # Duplicate push at tail is ignored, cap is 30
            st.push_history(existing_paths[-1])
            self.assertEqual(len(st.history), 30)
            self.assertEqual(st.history[0], existing_paths[5])

            # Deleted file is skipped on pop_previous
            os.remove(existing_paths[-1])
            self.assertEqual(st.pop_previous(), existing_paths[-2])

            sess_file = os.path.join(tmp, "session.json")
            payload = {
                "guild_id": 42,
                "current_path": existing_paths[0],
                "position": 77,
                "is_user": True,
                "user_queue": [existing_paths[1]],
                "loop_mode": "queue",
            }
            save_playback_session(payload, session_path=sess_file)
            loaded = load_playback_session(session_path=sess_file)
            self.assertEqual(loaded, payload)
            clear_playback_session(session_path=sess_file)
            self.assertIsNone(load_playback_session(session_path=sess_file))

    def test_bot_service_commands_and_reconnect_policy(self):
        import discord
        from discord.ext import commands
        from lmb.bot_service import DiscordBotThread

        cfg = BotConfig()
        cfg.reconnect_enabled = True
        cfg.reconnect_delay = 5
        cfg.reconnect_max = 0
        tr = Translator("ru")
        bt = DiscordBotThread(cfg, tr)

        for attempt in (1, 5, 25):
            bt._reconnect_attempt = attempt
            self.assertFalse(bt._exceeded_reconnect_limit())
        self.assertEqual(bt._compute_backoff(1), 5)
        self.assertEqual(bt._compute_backoff(2), 10)
        self.assertEqual(bt._compute_backoff(10), 60)

        cfg.reconnect_max = 3
        bt._reconnect_attempt = 3
        self.assertFalse(bt._exceeded_reconnect_limit())
        bt._reconnect_attempt = 4
        self.assertTrue(bt._exceeded_reconnect_limit())

        intents = discord.Intents.default()
        intents.message_content = True
        intents.voice_states = True
        bt.bot = commands.Bot(command_prefix="!", intents=intents)
        bt.setup_commands()

        prefix_names = {cmd.name for cmd in bt.bot.commands}
        slash_names = {cmd.name for cmd in bt.bot.tree.get_commands()}
        expected = {
            "play", "playnext", "prev", "skip", "seek", "loop", "stop", "pause", "resume",
            "queue", "current", "clear", "volume", "shuffle",
            "sequential", "autoplay", "delete", "help",
        }
        self.assertEqual(prefix_names, expected)
        self.assertEqual(slash_names, expected)

    def test_gui_headless_first_run_and_language_switch(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QApplication
        from lmb.gui import MainWindow

        app = QApplication.instance() or QApplication([])
        with patch.object(BotConfig, "load_from_file", return_value=False), patch.object(
            BotConfig, "save_to_file", return_value=True
        ):
            win = MainWindow()
            # На первом запуске без bot_settings.json settings_loaded обязан быть True
            self.assertTrue(win.settings_loaded)
            self.assertEqual(win.empty_ch_action_combo.count(), 4)

            # Переключение языка RU <-> EN не должно падать
            win.on_language_changed(0)
            self.assertEqual(win.config.language, "ru")
            win.on_language_changed(1)
            self.assertEqual(win.config.language, "en")

            # Точный выбор треков с одинаковым display_name через UserRole
            sample_files = [
                {
                    "path": r"C:\Music\Album1\Track.mp3",
                    "name": "Track.mp3",
                    "relative": r"Album1\Track.mp3",
                    "display_name": "Same Name",
                    "duration": 120,
                },
                {
                    "path": r"C:\Music\Album2\Track.mp3",
                    "name": "Track.mp3",
                    "relative": r"Album2\Track.mp3",
                    "display_name": "Same Name",
                    "duration": 200,
                },
            ]
            win.update_music_list(sample_files)
            self.assertEqual(win.music_list.count(), 2)
            self.assertEqual(
                win.music_list.item(0).data(Qt.ItemDataRole.UserRole),
                r"C:\Music\Album1\Track.mp3",
            )
            self.assertEqual(
                win.music_list.item(1).data(Qt.ItemDataRole.UserRole),
                r"C:\Music\Album2\Track.mp3",
            )
            win.search_input.setText("album2 same")
            self.assertTrue(win.music_list.item(0).isHidden())
            self.assertFalse(win.music_list.item(1).isHidden())

            # Скролл колесом мыши по комбобоксу настроек игнорируется и не меняет индекс
            from PyQt6.QtCore import QPoint, QPointF
            from PyQt6.QtGui import QWheelEvent

            combo = win.empty_ch_action_combo
            initial_idx = combo.currentIndex()
            wheel_ev = QWheelEvent(
                QPointF(5.0, 5.0),
                QPointF(5.0, 5.0),
                QPoint(0, 120),
                QPoint(0, 120),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            combo.wheelEvent(wheel_ev)
            self.assertFalse(wheel_ev.isAccepted())
            self.assertEqual(combo.currentIndex(), initial_idx)

            # Проверка вкладки «Очередь» (5 вкладок, рендер очереди при активном боте)
            self.assertEqual(win.tabs.count(), 5)
            fake_bt = MagicMock()
            fake_bt.is_running = True
            win.bot_thread = fake_bt
            win._render_queue_snapshot(
                {
                    "user_items": [
                        {
                            "path": r"C:\Music\Album1\Track.mp3",
                            "name": "Ordered Song",
                            "duration": 185,
                            "source": "user",
                            "index": 0,
                        }
                    ],
                    "user_total": 1,
                    "auto_items": [
                        {
                            "path": r"C:\Music\Album2\Track.mp3",
                            "name": "Auto Song",
                            "duration": 210,
                            "source": "temp_playlist",
                            "index": 0,
                        }
                    ],
                    "auto_total": 10,
                    "autoplay_enabled": True,
                    "auto_random_live": False,
                }
            )
            self.assertIn("(1)", win.tabs.tabText(1))
            self.assertEqual(win.queue_list.count(), 4)  # 2 headers + 2 items
            win.bot_thread = None

            # Проверка иконочных кнопок обновления и клик-фидбэка
            self.assertEqual(win.refresh_btn.text(), "")
            self.assertEqual(win.refresh_channels_btn.text(), "")
            win.refresh_btn.spin_once(ms=10)
            self.assertTrue(win.refresh_btn._spinning)
            win.refresh_btn.trigger_flash()
            self.assertGreater(win.refresh_btn._flash_alpha, 0.0)

            win._force_quit = True
            win.close()
            win.deleteLater()
            app.processEvents()

    def test_queue_snapshot_and_occurrence_pop(self):
        from lmb.bot_service import DiscordBotThread

        cfg = BotConfig()
        cfg.autoplay_enabled = True
        cfg.exclude_repeats = True
        cfg.autoplay_mode = "sequential"
        tr = Translator("ru")
        sample = [
            {"path": "a.mp3", "name": "a.mp3", "relative": "a.mp3", "display_name": "Alpha", "duration": 100},
            {"path": "b.mp3", "name": "b.mp3", "relative": "b.mp3", "display_name": "Beta", "duration": 120},
            {"path": "c.mp3", "name": "c.mp3", "relative": "c.mp3", "display_name": "Gamma", "duration": 140},
        ]
        bt = DiscordBotThread(cfg, tr, initial_files=sample)
        bt.current_guild_id = 1
        st = bt._state(1)
        st.queue.add_user_track("c.mp3")

        snap = bt.build_queue_snapshot(1)
        self.assertEqual(snap["user_total"], 1)
        self.assertEqual(snap["user_items"][0]["name"], "Gamma")
        self.assertEqual(snap["auto_total"], 3)
        self.assertEqual([x["name"] for x in snap["auto_items"]], ["Alpha", "Beta", "Gamma"])

        bt._pop_queue_occurrence(1, "temp_playlist", 1, "b.mp3")
        snap2 = bt.build_queue_snapshot(1)
        self.assertEqual([x["name"] for x in snap2["auto_items"]], ["Alpha", "Gamma"])

    def test_reveal_file_in_explorer_fallback_and_missing(self):
        from lmb.gui import _reveal_file_in_explorer

        with self.assertRaises(FileNotFoundError):
            _reveal_file_in_explorer("Z:/nonexistent_dir_12345/missing.mp3")

        with tempfile.TemporaryDirectory() as tmp:
            tricky = os.path.join(tmp, "Earth, Wind & Fire - Track.mp3")
            with open(tricky, "wb") as fh:
                fh.write(b"x")
            with patch("ctypes.windll.shell32.ILCreateFromPathW", return_value=0), patch(
                "lmb.gui.subprocess.Popen"
            ) as mock_popen:
                _reveal_file_in_explorer(tricky.replace("\\", "/"))
                mock_popen.assert_called_once()
                cmd = mock_popen.call_args[0][0]
                self.assertIn("/select,", cmd)
                self.assertIn("Earth, Wind & Fire - Track.mp3", cmd)


class SleepStateMachineTests(unittest.IsolatedAsyncioTestCase):
    async def test_sleep_preserves_user_queue_and_wakes_on_human_join(self):
        from lmb.bot_service import DiscordBotThread

        cfg = BotConfig()
        cfg.empty_channel_action = "sleep"
        cfg.autoplay_enabled = True
        tr = Translator("ru")
        bt = DiscordBotThread(cfg, tr)
        bt.is_running = True

        guild = MagicMock(spec=discord.Guild)
        guild.id = 42
        guild.name = "TestGuild"

        vc_channel = MagicMock(spec=discord.VoiceChannel)
        vc_channel.id = 777
        vc_channel.name = "MusicRoom"
        vc_channel.members = []

        vc_client = MagicMock(spec=discord.VoiceClient)
        vc_client.is_playing.return_value = True
        vc_client.is_paused.return_value = False
        vc_client.is_connected.return_value = True
        vc_client.channel = vc_channel
        vc_client.disconnect = AsyncMock()
        guild.voice_client = vc_client

        st = bt._state(guild.id)
        st.current_song = {"path": "old.mp3", "name": "Old Song", "duration": 180}
        st.queue.add_user_track("user_ordered.mp3")
        st.queue.add_auto_track("stale_auto.mp3")

        await bt._enter_sleep_mode(guild, vc_channel.id, vc_channel.name, "Going to sleep")

        self.assertTrue(st.idle_sleeping)
        self.assertEqual(st.sleep_mode, "sleep")
        self.assertEqual(st.sleeping_channel_id, 777)
        self.assertIsNone(st.current_song)
        self.assertEqual(st.queue.user_queue, ["user_ordered.mp3"])
        self.assertEqual(st.queue.auto_queue, [])
        vc_client.stop.assert_called_once()
        vc_client.disconnect.assert_awaited_once()

        # Теперь человек заходит в канал — бот должен проснуться и запустить user_ordered.mp3 с 0:00
        guild.voice_client = None
        human = MagicMock(spec=discord.Member)
        human.bot = False
        human.display_name = "Alice"

        bt._connect_voice_safe = AsyncMock(return_value=(vc_client, True))
        bt.play_audio = AsyncMock()

        await bt._wake_from_sleep(guild, vc_channel, human)

        self.assertFalse(st.idle_sleeping)
        bt._connect_voice_safe.assert_awaited_once_with(guild, vc_channel)
        bt.play_audio.assert_awaited_once()
        played_args, played_kwargs = bt.play_audio.await_args
        self.assertEqual(played_args[1], "user_ordered.mp3")
        self.assertTrue(played_kwargs.get("is_user"))

    async def test_empty_channel_watch_does_not_self_cancel_before_ui_signals(self):
        from lmb.bot_service import DiscordBotThread

        cfg = BotConfig()
        cfg.empty_channel_action = "sleep"
        cfg.empty_channel_timeout = 1
        tr = Translator("ru")
        bt = DiscordBotThread(cfg, tr)
        bt.is_running = True

        emitted_np = []
        emitted_logs = []
        bt.now_playing.connect(lambda name, path, dur: emitted_np.append((name, path, dur)))
        bt.log_signal.connect(emitted_logs.append)

        guild = MagicMock(spec=discord.Guild)
        guild.id = 99
        vc_channel = MagicMock(spec=discord.VoiceChannel)
        vc_channel.id = 555
        vc_channel.name = "test"
        vc_channel.members = []

        vc_client = MagicMock(spec=discord.VoiceClient)
        vc_client.is_connected.return_value = True
        vc_client.is_playing.return_value = True
        vc_client.is_paused.return_value = False
        vc_client.channel = vc_channel
        vc_client.disconnect = AsyncMock()
        guild.voice_client = vc_client

        bt.bot = MagicMock()
        bt.bot.get_guild.return_value = guild

        st = bt._state(guild.id)
        st.current_song = {"path": "song.mp3", "name": "Song", "duration": 191}

        with patch("lmb.bot_service.asyncio.sleep", new=AsyncMock()):
            task = asyncio.create_task(bt._empty_channel_watch(guild.id))
            st.empty_watch_task = task
            await task

        self.assertTrue(st.idle_sleeping)
        self.assertIn((tr.t("sleeping_status"), "", 0), emitted_np)
        self.assertTrue(any("выхожу в режим сна" in line for line in emitted_logs))
        bt.now_playing.disconnect()
        bt.log_signal.disconnect()

    async def test_web_server_endpoints_and_path_validation(self):
        import socket
        from aiohttp import ClientSession
        from lmb.bot_service import DiscordBotThread

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            free_port = s.getsockname()[1]

        with tempfile.TemporaryDirectory() as tmp:
            real_audio = os.path.join(tmp, "valid.mp3")
            with open(real_audio, "wb") as fh:
                fh.write(b"ID3_FAKE_AUDIO_BYTES_0123456789")

            cfg = BotConfig()
            cfg.web_enabled = True
            cfg.web_port = free_port
            tr = Translator("ru")
            sample = [
                {
                    "path": real_audio,
                    "name": "valid.mp3",
                    "relative": "valid.mp3",
                    "display_name": "Valid Track",
                    "duration": 215,
                }
            ]
            bt = DiscordBotThread(cfg, tr, initial_files=sample)
            bt.is_running = True
            bt.bot_name = "LMB"
            bt.current_guild_id = 1
            bt.log("Тестовое событие")
            bt.on_queue_item_action = MagicMock()

            await bt._web_server.start()
            try:
                base = f"http://127.0.0.1:{free_port}"
                async with ClientSession() as session:
                    async with session.get(f"{base}/") as resp:
                        self.assertEqual(resp.status, 200)
                        html = await resp.text()
                        self.assertIn("paneQueue", html)
                        self.assertIn("localAudio", html)
                        self.assertIn("mobNav", html)
                        self.assertIn("ctxMenu", html)
                        self.assertIn("audioModeSeg", html)
                        self.assertNotIn("row-acts", html)

                    async with session.get(f"{base}/api/status") as resp:
                        self.assertEqual(resp.status, 200)
                        st_data = await resp.json()
                        self.assertEqual(st_data["bot_name"], "LMB")
                        self.assertIn("queue_snapshot", st_data)
                        self.assertTrue(st_data["permissions"]["is_local"])
                        self.assertTrue(st_data["permissions"]["can_open_folder"])
                        self.assertTrue(st_data["permissions"]["can_admin"])
                        self.assertTrue(any("Тестовое событие" in ln for ln in st_data["logs"]))

                    # Через прокси/удалённый запрос can_open_folder обязан быть False и open_folder -> 403
                    async with session.get(
                        f"{base}/api/status", headers={"X-Forwarded-For": "203.0.113.10"}
                    ) as resp:
                        remote_st = await resp.json()
                        self.assertFalse(remote_st["permissions"]["can_open_folder"])
                    async with session.post(
                        f"{base}/api/action",
                        headers={"X-Forwarded-For": "203.0.113.10"},
                        json={"action": "open_folder", "rel": "valid.mp3"},
                    ) as resp:
                        self.assertEqual(resp.status, 403)

                    # Проверка Web PIN для внешних клиентов (блокировка, вход, лимит попыток)
                    cfg.web_pin = "4815"
                    rm_hdr = {"X-Forwarded-For": "198.51.100.25"}
                    async with session.get(f"{base}/api/status", headers=rm_hdr) as resp:
                        locked_st = await resp.json()
                        self.assertTrue(locked_st["permissions"]["pin_required"])
                        self.assertFalse(locked_st["permissions"]["pin_unlocked"])
                        self.assertFalse(locked_st["permissions"]["can_control"])
                        self.assertFalse(locked_st["permissions"]["can_admin"])

                    async with session.post(
                        f"{base}/api/action", headers=rm_hdr, json={"action": "loop"}
                    ) as resp:
                        self.assertEqual(resp.status, 403)

                    async with session.post(
                        f"{base}/api/auth", headers=rm_hdr, json={"pin": "0000"}
                    ) as resp:
                        self.assertEqual(resp.status, 401)

                    async with session.post(
                        f"{base}/api/auth", headers=rm_hdr, json={"pin": "4815"}
                    ) as resp:
                        self.assertEqual(resp.status, 200)
                        auth_data = await resp.json()
                        token = auth_data["token"]
                        self.assertTrue(token)

                    unlocked_hdr = {**rm_hdr, "X-Web-Auth": token}
                    async with session.get(f"{base}/api/status", headers=unlocked_hdr) as resp:
                        un_st = await resp.json()
                        self.assertTrue(un_st["permissions"]["pin_unlocked"])
                        self.assertTrue(un_st["permissions"]["can_control"])
                        self.assertTrue(un_st["permissions"]["can_admin"])
                        self.assertFalse(un_st["permissions"]["can_open_folder"])

                    brute_hdr = {"X-Forwarded-For": "198.51.100.99"}
                    for _ in range(5):
                        async with session.post(
                            f"{base}/api/auth", headers=brute_hdr, json={"pin": "1111"}
                        ) as resp:
                            self.assertEqual(resp.status, 401)
                    async with session.post(
                        f"{base}/api/auth", headers=brute_hdr, json={"pin": "4815"}
                    ) as resp:
                        self.assertEqual(resp.status, 429)
                    cfg.web_pin = ""

                    # Стриминг текущего трека бота (?current=1) для режима Синхронно
                    async with session.get(f"{base}/api/stream?current=1") as resp:
                        self.assertEqual(resp.status, 404)
                    bt._state(1).current_song = {"path": real_audio, "name": "Valid Track", "duration": 215}
                    async with session.get(
                        f"{base}/api/stream?current=1", headers={"Range": "bytes=0-3"}
                    ) as resp:
                        self.assertEqual(resp.status, 206)
                        self.assertEqual(await resp.read(), b"ID3_")

                    async with session.get(f"{base}/api/tracks") as resp:
                        tracks = await resp.json()
                        self.assertEqual(len(tracks), 1)
                        self.assertEqual(tracks[0]["dur"], 215)

                    # HTTP Range-стриминг аудио для браузерного плеера и телефона
                    async with session.get(
                        f"{base}/api/stream?rel=valid.mp3",
                        headers={"Range": "bytes=0-3"},
                    ) as resp:
                        self.assertEqual(resp.status, 206)
                        chunk = await resp.read()
                        self.assertEqual(chunk, b"ID3_")

                    # Стриминг и удаление произвольного пути вне фонотеки отклоняются
                    async with session.get(f"{base}/api/stream?path=C:/evil.mp3") as resp:
                        self.assertEqual(resp.status, 404)
                    async with session.post(
                        f"{base}/api/action",
                        json={"action": "delete_file", "path": "C:/evil.mp3"},
                    ) as resp:
                        self.assertEqual(resp.status, 404)

                    # Произвольный путь вне фонотеки обязан отклоняться
                    async with session.post(
                        f"{base}/api/action",
                        json={"action": "queue_item", "op": "play_now", "source": "user", "index": 0, "path": "C:/evil.mp3"},
                    ) as resp:
                        self.assertEqual(resp.status, 200)
                    bt.on_queue_item_action.assert_not_called()

                    # Валидный трек из фонотеки проходит
                    async with session.post(
                        f"{base}/api/action",
                        json={"action": "queue_item", "op": "move_next", "source": "temp_playlist", "index": 0, "path": real_audio},
                    ) as resp:
                        self.assertEqual(resp.status, 200)
                    bt.on_queue_item_action.assert_called_once_with("move_next", "temp_playlist", 0, real_audio)

                    # Переключение loop через /api/action и проверка в /api/status
                    async with session.post(f"{base}/api/action", json={"action": "loop"}) as resp:
                        self.assertEqual(resp.status, 200)
                    async with session.get(f"{base}/api/status") as resp:
                        st_after = await resp.json()
                        self.assertEqual(st_after["loop_mode"], "track")

                    # WebSocket спектра отдаёт валидный JSON-массив
                    async with session.ws_connect(f"{base}/ws/spectrum") as ws:
                        parsed = await asyncio.wait_for(ws.receive_json(), timeout=2.0)
                        self.assertIsInstance(parsed, list)
            finally:
                await bt._web_server.stop()

    async def test_discord_player_card_and_silent_skip(self):
        from lmb.bot_service import DiscordBotThread

        cfg = BotConfig()
        cfg.volume = 0.4
        cfg.autoplay_enabled = True
        tr = Translator("ru")
        bt = DiscordBotThread(cfg, tr)
        bt.is_running = True

        guild = MagicMock(spec=discord.Guild)
        guild.id = 77
        vc_channel = MagicMock(spec=discord.VoiceChannel)
        vc_channel.id = 888
        vc_channel.name = "Music"
        vc_client = MagicMock(spec=discord.VoiceClient)
        vc_client.is_playing.return_value = True
        vc_client.is_paused.return_value = False
        vc_client.channel = vc_channel
        guild.voice_client = vc_client

        bt.bot = MagicMock()
        bt.bot.get_guild.return_value = guild

        st = bt._state(guild.id)
        st.current_song = {"path": "song1.mp3", "name": "Lucid Dream", "duration": 200, "is_user": True}
        st.queue.add_user_track("song2.mp3")

        embed = bt._build_player_embed(guild.id)
        self.assertEqual(embed.title, "Lucid Dream")
        self.assertEqual(len(embed.fields), 4)  # duration, volume, mode, up next

        view = bt._build_player_view(guild.id)
        self.assertEqual(len(view.children), 5)
        self.assertEqual(view.children[0].label, tr.t("dc_btn_prev"))
        self.assertEqual(view.children[3].label, tr.t("dc_btn_loop_off"))

        ctx = MagicMock()
        ctx.guild = guild
        ctx.send = AsyncMock()
        bt._start_next_or_autoplay = AsyncMock()
        await bt.skip_track(ctx, silent=True)
        ctx.send.assert_not_awaited()
        bt._start_next_or_autoplay.assert_awaited_once()

    async def test_prev_loop_and_session_restore(self):
        from lmb.bot_service import DiscordBotThread

        with tempfile.TemporaryDirectory() as tmp:
            p1 = os.path.join(tmp, "first.mp3")
            p2 = os.path.join(tmp, "second.mp3")
            for p in (p1, p2):
                with open(p, "wb") as fh:
                    fh.write(b"audio")

            cfg = BotConfig()
            self.assertFalse(cfg.restore_session)
            tr = Translator("ru")
            bt_off = DiscordBotThread(cfg, tr)
            bt_off._pending_session = {"guild_id": 99, "current_path": p1, "position": 30}
            bt_off._apply_pending_session(99)
            self.assertIsNone(bt_off._state(99).restored_resume)

            cfg.restore_session = True
            bt = DiscordBotThread(cfg, tr)
            bt.is_running = True

            guild = MagicMock(spec=discord.Guild)
            guild.id = 99
            vc_channel = MagicMock(spec=discord.VoiceChannel)
            vc_channel.id = 111
            vc_channel.name = "Voice"
            vc_client = MagicMock(spec=discord.VoiceClient)
            vc_client.is_connected.return_value = True
            vc_client.is_playing.return_value = True
            vc_client.is_paused.return_value = False
            vc_client.channel = vc_channel
            guild.voice_client = vc_client

            bt.bot = MagicMock()
            bt.bot.get_guild.return_value = guild
            bt.play_audio = AsyncMock()

            # 1. Восстановление сохранённой сессии на точной секунде
            bt._pending_session = {
                "guild_id": 99,
                "current_path": p1,
                "position": 64,
                "is_user": True,
                "user_queue": [p2],
                "loop_mode": "queue",
            }
            bt._apply_pending_session(99)
            st = bt._state(99)
            self.assertEqual(st.loop_mode, "queue")
            self.assertEqual(st.queue.user_queue, [p2])

            ctx = MagicMock()
            ctx.guild = guild
            await bt._start_next_or_autoplay(ctx, 99)
            bt.play_audio.assert_awaited_once_with(
                ctx, p1, is_user=True, start_seconds=64, allow_startup_song=False
            )

            # 2. Loop 'track' повторяет завершившийся трек
            bt.play_audio.reset_mock()
            st.loop_mode = "track"
            st.play_generation = 5
            st.current_song = {"path": p1, "name": "first", "is_user": True, "duration": 180}
            await bt._on_track_finished(99, 5, None)
            self.assertEqual(bt.play_audio.await_args.args[1], p1)

            # 3. Prev возвращает предыдущий трек и ставит текущий в начало очереди
            bt.play_audio.reset_mock()
            st.loop_mode = "off"
            st.push_history(p1)
            st.current_song = {"path": p2, "name": "second", "is_user": True, "duration": 180}
            await bt.prev_track(ctx, silent=True)
            self.assertEqual(st.queue.user_queue[0], p2)
            self.assertEqual(bt.play_audio.await_args.args[1], p1)

    async def test_startup_song_plays_on_auto_connect(self):
        from lmb.bot_service import DiscordBotThread

        with tempfile.TemporaryDirectory() as tmp:
            intro = os.path.join(tmp, "intro.mp3")
            with open(intro, "wb") as fh:
                fh.write(b"audio")

            cfg = BotConfig()
            cfg.auto_connect_enabled = True
            cfg.autoplay_enabled = False
            cfg.startup_song_path = intro
            cfg.default_guild_id = 123
            cfg.default_voice_channel_id = 456
            cfg.default_text_channel_id = 789

            bt = DiscordBotThread(cfg, Translator("ru"))
            bt.is_running = True

            guild = MagicMock(spec=discord.Guild)
            guild.id = 123
            guild.name = "TestGuild"

            human = MagicMock()
            human.bot = False
            vc_channel = MagicMock(spec=discord.VoiceChannel)
            vc_channel.id = 456
            vc_channel.name = "Music"
            vc_channel.members = [human]

            text_channel = MagicMock()
            text_channel.id = 789
            text_channel.send = AsyncMock()

            vc_client = MagicMock(spec=discord.VoiceClient)
            vc_client.is_connected.return_value = True
            vc_client.is_playing.return_value = False
            vc_client.is_paused.return_value = False
            vc_client.channel = vc_channel
            guild.voice_client = vc_client

            def _get_channel(cid):
                if cid == 456:
                    return vc_channel
                if cid == 789:
                    return text_channel
                return None

            guild.get_channel.side_effect = _get_channel
            bt.bot = MagicMock()
            bt.bot.get_guild.return_value = guild
            bt._connect_voice_safe = AsyncMock(return_value=(vc_client, True))
            bt.play_audio = AsyncMock()

            ok = await bt.auto_connect_to_channel(is_reconnect=False)
            self.assertTrue(ok)
            bt.play_audio.assert_awaited_once()
            self.assertEqual(bt.play_audio.await_args.args[1], intro)
            self.assertTrue(bt._state(123).startup_song_played)

    async def test_web_only_mode_runs_without_discord_token(self):
        import socket
        from aiohttp import ClientSession
        from lmb.bot_service import DiscordBotThread

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            free_port = sock.getsockname()[1]

        with tempfile.TemporaryDirectory() as tmp:
            song = os.path.join(tmp, "track.mp3")
            with open(song, "wb") as fh:
                fh.write(b"ID3_DATA")

            cfg = BotConfig()
            cfg.discord_enabled = False
            cfg.token = ""
            cfg.music_folder = tmp
            cfg.web_port = free_port

            bt = DiscordBotThread(cfg, Translator("ru"))
            bt.start()
            try:
                base = f"http://127.0.0.1:{free_port}"
                st_json = None
                async with ClientSession() as session:
                    for _ in range(30):
                        try:
                            async with session.get(f"{base}/api/status") as resp:
                                if resp.status == 200:
                                    st_json = await resp.json()
                                    break
                        except Exception:
                            await asyncio.sleep(0.05)
                self.assertIsNotNone(st_json)
                self.assertTrue(st_json["running"])
                self.assertFalse(st_json["discord_enabled"])
                self.assertEqual(st_json["track_count"], 1)
            finally:
                bt.stop()
                bt.wait(3000)
            self.assertFalse(bt.isRunning())

    async def test_web_wallpaper_and_bulk_actions(self):
        import socket
        from aiohttp import ClientSession
        from lmb.bot_service import DiscordBotThread

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            free_port = sock.getsockname()[1]

        with tempfile.TemporaryDirectory() as tmp:
            t1 = os.path.join(tmp, "a.mp3")
            t2 = os.path.join(tmp, "b.mp3")
            t3 = os.path.join(tmp, "c.mp3")
            wp = os.path.join(tmp, "bg.png")
            for p in (t1, t2, t3):
                with open(p, "wb") as fh:
                    fh.write(b"ID3_DATA")
            with open(wp, "wb") as fh:
                fh.write(b"\x89PNG\r\n\x1a\nBGDATA")

            cfg = BotConfig()
            cfg.music_folder = tmp
            cfg.web_port = free_port
            cfg.web_wallpaper_enabled = False
            cfg.web_wallpaper_path = wp

            cfg_file = os.path.join(tmp, "settings.json")
            cfg.web_wallpaper_enabled = True
            self.assertTrue(cfg.save_to_file(cfg_file))
            reloaded = BotConfig()
            self.assertTrue(reloaded.load_from_file(cfg_file))
            self.assertTrue(reloaded.web_wallpaper_enabled)
            self.assertEqual(reloaded.web_wallpaper_path, wp.replace("\\", "/"))
            cfg.web_wallpaper_enabled = False

            files = [
                {"path": t1, "display_name": "Track A", "relative": "a.mp3", "duration": 100},
                {"path": t2, "display_name": "Track B", "relative": "b.mp3", "duration": 120},
                {"path": t3, "display_name": "Track C", "relative": "c.mp3", "duration": 140},
            ]
            bt = DiscordBotThread(cfg, Translator("ru"), initial_files=files)
            bt.loop = asyncio.get_running_loop()
            bt.bot = MagicMock()
            bt.bot.guilds = []
            bt.is_running = True
            bt.current_guild_id = 1
            st = bt._state(1)
            st.queue.add_user_track(t1)
            st.queue.add_user_track(t2)
            st.queue.add_user_track(t3)

            bt.on_bulk_tracks_from_gui = MagicMock()
            bt.delete_file_from_disk = AsyncMock(return_value=True)

            await bt._web_server.start()
            try:
                base = f"http://127.0.0.1:{free_port}"
                async with ClientSession() as session:
                    async with session.get(f"{base}/") as resp:
                        html = await resp.text()
                        self.assertIn("webBg", html)
                        self.assertIn("musicBulkBar", html)
                        self.assertIn("queueBulkBar", html)

                    # Disabled web wallpaper -> empty token and 404
                    async with session.get(f"{base}/api/status") as resp:
                        st_off = await resp.json()
                        self.assertEqual(st_off["wallpaper_token"], "")
                    async with session.get(f"{base}/api/wallpaper") as resp:
                        self.assertEqual(resp.status, 404)

                    # Enabled web wallpaper -> non-empty token and 200 image bytes
                    cfg.web_wallpaper_enabled = True
                    async with session.get(f"{base}/api/status") as resp:
                        st_on = await resp.json()
                        self.assertTrue(st_on["wallpaper_token"])
                    async with session.get(f"{base}/api/wallpaper") as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertEqual(await resp.read(), b"\x89PNG\r\n\x1a\nBGDATA")

                    # bulk_tracks resolves valid tracks in order
                    async with session.post(
                        f"{base}/api/action",
                        json={
                            "action": "bulk_tracks",
                            "mode": "next",
                            "items": [{"rel": "a.mp3"}, {"rel": "c.mp3"}],
                        },
                    ) as resp:
                        self.assertEqual(resp.status, 200)
                    bt.on_bulk_tracks_from_gui.assert_called_once_with(
                        "next", [(t1, "Track A"), (t3, "Track C")]
                    )

                    # bulk_queue_items removes indices 0 and 2 safely (leaving t2)
                    async with session.post(
                        f"{base}/api/action",
                        json={
                            "action": "bulk_queue_items",
                            "op": "remove",
                            "items": [
                                {"source": "user", "index": 0, "path": t1},
                                {"source": "user", "index": 2, "path": t3},
                            ],
                        },
                    ) as resp:
                        self.assertEqual(resp.status, 200)
                    await asyncio.sleep(0.05)
                    self.assertEqual(list(st.queue.user_queue), [t2])

                    # bulk_delete_files requires admin and skips non-whitelisted paths
                    async with session.post(
                        f"{base}/api/action",
                        json={
                            "action": "bulk_delete_files",
                            "items": [{"rel": "a.mp3"}, {"path": "C:/evil.mp3"}, {"rel": "b.mp3"}],
                        },
                    ) as resp:
                        self.assertEqual(resp.status, 200)
                    self.assertEqual(bt.delete_file_from_disk.await_count, 2)
            finally:
                await bt._web_server.stop()

    def test_multi_role_user_access_config_checks_and_widget(self):
        import json
        from types import SimpleNamespace
        from PyQt6.QtWidgets import QApplication
        from lmb.bot_service import member_has_roles
        from lmb.gui import AccessListCard

        # 1. Legacy single-ID migration + multi-list persistence
        with tempfile.TemporaryDirectory() as tmp:
            legacy_file = os.path.join(tmp, "legacy.json")
            with open(legacy_file, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "role_control_enabled": True,
                        "control_role_id": 111,
                        "admin_role_id": 222,
                    },
                    fh,
                )
            cfg = BotConfig()
            self.assertTrue(cfg.load_from_file(legacy_file))
            self.assertEqual(cfg.control_role_ids, [111])
            self.assertEqual(cfg.admin_role_ids, [222])
            self.assertEqual(cfg.control_role_id, 111)
            self.assertEqual(cfg.admin_role_id, 222)

            cfg.control_role_ids = [111, 333]
            cfg.control_user_ids = [444]
            cfg.admin_role_ids = [222, 555]
            cfg.admin_user_ids = [666]
            cfg.access_labels = {"111": "@DJ", "666": "Owner"}
            saved_file = os.path.join(tmp, "new.json")
            self.assertTrue(cfg.save_to_file(saved_file))

            reloaded = BotConfig()
            self.assertTrue(reloaded.load_from_file(saved_file))
            self.assertEqual(reloaded.control_role_ids, [111, 333])
            self.assertEqual(reloaded.control_user_ids, [444])
            self.assertEqual(reloaded.admin_role_ids, [222, 555])
            self.assertEqual(reloaded.admin_user_ids, [666])
            self.assertEqual(reloaded.access_labels["111"], "@DJ")

        # 2. member_has_roles checks multiple roles and user IDs
        bot_stub = SimpleNamespace(config=reloaded)
        guild_stub = MagicMock()
        mk_member = lambda uid, rids: SimpleNamespace(
            id=uid, roles=[SimpleNamespace(id=r) for r in rids]
        )
        # Patch isinstance check by passing guild.get_member returning our member stub
        def _check(uid, rids, check_admin):
            m = mk_member(uid, rids)
            guild_stub.get_member.return_value = m
            return member_has_roles(m, guild_stub, bot_stub, reloaded.control_role_id, reloaded.admin_role_id, check_admin=check_admin)

        self.assertTrue(_check(666, [], check_admin=True))
        self.assertTrue(_check(666, [], check_admin=False))
        self.assertTrue(_check(999, [555], check_admin=True))
        self.assertTrue(_check(444, [], check_admin=False))
        self.assertFalse(_check(444, [], check_admin=True))
        self.assertTrue(_check(999, [333], check_admin=False))
        self.assertFalse(_check(999, [333], check_admin=True))
        self.assertFalse(_check(999, [777], check_admin=False))

        # 3. AccessControlDialog + AccessListCard add/dedup/remove flow (dropdown + manual ID)
        from lmb.gui import AccessControlDialog

        app = QApplication.instance() or QApplication([])
        dlg = AccessControlDialog(Translator("ru"))
        dlg.set_available_choices(
            roles=[{"id": 1001, "name": "DJ", "color": "#2196f3"}],
            members=[{"id": 2002, "name": "Alice", "username": "alice"}],
        )
        card = dlg.control_card
        # Select role from dropdown
        card._combo.setCurrentIndex(1)
        card._on_add_clicked()
        # Add member by manual numeric ID (auto-resolves known member!)
        card._combo.setEditText("2002")
        card._on_add_clicked()
        # Add unknown manual ID (stored with auto-ID badge, works for both role and user)
        card._combo.setEditText("3003")
        card._on_add_clicked()
        # Duplicate ignored
        card._combo.setEditText("1001")
        card._on_add_clicked()

        r_ids, u_ids, labels = card.get_entries()
        self.assertEqual(r_ids, [1001, 3003])
        self.assertEqual(u_ids, [2002])
        self.assertEqual(labels["1001"], "@DJ")
        self.assertEqual(labels["2002"], "Alice")

        card._remove_entry("user", 2002)
        r_ids2, u_ids2, _ = card.get_entries()
        self.assertEqual(r_ids2, [1001, 3003])
        self.assertEqual(u_ids2, [])
        dlg.close()
        app.processEvents()

    def test_fix_tag_encoding_cp1251_mojibake(self):
        from lmb.library import _fix_tag_encoding

        mojibake_title = "Во мраке ночи".encode("cp1251").decode("latin1")
        self.assertEqual(_fix_tag_encoding(mojibake_title), "Во мраке ночи")
        self.assertEqual(_fix_tag_encoding("Во мраке ночи"), "Во мраке ночи")
        self.assertEqual(_fix_tag_encoding("Café"), "Café")
        self.assertEqual(_fix_tag_encoding("Beyoncé"), "Beyoncé")
        self.assertEqual(_fix_tag_encoding("Rammstein"), "Rammstein")
        self.assertIsNone(_fix_tag_encoding("   "))


if __name__ == "__main__":
    unittest.main()

