"""Собирает установщик: программа -> проверка, что внутри нет личного -> один файл в dist.

Запуск: двойной щелчок по «Build installer.bat» в папке проекта.
Нужен Inno Setup: https://jrsoftware.org/isdl.php (или его копия в build/inno).
"""
import json
import os
import re
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).parent.parent
BUILD, PROGRAM = ROOT / "build", ROOT / "build" / "program" / "MyJarvis"
sys.path.insert(0, str(ROOT))
import models  # noqa: E402
from about import REPOSITORY, VERSION  # noqa: E402

PACKAGES = ("certifi cffi charset-normalizer comtypes idna mss numpy piper-tts psutil pycaw "
            "PySide6_Essentials requests sherpa-onnx SoundCard sounddevice typing_extensions "
            "urllib3 vosk winrt-runtime pyinstaller").split()
KEYS = re.compile(rb"AIza[0-9A-Za-z_\-]{30,}|\bsk-[A-Za-z0-9_\-]{20,}|\bxai-[A-Za-z0-9]{20,}"
                  rb"|\bgh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}|\bAQ\.[A-Za-z0-9_\-]{30,}"
                  rb"|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----\s+[A-Za-z0-9+/]{40}")
PRIVATE_FILES = re.compile(r"(settings|commands|state|keys|reminders)\w*(\.broken)?\.json$"
                           r"|\.log(\.\d+)?$|\.env$", re.IGNORECASE)
# Большую модель каждый скачивает сам: с ней установщик весил бы 2 ГБ
PRIVATE_FOLDERS = {"myjarvis_admin", "vosk-model-ru-0.42", "updates", "venv"}
PRIVATE_SETTINGS = ("city", "twitch", "youtube", "my_channel", "screenshots", "microphone")


def read(name):
    try:
        return json.loads((ROOT / name).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def strings(data):
    if isinstance(data, dict):
        data = list(data.values())
    if isinstance(data, list):
        return [text for item in data for text in strings(item)]
    return [data] if isinstance(data, str) else []


def private_values():
    """Личное с этого компьютера: что это -> сам текст. Сам текст никуда не выводится."""
    settings = read("settings.json")
    found = [(f"настройка {key}", settings.get(key, "")) for key in PRIVATE_SETTINGS]
    found += [("ключ нейросети", text) for text in strings(read("keys.json"))]
    commands = read("commands.json")
    found += [("своя команда", c.get("phrase", "")) for c in commands if isinstance(c, dict)]
    found += [("имя пользователя", str(Path.home()))]
    return [(what, text) for what, text in found if isinstance(text, str) and len(text) >= 4]


def unpack(program):
    """Код внутри MyJarvis.exe сжат, для проверки его надо распаковать."""
    from PyInstaller.archive.readers import CArchiveReader
    archive = CArchiveReader(str(program))
    code = archive.open_embedded_archive("PYZ.pyz")
    return b"".join([archive.extract(name) for name in archive.toc if name != "PYZ.pyz"]
                    + [code.extract(name, raw=True) or b"" for name in code.toc])


def inspect(paths):
    """Ищет ключи и личное в файлах. Возвращает список «что: где» без самих значений."""
    values = [(what, form) for what, text in private_values()
              for form in {text.encode("utf-8"), text.encode("utf-16-le"),
                           text.replace("\\", "/").encode("utf-8")}]
    problems = []
    for path in paths:
        name = path.relative_to(ROOT)
        inside = path.relative_to(PROGRAM if PROGRAM in path.parents else ROOT).parts
        # Глубже лежат чужие библиотеки
        if PRIVATE_FILES.search(path.name) or PRIVATE_FOLDERS & {
                part.lower() for part in inside[:3]}:
            problems.append(f"личный файл: {name}")
        data = path.read_bytes()
        if path.name == "MyJarvis.exe":
            data += unpack(path)
        if KEYS.search(data):
            problems.append(f"похоже на ключ: {name}")
        # Ник в адресе репозитория открыт всем, он может совпасть с названием канала
        data = data.replace(REPOSITORY.encode(), b"")
        problems += [f"{what}: {name}" for what, form in values if form in data]
    return problems


def sources():
    """Всё, что попадёт в репозиторий: файлы проекта без того, что закрыто в .gitignore."""
    skip = {"venv", "model", "voices", "updates", "__pycache__", "build", "dist", ".git",
            ".claude", ".vscode", ".idea"}
    return [path for path in ROOT.rglob("*") if path.is_file()
            and path.name not in ("window-mockup.png", "Джарвис_как_должен_выглядеть.png")
            and not skip & set(path.relative_to(ROOT).parts)
            and not (path.parent == ROOT and PRIVATE_FILES.search(path.name))]


def collect_licenses():
    place = BUILD / "licenses"
    shutil.rmtree(place, ignore_errors=True)
    place.mkdir(parents=True)
    for package in PACKAGES:
        for file in metadata.files(package) or ():
            if ".dist-info" in str(file) and re.match(r"(licen[sc]e|copying|notice)", file.name,
                                                      re.IGNORECASE):
                source = Path(file.locate())
                if source.is_file():
                    shutil.copy(source, place / f"{package}-{file.name}")
    shutil.copy(place / "requests-LICENSE", place / "Vosk-Apache-2.0.txt")
    shutil.copy(Path(sys.base_prefix) / "LICENSE.txt", place / "Python-LICENSE.txt")


def add_models():
    """Кладёт рядом с программой всё, без чего Джарвис не слышит и не говорит."""
    for item in models.NEEDED:
        if models.missing(item):
            print(f"Нет на диске, скачиваю: {item.title}")
            models.fetch(item, lambda text: None)
        source, target = models.folder(item), PROGRAM / item.place
        shutil.rmtree(target, ignore_errors=True)
        if item.files:
            target.mkdir(parents=True)
            for name in item.files.values():
                shutil.copy(source / name, target / name)
        else:
            shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__"))


def find_inno():
    places = [BUILD / "inno"] + [Path(os.environ[name]) / f"Inno Setup {number}"
                                 for name in ("ProgramFiles(x86)", "ProgramFiles")
                                 for number in (7, 6) if name in os.environ]
    for place in places:
        if (place / "ISCC.exe").exists():
            return place / "ISCC.exe"
    sys.exit("Не нашёл Inno Setup. Скачай его: https://jrsoftware.org/isdl.php")


def check(title, paths):
    problems = inspect(paths)
    print(f"{title}: проверено файлов {len(paths)}, личного найдено {len(problems)}")
    if problems:
        sys.exit("СТОП, установщик не собран:\n  " + "\n  ".join(problems))


def main():
    inno = find_inno()
    check("Исходники", sources())
    if "--only-check" in sys.argv:
        return
    if "--keep-program" not in sys.argv:
        collect_licenses()
        subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN",
                        "--distpath", str(PROGRAM.parent), "--workpath", str(BUILD / "work"),
                        str(ROOT / "installer" / "MyJarvis.spec")], check=True)
    add_models()
    check("Программа", [path for path in PROGRAM.rglob("*") if path.is_file()])
    subprocess.run([inno, "/Qp", f"/DAppVersion={VERSION}",
                    str(ROOT / "installer" / "setup.iss")], check=True)
    result = ROOT / "dist" / f"MyJarvis_Setup_{VERSION}.exe"
    print(f"Готово: {result}, {result.stat().st_size / 1e6:.0f} МБ")


if __name__ == "__main__":
    main()
