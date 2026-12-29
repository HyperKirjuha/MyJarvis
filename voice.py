"""Голос Джарвиса: свободные мужские голоса Piper с лёгким эхом, без интернета.

Текст в звуки речи переводит модуль из пакета piper-tts, а озвучивает sherpa-onnx.
"""
import importlib
import importlib.util
import re
import sys
import threading
import time
import types

import numpy as np
import sherpa_onnx
import sounddevice as sd

import models
import programs
import russian_time as rt

VOICES = {"Дмитрий": "dmitri", "Денис": "denis"}  # название в настройках: папка

# Эхо: (через сколько секунд, насколько громко). Больше чисел, больше «зала»
ECHO = [(0.045, 0.22), (0.09, 0.14), (0.15, 0.08), (0.23, 0.04)]


def folder_of(name):
    return models.where(f"voices/{VOICES[name]}", "model.onnx")


def installed_voices():
    return [name for name in VOICES if (folder_of(name) / "model.onnx").exists()]


def _load_phonemizer():
    """Берёт из piper-tts только перевод букв в звуки.

    Сам пакет целиком требует onnxruntime, которого для новых версий Python
    пока нет, поэтому подключаем одну его часть в обход остального.
    """
    if "piper_tts" not in sys.modules:
        folder = importlib.util.find_spec("piper_tts").submodule_search_locations[0]
        package = types.ModuleType("piper_tts")
        package.__path__ = [folder]
        sys.modules["piper_tts"] = package
    return importlib.import_module("piper_tts.phonemize_espeak").EspeakPhonemizer()


class Player:
    """Проигрывает звук по очереди и держит колонки «разбуженными».

    Мониторы с колонками и USB-колонки без звука засыпают и съедают начало фразы.
    Поэтому поток открывается заранее, ещё на имени, и закрывается через минуту.
    """
    RATE = 22050
    WARM_UP = 0.8     # секунд тишины перед звуком, если колонки спали
    SLEEP = 60        # через сколько секунд тишины отпускать колонки
    WHISPER = 3e-5    # неслышный шум: на полной тишине колонки тоже засыпают

    def __init__(self):
        self.lock = threading.Lock()
        self.sound = np.zeros(0, np.float32)
        self.stream = None
        self.used = 0.0

    def wake(self):
        """Будит колонки заранее, чтобы ответ начался сразу."""
        self.used = time.monotonic()
        if self.stream is not None and self.stream.active:
            return
        self.close()
        self.sound = np.zeros(int(self.WARM_UP * self.RATE), np.float32)
        self.stream = sd.OutputStream(self.RATE, channels=1, dtype="float32",
                                      device=self._device(), callback=self._fill)
        self.stream.start()

    @staticmethod
    def _device():
        """«Переназначение звуковых устройств»: само переходит на выбранные колонки."""
        for api in sd.query_hostapis():
            if api["name"] == "MME":
                return next((i for i in api["devices"]
                             if sd.query_devices(i)["max_output_channels"]), None)
        return None

    def _fill(self, out, frames, when, status):
        with self.lock:
            part, self.sound = self.sound[:frames], self.sound[frames:]
        out[:, 0] = np.random.uniform(-self.WHISPER, self.WHISPER, frames)
        out[:len(part), 0] += part

    def play(self, sound, rate):
        """Ставит звук в очередь. Возвращает, через сколько секунд он доиграет."""
        sound = np.asarray(sound, np.float32)
        if rate != self.RATE:
            places = np.arange(0, len(sound) - 1, rate / self.RATE)
            sound = np.interp(places, np.arange(len(sound)), sound).astype(np.float32)
        self.wake()
        with self.lock:
            self.sound = np.concatenate([self.sound, sound])
            left = len(self.sound) / self.RATE + self.stream.latency
        self.used = time.monotonic() + left
        return left

    def clear(self):
        with self.lock:
            self.sound = np.zeros(0, np.float32)

    def rest(self):
        """Отпускает колонки, если давно молчим."""
        if self.stream is not None and time.monotonic() - self.used > self.SLEEP:
            self.close()

    def close(self):
        stream, self.stream = self.stream, None
        if stream is not None:
            stream.close()


player = Player()


