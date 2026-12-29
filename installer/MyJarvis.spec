# Рецепт для PyInstaller: что положить внутрь программы. Запускает его build.py
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT))
from about import VERSION

# Файлы перечислены поимённо, чтобы ничего личное из папки не попало внутрь случайно
datas = [(str(ROOT / name), folder) for name, folder in (
    ("names.json", "."), ("LICENSE", "."), ("THIRD_PARTY.md", "."),
    ("design/icon.ico", "design"), ("design/arrow.svg", "design"), ("design/check.svg", "design"))]
datas += [(str(ROOT / "build" / "licenses"), "licenses")]
datas += collect_data_files("piper_tts", includes=["espeak-ng-data/**"])
binaries = collect_dynamic_libs("vosk")
hidden = ["piper_tts.phonemize_espeak", "piper_tts.espeakbridge", "_cffi_backend",
          "winrt.windows.media.control", "winrt.windows.foundation",
          "winrt.windows.foundation.collections", "winrt.windows.storage.streams"]
for package in ("sherpa_onnx", "soundcard", "winrt"):
    more_datas, more_binaries, more_hidden = collect_all(package)
    datas += more_datas
    binaries += more_binaries
    hidden += more_hidden

numbers = tuple(([int(n) for n in VERSION.split(".")] + [0, 0, 0])[:4])
version_file = ROOT / "build" / "version.txt"
version_file.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}),
  kids=[StringFileInfo([StringTable('041904B0', [
      StringStruct('FileDescription', 'Мой Джарвис'), StringStruct('ProductName', 'MyJarvis'),
      StringStruct('FileVersion', '{VERSION}'), StringStruct('ProductVersion', '{VERSION}'),
      StringStruct('OriginalFilename', 'MyJarvis.exe')])]),
    VarFileInfo([VarStruct('Translation', [1049, 1200])])])
""", encoding="utf-8")

analysis = Analysis(
    [str(ROOT / "jarvis.py")], pathex=[str(ROOT)], datas=datas, binaries=binaries,
    hiddenimports=hidden,
    excludes=["tkinter", "PyInstaller", "setuptools", "pip", "piper", "piper_tts.train",
              "piper_tts.http_server", "PySide6.QtQml", "PySide6.QtQuick", "sherpa_onnx.cli"])
# Эти файлы есть в любой Windows 10 и 11, и у каждой они свои: чужие только помешают.
# opengl32sw и direct2d нужны играм и 3D, обычным окнам нет. arm и 32bit: другие процессоры
SYSTEM = ("api-ms-win-", "ucrtbase.dll", "dbghelp.dll", "dbgcore.dll")
USELESS = ("opengl32sw.dll", "qdirect2d.dll", "portaudio32bit", "portaudioarm64")
for files in (analysis.binaries, analysis.datas):
    files[:] = [file for file in files if not Path(file[0]).name.lower().startswith(SYSTEM)
                and not any(word in file[0].lower() for word in USELESS)]

exe = EXE(PYZ(analysis.pure), analysis.scripts, exclude_binaries=True, name="MyJarvis",
          console=False, upx=False, icon=str(ROOT / "design" / "icon.ico"),
          version=str(version_file), manifest=str(ROOT / "installer" / "app.manifest"))
COLLECT(exe, analysis.binaries, analysis.datas, name="MyJarvis", upx=False)
