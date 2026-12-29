"""Модели речи и голоса: где лежат, откуда скачать, как взять с диска.

У установленной программы всё нужное лежит рядом с ней, скачивается только большая
модель. Если сайт не отвечает, пробуем следующий источник. Оборванная загрузка
продолжается с того же места, а недокачанная модель никогда не попадает на своё место.
"""
import errno
import hashlib
import re
import shutil
import tarfile
import time
import zipfile
from collections import namedtuple
from pathlib import Path
from urllib.parse import urlsplit

import requests

import journal
import storage
from storage import FOLDER

SHERPA = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
VOSK = "https://alphacephei.com/vosk/models/"
FACE = "https://huggingface.co/"
TIMEOUT = (10, 30)
TRIES = 2            # столько неудач подряд, и переходим к следующему источнику
MOVING = 1 << 20     # скачали за попытку хотя бы столько: источник живой, неудача не в счёт

# addresses: откуда, по порядку; place: куда; check: файл, по которому видно, что всё
# на месте; files: какие файлы взять из архива и как назвать (None = весь архив);
# space: сколько гигабайт нужно на диске, пока идёт распаковка; sha256: отпечаток файла,
# чтобы копия с чужого адреса не могла отличаться от настоящей
Item = namedtuple("Item", "title addresses place check files space sha256", defaults=("",))


def _voice(name):
    return Item(f"голос {name}", [f"{SHERPA}tts-models/vits-piper-ru_RU-{name}-medium.tar.bz2"],
                f"voices/{name}", "model.onnx",
                {f"ru_RU-{name}-medium.onnx": "model.onnx", "tokens.txt": "tokens.txt",
                 "MODEL_CARD": "MODEL_CARD"}, 0.3)


SMALL = Item("модель речи", [VOSK + "vosk-model-small-ru-0.22.zip",
                             FACE + "rhasspy/vosk-models/resolve/main/ru/"
                                    "vosk-model-small-ru-0.22.zip"],
             "model/vosk-model-small-ru-0.22", "am/final.mdl", None, 0.3,
             "961d5ff98a17f4aa6de69864d0aa71fa5bac682301d2b5d17a3f24c5c99a46d4")
NOISE = Item("фильтр шума", [SHERPA + "asr-models/silero_vad.onnx"], "model/vad",
             "silero_vad.onnx", None, 0.1)
EXACT = Item("точный слушатель", [SHERPA + "asr-models/sherpa-onnx-nemo-ctc-giga-am-v3-russian-"
                                  "2025-12-16.tar.bz2"], "model/gigaam", "model.int8.onnx",
             {"model.int8.onnx": "model.int8.onnx", "tokens.txt": "tokens.txt",
              "LICENSE": "LICENSE"}, 0.8)
NEEDED = [SMALL, NOISE, EXACT, _voice("dmitri"), _voice("denis")]
BIG = Item("большая модель", [VOSK + "vosk-model-ru-0.42.zip",
                              FACE + "super-boy/vosk-models/resolve/main/vosk-model-ru-0.42.zip",
                              FACE + "datasets/nadaraun/vosk-models/resolve/main/"
                                     "vosk-model-ru-0.42.zip"],
           "model/vosk-model-ru-0.42", "am/final.mdl", None, 5,
           "00eb9e5ed8230492da1acf702cd3548e1282256a5fdde8f188253e77217e9429")
# Эти части большой модели почти не улучшают слух, но занимают 4 ГБ памяти.
# Без них Vosk обходится, поэтому из архива их не достаём
HEAVY = ("rescore", "rnnlm")
# По этому файлу внутри видно, какая это модель; выбрать вручную можно только эти две
GRAPH = {SMALL.place: "graph/HCLr.fst", BIG.place: "graph/HCLG.fst"}


class DownloadError(Exception):
    """Скачать не вышло. Текст можно показать человеку."""

    def __init__(self, text, item=None):
        super().__init__(text)
        self.item = item


class Stopped(Exception):
    """Джарвиса выключили во время загрузки."""


