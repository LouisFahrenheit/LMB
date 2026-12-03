# PyInstaller: discord кладёт libopus в discord/bin/*.dll — без этого в EXE будет OpusNotLoaded.
# Сборка: pyinstaller ... --additional-hooks-dir "папка_с_этим_файлом"
from PyInstaller.utils.hooks import collect_all, collect_data_files

datas = collect_data_files("discord")
binaries = []
hiddenimports = []

try:
    _dd, _db, _dh = collect_all("davey")
    datas += _dd
    binaries += _db
    hiddenimports += _dh
except Exception:
    pass
