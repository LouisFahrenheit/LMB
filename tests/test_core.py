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
            "play", "playnext", "skip", "stop", "pause", "resume",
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

        cfg = BotConfig()
        cfg.web_enabled = True
        cfg.web_port = free_port
        tr = Translator("ru")
        sample = [
            {"path": "valid.mp3", "name": "valid.mp3", "relative": "valid.mp3", "display_name": "Valid Track", "duration": 215}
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

                async with session.get(f"{base}/api/status") as resp:
                    self.assertEqual(resp.status, 200)
                    st_data = await resp.json()
                    self.assertEqual(st_data["bot_name"], "LMB")
                    self.assertIn("queue_snapshot", st_data)
                    self.assertTrue(any("Тестовое событие" in ln for ln in st_data["logs"]))

                async with session.get(f"{base}/api/tracks") as resp:
                    tracks = await resp.json()
                    self.assertEqual(len(tracks), 1)
                    self.assertEqual(tracks[0]["dur"], 215)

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
                    json={"action": "queue_item", "op": "move_next", "source": "temp_playlist", "index": 0, "path": "valid.mp3"},
                ) as resp:
                    self.assertEqual(resp.status, 200)
                bt.on_queue_item_action.assert_called_once_with("move_next", "temp_playlist", 0, "valid.mp3")
        finally:
            await bt._web_server.stop()


if __name__ == "__main__":
    unittest.main()