class PiperVoice:
    def __init__(self, name):
        folder = folder_of(name)
        self.phonemizer = _load_phonemizer()
        vits = sherpa_onnx.OfflineTtsVitsModelConfig(
            model=str(folder / "model.onnx"), tokens=str(folder / "tokens.txt"))
        self.tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(vits=vits, num_threads=2)))
        self.make("да")  # первый раз модель думает долго, пусть не при человеке

    def make(self, text, speed=1.0):
        """Текст -> (звук, частота)."""
        sentences = self.phonemizer.phonemize("ru", text)
        config = sherpa_onnx.GenerationConfig()
        config.speed = speed
        config.phoneme_codepoints = [[ord(c) for c in s] for s in sentences if s]
        audio = self.tts.generate(text, config)
        return np.array(audio.samples, dtype=np.float32), audio.sample_rate

    def speak(self, text, volume):
        """Начинает говорить и не ждёт. Возвращает, сколько секунд это займёт."""
        sound, rate = self.make(speakable(text))
        if not len(sound):
            return 0.0
        sound = add_echo(sound, rate) * (volume / 100)
        return player.play(sound, rate)


def chime(volume):
    """Короткое тихое «дзынь»: Джарвис услышал имя."""
    rate = 24000
    at = np.arange(int(0.22 * rate)) / rate
    sound = sum(level * np.sin(2 * np.pi * tone * at)
                for tone, level in ((1318.5, 1), (1975.5, 0.6), (2637, 0.25)))
    fade = np.minimum(at / 0.004, 1) * np.exp(-at * 16)
    player.play(sound * fade * 0.12 * (0.3 + 0.7 * volume / 100), rate)


def ring(volume):
    """Звонок таймера: три раза по две ноты."""
    rate = 22050
    at = np.arange(int(0.32 * rate)) / rate
    fade = np.minimum(at / 0.004, 1) * np.exp(-at * 9)
    notes = [np.sin(2 * np.pi * tone * at) + 0.4 * np.sin(4 * np.pi * tone * at)
             for tone in (880, 1174.7)]
    pause = np.zeros(int(0.18 * rate))
    sound = np.concatenate([part for _ in range(3) for part in (*(n * fade for n in notes), pause)])
    player.play(sound * 0.35 * (0.3 + 0.7 * volume / 100), rate)


def add_echo(sound, rate):
    tail = int((ECHO[-1][0] + 0.05) * rate)
    result = np.concatenate([sound, np.zeros(tail, np.float32)])
    for delay, strength in ECHO:
        start = int(delay * rate)
        result[start:start + len(sound)] += sound * strength
    peak = np.abs(result).max()
    return result * (0.9 / peak) if peak > 0 else result


# --- Как читать вслух числа, время и английские названия ---

FEMININE = re.compile(r"\b(\d+)(?= (минут|секунд|недел))")
_names = {}


def _russian_names():
    """Английские названия программ по-русски, из names.json."""
    if not _names:
        for name, forms in programs.load_nicknames().items():
            if forms:
                _names[name] = forms[0]
    return _names


def speakable(text):
    """«Таймер: 2 минуты» -> «Таймер: две минуты», «Steam» -> «стим»."""
    for name, spoken in sorted(_russian_names().items(), key=lambda pair: -len(pair[0])):
        text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", spoken, text, flags=re.IGNORECASE)
    text = re.sub(r"\b(\d{1,2}):(\d\d)\b",
                  lambda m: rt.clock_words(int(m[1]), int(m[2])), text)
    months = "|".join(rt.MONTHS)
    text = re.sub(rf"\b(\d{{1,2}}) (?={months})",
                  lambda m: rt.ordinal_words(int(m[1])) + " ", text)
    text = re.sub(r"\b(\d{4}) года", lambda m: rt.year_words(int(m[1])) + " года", text)
    text = FEMININE.sub(lambda m: rt.number_words(int(m[1]), feminine=True), text)
    text = re.sub(r"\d+", lambda m: rt.number_words(int(m[0])), text)
    text = re.sub(r"\b[A-Z]\b", lambda m: LETTER_NAMES.get(m[0], m[0]), text)
    return re.sub(r"[A-Za-z]+", lambda m: programs.latin_to_russian(m[0]), text)


LETTER_NAMES = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                        "а бэ цэ дэ е эф гэ аш ай джей ка эль эм эн о пэ ку эр эс тэ у вэ "
                        "дубль-вэ икс игрек зэт".split()))