def where(place, check):
    """Папка модели: рядом с программой, а если там нет, то среди скачанного."""
    if (storage.PROGRAM / place / check).exists():
        return storage.PROGRAM / place
    return FOLDER / place


def folder(item):
    return where(item.place, item.check)


def missing(item):
    return not (folder(item) / item.check).exists()


def by_hand(item):
    """Можно ли указать эту модель вручную."""
    return item is not None and item.place in GRAPH


def drop_duplicates():
    """Версия 1.0 скачивала то, что теперь лежит рядом с программой. Второй раз не нужно."""
    if not storage.INSTALLED:
        return
    for item in NEEDED:
        if (storage.PROGRAM / item.place / item.check).exists():
            shutil.rmtree(FOLDER / item.place, ignore_errors=True)
            _archive(item).unlink(missing_ok=True)


# --- Загрузка ---

def fetch(item, progress, stopping=lambda: False):
    """Скачивает и раскладывает. progress получает текст вроде «большая модель: 34%»."""
    archive = _archive(item)
    try:
        archive.parent.mkdir(parents=True, exist_ok=True)
        _need_space(item)
        _download(item, archive, progress, stopping)
        progress(f"{item.title}: распаковываю…")
        _unpack(item, archive, FOLDER / item.place)
        archive.unlink(missing_ok=True)
    except (OSError, EOFError, tarfile.TarError, zipfile.BadZipFile) as error:
        if isinstance(error, (EOFError, tarfile.TarError, zipfile.BadZipFile)):
            archive.unlink(missing_ok=True)  # файл испорчен, в следующий раз скачаем заново
        raise DownloadError(f"{item.title}: не получилось сохранить. {error}", item) from error


def _archive(item):
    return (FOLDER / item.place).parent / (item.addresses[0].rsplit("/", 1)[1] + ".part")


def _need_space(item):
    free = shutil.disk_usage((FOLDER / item.place).parent).free / 1e9
    if free < item.space:
        raise DownloadError(f"{item.title}: мало места на диске, нужно {item.space:g} ГБ, "
                            f"а свободно {free:.1f}", item)


def _download(item, archive, progress, stopping):
    reasons = []
    for number, address in enumerate(item.addresses):
        site = urlsplit(address).hostname
        if number:
            progress(f"{item.title}: пробую запасной источник {site}…")
        failures = 0
        while failures < TRIES:
            before = archive.stat().st_size if archive.exists() else 0
            try:
                _take(item, address, archive, progress, stopping)
            except requests.RequestException as error:
                reason = explain(error)
                journal.write(f"Загрузка, {item.title}, {site}: {reason}")
                after = archive.stat().st_size if archive.exists() else 0
                failures = 1 if after - before >= MOVING else failures + 1
                if getattr(error.response, "status_code", 0) in (401, 403, 404, 410, 451):
                    failures = TRIES  # повторять бесполезно
                if failures < TRIES:
                    _pause(2, stopping)
                continue
            if _genuine(item, archive, progress):
                return
            archive.unlink(missing_ok=True)
            reason = "файл пришёл испорченным"
            journal.write(f"Загрузка, {item.title}, {site}: {reason}")
            break
        reasons.append(f"{site}: {reason}")
    unique = list(dict.fromkeys(reasons))
    raise DownloadError(f"{item.title} не скачалась.\n" + "\n".join(unique), item)


def _pause(seconds, stopping):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if stopping():
            raise Stopped
        time.sleep(0.1)


def _take(item, address, archive, progress, stopping):
    """Одна попытка скачать или докачать файл."""
    have = archive.stat().st_size if archive.exists() else 0
    with requests.get(address, stream=True, timeout=TIMEOUT,
                      headers={"Range": f"bytes={have}-"} if have else {}) as reply:
        if reply.status_code == 416:  # скачано уже всё
            return
        reply.raise_for_status()
        if reply.status_code != 206:
            have = 0  # сайт не умеет продолжать, начинаем сначала
        total = have + int(reply.headers.get("Content-Length", 0))
        shown = -1
        with open(archive, "ab" if have else "wb") as file:
            for piece in reply.iter_content(1 << 18):
                if stopping():
                    raise Stopped
                file.write(piece)
                have += len(piece)
                percent = int(100 * have / total) if total else 0
                if percent != shown:
                    shown = percent
                    progress(f"{item.title}: {percent}% из {total / 1e6:.0f} МБ")
        if have < total:
            raise requests.ConnectionError("Соединение оборвалось раньше времени")


