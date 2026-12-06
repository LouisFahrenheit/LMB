# Local Music Bot (LMB) for Discord

**[English](#-english)** · **[Русский](#-русский)** · **[Development](#dev-build)** 

## 🇺🇸 English

**Local Music Bot** is a **Windows** app for playing **music from your computer** in Discord voice channels or directly in a **web browser** (on PC and mobile, including a standalone Web-only mode without Discord).
<img src="Screenshots/Demo-1.png" width="900">
### Features

- Play tracks from a folder, search by tags/filename, or pick a random track  
- Queue, previous/skip, seek, loop (track/queue), pause, volume, clear queue  
- Autoplay: **shuffle** or **sequential**
- Chat commands: **`!`** prefix and **`/`** slash commands with an interactive Discord player card
- Optional **autostart** and **auto-connect** to a chosen voice channel  
- **Follow Users** feature to automatically switch voice channels alongside you
- **Role-based** restrictions on who can use stop, delete-from-disk, etc.  
- Built-in **Web UI** (desktop & mobile layouts) with remote control, **browser audio playback** (synced with the bot or standalone local mode with mobile background playback), and optional **Web PIN** protection
- **Web-only mode**: disable Discord in Settings to run the app as a standalone Web music player without a bot token
- All bot setup in the app window: token, music folder, FFmpeg, channels  
- Album art from file tags; optional **custom wallpaper** in the app  

### How to use

1. Open **[Releases](https://github.com/LouisFahrenheit/LMB/releases)** and download the latest build.  
2. Unzip anywhere and run the **EXE**.  
3. You need **your own** Discord bot (free). The **“Info”** tab in the app walks you through creating the app, enabling permissions, and inviting the bot.  
4. **FFmpeg** is required for audio: install it system-wide, place `ffmpeg.exe` next to the EXE, or set the full path in settings.
```bash
winget install "FFmpeg (Essentials Build)"
```

Then enter your **bot token** and **music folder** and start the bot from the app (or disable Discord in Settings to use the **Web player** without a token).

### Security

**`bot_settings.json`** stores your token in plain text. Do not share that file or a zip of the app folder if it contains your settings. To share the bot with friends, send them this page or the release link

---

## 🇷🇺 Русский

**Local Music Bot** — программа для Windows, которая проигрывает **музыку с вашего компьютера** в голосовых каналах Discord и в **веб-браузере** (на ПК и телефоне, включая автономный Web-режим без Discord).

### Возможности

- Играть треки из папки, искать по тегам/имени файла или включить случайный трек  
- Очередь, назад/пропуск, перемотка, повтор (трек/очередь), пауза, громкость
- Автоплейлист: **перемешивание** или **по порядку** 
- Команды в чате: префикс **`!`** и **слэш-команды** **`/`** с интерактивной карточкой плеера
- **Автозапуск** программы и **автоподключение** к выбранному голосовому каналу  
- Функция **Следования за пользователем** — бот прыгает по каналам вместе с вами
- Ограничение команд по **ролям** на сервере  
- Встроенный **веб-интерфейс** (ПК и мобильная версия) с управлением, **воспроизведением в браузере** (синхронно с ботом или автономно, с фоновым режимом на телефоне) и опциональным **PIN-кодом**
- **Режим «Только Web»**: можно отключить Discord в настройках и использовать программу как локальный веб-плеер без токена бота
- Вся настройка бота — через окно программы  
- Обложки из тегов файлов, при желании — **свои обои** в окне приложения  

### Как пользоваться

1. Откройте **[Releases](https://github.com/LouisFahrenheit/LMB/releases)** и скачайте последнюю сборку.  
2. Распакуйте в любую папку и запустите **EXE**.  
3. В Discord нужен **свой бот** (бесплатно): как создать приложение, включить нужные права и пригласить бота — пошагово во вкладке **«Инфо»** в программе.  
4. Для звука нужен **FFmpeg**: - Выполните 
```bash
winget install "FFmpeg (Essentials Build)"
```
Альтернатива - Положите `ffmpeg.exe` рядом с ботом или укажите полный путь к нему в настройках.  

Дальше в программе укажите **токен бота** и **папку с музыкой** (либо отключите Discord в настройках для работы только через **Web-плеер** без токена).

### Безопасность

Файл **`bot_settings.json`** хранит токен в открытом виде. Не отправляйте его и не выкладывайте папку с программой, если в ней ваши настройки. Чтобы поделиться ботом с друзьями, отправьте ссылку на эту страницу или на релиз.

---

<a id="dev-build"></a>

## Development

**Stack:** Windows, CPython 3.8+, `requirements.txt`. Main script: `Local_Music_Bot.pyw`. PyInstaller uses `LocalMusicBot.spec` and `hook-discord.py`; the spec expects Opus DLLs under `discord/bin` (install voice deps via `requirements.txt`).

```bash
pip install -r requirements.txt
pythonw Local_Music_Bot.pyw    # use python … for console output
```

**Build:** `pip install -r requirements-build.txt`, then `pyinstaller --noconfirm --clean LocalMusicBot.spec` → `dist/LMB.exe`. For the release ZIP (`Local_Music_Bot_<version>/LMB.exe`, version from `APP_VERSION` in `lmb/__init__.py`), run `python build_release.py`. A GitHub Action is also configured to automatically compile and attach the `.exe` upon publishing a release.

---
Repository: [github.com/LouisFahrenheit/LMB](https://github.com/LouisFahrenheit/LMB) 