def _genuine(item, archive, progress):
    """Сверяет отпечаток файла, если он известен."""
    if not item.sha256:
        return True
    progress(f"{item.title}: проверяю файл…")
    with open(archive, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest() == item.sha256


def explain(error):
    """Настоящая причина ошибки: простыми словами и с кодом."""
    reply = getattr(error, "response", None)
    if reply is not None:
        words = {401: "сайт просит вход", 403: "сайт запретил доступ", 404: "файла там больше нет",
                 429: "слишком много скачиваний, сайт просит подождать",
                 451: "закрыто по требованию закона"}
        text = words.get(reply.status_code, "сайт сломался, попробуй позже"
                         if reply.status_code >= 500 else "сайт отказал")
        return f"{text} (код {reply.status_code} {reply.reason or ''}".rstrip() + ")"
    code = _system_code(error)
    kind = type(error).__name__
    if isinstance(error, requests.exceptions.ProxyError):
        text = "не пускает прокси"
    elif isinstance(error, requests.exceptions.SSLError):
        text = "не удалось установить защищённое соединение"
    elif isinstance(error, requests.exceptions.ConnectTimeout):
        text = "сайт не отвечает"
    elif isinstance(error, requests.exceptions.Timeout) or "timed out" in str(error).lower():
        text = "сайт перестал присылать данные"
    elif code in (11001, 11002, 11003, 11004):
        text = "адрес сайта не находится, проверь интернет или DNS"
    elif code in (10054, 10053, errno.ECONNRESET):
        text = "соединение разорвано, сайт могут блокировать"
    elif code in (10061, errno.ECONNREFUSED):
        text = "сайт не принимает соединение"
    elif code in (10051, 10065):
        text = "нет пути к сайту, проверь интернет"
    elif re.search("IncompleteRead|closed connection|RemoteDisconnected|оборвалось", str(error)):
        text = "сайт оборвал соединение, его могут блокировать"
    else:
        text = "соединение не удалось"
    return f"{text} ({kind}{f', код {code}' if code else ''})"


def _system_code(error):
    """Номер ошибки Windows прячется глубоко внутри ошибок библиотеки."""
    queue, seen = [error], set()
    while queue:
        problem = queue.pop(0)
        if not isinstance(problem, BaseException) or id(problem) in seen:
            continue
        seen.add(id(problem))
        code = getattr(problem, "winerror", None) or getattr(problem, "errno", None)
        if isinstance(code, int):
            return code
        queue += [getattr(problem, "reason", None), problem.__cause__, problem.__context__,
                  *problem.args]
    return None


# --- Раскладываем по местам ---

def _unpack(item, archive, place):
    if item.addresses[0].endswith(".onnx"):
        place.mkdir(exist_ok=True)
        archive.replace(place / item.check)
        return
    draft = place.with_name(place.name + ".new")
    shutil.rmtree(draft, ignore_errors=True)
    if item.addresses[0].endswith(".zip"):
        with zipfile.ZipFile(archive) as packed:
            packed.extractall(draft, [
                name for name in packed.namelist()
                if not (item is BIG and name.split("/")[1:2] and name.split("/")[1] in HEAVY)])
    else:
        with tarfile.open(archive) as packed:
            packed.extractall(draft, filter="data")
    inside = [path for path in draft.iterdir()]
    root = inside[0] if len(inside) == 1 and inside[0].is_dir() else draft
    if item.files:
        place.mkdir(exist_ok=True)
        # Главный файл переносим последним: по нему видно, что всё готово
        for name, new_name in sorted(item.files.items(), key=lambda f: f[1] == item.check):
            if (root / name).exists():
                (root / name).replace(place / new_name)
        shutil.rmtree(draft, ignore_errors=True)
    else:
        _settle(root, place, draft)
    if not (place / item.check).exists():
        archive.unlink(missing_ok=True)
        raise DownloadError(f"{item.title}: в архиве не оказалось нужного файла", item)


def _settle(root, place, draft):
    if place.exists():
        shutil.rmtree(place)  # остатки прошлой неудачной попытки
    root.rename(place)
    shutil.rmtree(draft, ignore_errors=True)


def adopt(item, chosen, progress, stopping=lambda: False):
    """Берёт модель, которую человек скачал сам: папку или zip. Сам оригинал не трогает."""
    chosen = Path(chosen)
    place = FOLDER / item.place
    draft = place.with_name(place.name + ".new")
    try:
        place.parent.mkdir(parents=True, exist_ok=True)
        if chosen.is_dir():
            files = {path.relative_to(chosen).as_posix(): path
                     for path in chosen.rglob("*") if path.is_file()}
            _copy_in(item, files, lambda path: path.stat().st_size, lambda path: open(path, "rb"),
                     draft, progress, stopping)
        elif zipfile.is_zipfile(chosen):
            with zipfile.ZipFile(chosen) as packed:
                files = {info.filename: info for info in packed.infolist() if not info.is_dir()}
                _copy_in(item, files, lambda info: info.file_size, packed.open,
                         draft, progress, stopping)
        else:
            raise DownloadError("Это не похоже на целый zip-архив. Скачай его ещё раз, а если "
                                "архив другого вида, распакуй его и выбери папку", item)
        _settle(draft, place, draft)
    except (OSError, EOFError, RuntimeError, zipfile.BadZipFile) as error:
        raise DownloadError(f"Не получилось взять модель. {error}", item) from error
    finally:
        shutil.rmtree(draft, ignore_errors=True)


def _copy_in(item, files, size, opener, draft, progress, stopping):
    """Находит внутри нужную модель, где бы она ни лежала, и копирует её в draft."""
    graph = GRAPH[item.place]
    roots = [name[:-len(graph)] for name in files
             if name.endswith(graph) and name[:-len(graph)][-1:] in ("", "/")
             and name[:-len(graph)] + item.check in files]
    if not roots:
        other = GRAPH[BIG.place if item is SMALL else SMALL.place]
        if any(name.endswith(other) for name in files):
            wrong = "большая" if item is SMALL else "маленькая"
            raise DownloadError(f"Это {wrong} модель, а нужна другая: "
                                f"{Path(item.place).name}", item)
        raise DownloadError(f"Здесь нет модели Vosk. Нужна {Path(item.place).name}: папка, "
                            "внутри которой лежат am, conf и graph", item)
    root = min(roots, key=len)
    if item is BIG and root + "graph/words.txt" in files:
        with opener(files[root + "graph/words.txt"]) as words:
            if "\nджарвис ".encode() not in words.read():
                raise DownloadError("Эта модель не знает слова «джарвис». Нужна русская: "
                                    f"{Path(item.place).name}", item)
    wanted = {name[len(root):]: file for name, file in files.items() if name.startswith(root)
              and name[len(root):].split("/")[0] not in (*HEAVY, "__pycache__")}
    total, done = sum(size(file) for file in wanted.values()) or 1, 0
    free = shutil.disk_usage(draft.parent).free
    if free < total * 1.05:
        raise DownloadError(f"Мало места на диске: нужно {total / 1e9:.1f} ГБ, "
                            f"а свободно {free / 1e9:.1f}", item)
    shutil.rmtree(draft, ignore_errors=True)
    for name, file in wanted.items():
        target = draft / name
        if not target.resolve().is_relative_to(draft.resolve()):
            raise DownloadError("В архиве неправильные имена файлов, брать его нельзя", item)
        target.parent.mkdir(parents=True, exist_ok=True)
        with opener(file) as source, open(target, "wb") as copy:
            while piece := source.read(1 << 22):
                if stopping():
                    raise Stopped
                copy.write(piece)
                done += len(piece)
                progress(f"{item.title}: копирую, {int(100 * done / total)}%")
