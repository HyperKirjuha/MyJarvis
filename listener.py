"""Уши и голос Джарвиса. Работают в отдельном потоке, чтобы окно не зависало."""
import queue
import threading
import time
from pathlib import Path
from types import MappingProxyType

import comtypes
import comtypes.client
import numpy as np
import sounddevice as sd
from PySide6.QtCore import QThread, Signal
from vosk import Model, SetLogLevel

import journal
import models
import replies
import voice
from assistant import STOP_TALKING, Assistant
from echo import RoomCleaner, Speakers
from hearing import RATE, Ear, load_exact

MIC_TIMEOUT = 5  # сколько секунд без звука считать, что микрофон пропал
ECHO_TAIL = 0.45  # столько секунд после своей речи Джарвис ничего не слушает
THROW_TIME = 2.7  # сколько секунд летит монетка, как в hologram.py
LONG_ANSWER = 12  # секунд: дольше не отвечают, это телевизор или чужой разговор
DEAD_SOUND = 30  # столько секунд полной тишины без единого шороха: микрофон завис
DEAD_AGAIN = 300  # если не помогло (микрофон выключен кнопкой), пробуем реже
LATE = 10  # на столько секунд распознавание может отстать от микрофона
REFRESH = 20 * 60  # раз в столько секунд распознавание начинает с чистого листа
RETRY = 3  # через сколько секунд пробовать включить микрофон снова

AUDIO_LOCK = threading.Lock()


def list_microphones():
    """Названия подключённых микрофонов."""
    with AUDIO_LOCK:
        names = [d["name"] for d in _microphones().values()]
    return list(dict.fromkeys(names))


def _microphones():
    """Микрофоны через DirectSound: полные названия и любая частота звука."""
    apis = sd.query_hostapis()
    api = next((a for a in apis if "DirectSound" in a["name"]), apis[0])
    devices = {i: sd.query_devices(i) for i in api["devices"]}
    # Первое устройство DirectSound не микрофон, а «какой выбран в Windows»
    system_default = api["default_input_device"]
    return {i: d for i, d in devices.items()
            if d["max_input_channels"] > 0 and i != system_default}


def voice_name(token):
    """«Microsoft Irina Desktop - Russian» -> «Irina»."""
    name = token.GetDescription().split(" - ")[0]
    short = name.replace("Microsoft", "").replace("Desktop", "").strip()
    return {"Irina": "Ирина", "Pavel": "Павел"}.get(short, short)


class Stuck(Exception):
    """Микрофон не прислал ошибку, но и звука от него нет."""


class Listener(QThread):
    state = Signal(str)           # loading, idle, listening, speaking, error
    problem = Signal(str)         # что случилось, простыми словами
    microphone = Signal(str)      # какой микрофон сейчас слушаем
    level = Signal(float)         # громкость звука, от 0 до 1
    tested = Signal(float, bool, bool)  # проверка: громкость, есть ли голос, нет ли хрипа
    heard = Signal(str, int)      # фраза, обращённая к Джарвису, и уверенность в процентах
    recognizer = Signal(str)      # какая модель сейчас разбирает речь
    understood = Signal(str)      # как Джарвис её понял; пусто, если не понял
    answered = Signal(str)        # что Джарвис ответил
    help_asked = Signal()         # попросили показать список команд
    poll_asked = Signal(object)   # попросили открыть голосование
    timers = Signal(list, bool)   # когда сработают таймеры и включён ли режим игры
    notice = Signal(str)          # напоминание, которое надо показать возле часов
    ready = Signal(list, list)    # названия программ и голосов

    thrown = Signal(str, str)     # монетка или кубик и что выпало
    model_problem = Signal(object, str)  # какой модели нет и почему

    def __init__(self, settings, with_windows=False, again=False):
        super().__init__()
        # Копия только для чтения: ни голос, ни нейросеть настройки не поменяют
        self.settings = MappingProxyType(dict(settings))
        self.with_windows = with_windows
        self.again = again       # сторож запустил нас вместо зависшего слушателя
        self.beat = None         # когда поток последний раз подавал признаки жизни
        self.thread_id = None
        self.dead_limit = DEAD_SOUND
        self.can_show = lambda: False  # видно ли главное окно
        self.new_settings = None
        self.new_commands = None
        self.stopping = False
        self.abandoned = False
        self.testing_until = 0
        self.model = None
        self.big_model = None
        self.big_broken = False  # большая модель на диске есть, но не загрузилась
        self.big_again = False   # попросили скачать её заново
        self.computer = None
        self.loader = None
        self.sounds = queue.Queue()
        self.last_state = None
        self.last_timers = ([], False)
        self.deaf_until = 0      # звук, записанный раньше этого, ухо пропускает

    # --- Вызываются из окна ---

    def test_microphone(self, seconds):
        """Включает проверку микрофона: команды в это время не выполняются."""
        self.testing_until = time.monotonic() + seconds

    def apply_settings(self, settings):
        self.new_settings = MappingProxyType(dict(settings))

    def apply_commands(self, commands):
        self.new_commands = list(commands)

    def knows_word(self, word):
        """Есть ли слово в словаре модели; иначе она никогда его не услышит."""
        return self.model is None or self.model.vosk_model_find_word(word) >= 0

    def stop(self):
        self.stopping = True

    def frozen_for(self):
        """Сколько секунд поток не подаёт признаков жизни. 0, пока он загружается."""
        return time.monotonic() - self.beat if self.beat else 0

    def abandon(self):
        """Поток завис внутри Windows, силой его не остановить: оставляем его в покое."""
        self.abandoned = self.stopping = True

    # --- Работают внутри потока ---

    def renew_hearing(self):
        """Распознавание с чистого листа. Модели остаются в памяти, это быстро."""
        self.ear.tune(self.settings["wake_word"], self.settings["sensitivity"])
        self.ear.talking_back = False
        self.renewed = time.monotonic()

    def set_state(self, state):
        if state != self.last_state:
            self.last_state = state
            self.state.emit(state)

    def run(self):
        self.thread_id = threading.get_ident()
        try:
            comtypes.CoInitialize()
            self.set_state("loading")
            self.get_models()
            SetLogLevel(-1)
            self.model = Model(str(models.folder(models.SMALL)))
            self.ear = Ear(self.model, self.settings["wake_word"],
                           self.settings["sensitivity"], load_exact())
            self.windows_voice = comtypes.client.CreateObject("SAPI.SpVoice")
            self.computer = Speakers()  # слышит, что играет в колонках и наушниках
            self.computer.start()
            self.cleaner = RoomCleaner(self.computer)
            tokens = self.windows_voice.GetVoices("Language=419")
            self.windows_voices = {f"{voice_name(t)} (Windows)": t for t in
                                   (tokens.Item(i) for i in range(tokens.Count))}
            self.voices = voice.installed_voices() + list(self.windows_voices)
            self.piper = {}  # уже загруженные голоса Piper
            self.assistant = Assistant(self.say, self.settings, self.notice.emit,
                                       self.problem.emit, self.help_asked.emit,
                                       lambda: voice.ring(self.settings["volume"]),
                                       self.show_throw, self.poll_asked.emit)
            self.use_voice()
            self.use_model()
            self.ready.emit(sorted(p.name for p in self.assistant.programs),
                            self.voices)
            self.assistant.restore_quiet()  # вдруг в прошлый раз закрылись посреди записи
            if not self.again:
                self.assistant.planned.append(
                    (0, lambda: self.assistant.greet(self.with_windows)))
            journal.write("Слушатель запущен" + (" заново" if self.again else ""))
            while not self.stopping:
                self.beat = time.monotonic()
                try:
                    self.listen()
                except Exception as error:  # раньше на этом Джарвис глох до перезапуска
                    journal.error("Сбой, перезапускаю микрофон и распознавание", error)
                    self.renew_hearing()
                    time.sleep(1)
            if not self.abandoned:
                self.assistant.restore_quiet()
        except models.Stopped:
            pass
        except models.DownloadError as error:
            self.problem.emit("Не хватает файлов Джарвиса")
            self.set_state("error")
            self.model_problem.emit(error.item, str(error))
        except Exception as error:  # поток не должен умирать молча
            journal.error("Слушатель остановился", error)
            self.problem.emit(f"Ошибка: {error}")
            self.set_state("error")
        finally:
            self.beat = None
            if self.computer:
                self.computer.stop()
            if not self.abandoned:  # иначе плеером уже пользуется новый слушатель
                voice.player.close()

    def get_models(self):
        """При первом запуске скачивает всё, без чего Джарвис не слышит и не говорит."""
        for item in models.NEEDED:
            if models.missing(item):
                models.fetch(item, lambda text: self.problem.emit(
                    f"Первый запуск, скачиваю. {text[0].upper()}{text[1:]}"),
                    lambda: self.stopping)
                self.problem.emit("Загружаюсь…")

    def use_model(self):
        """Большая модель грузится долго, поэтому пока слушает маленькая."""
        wanted = self.settings["model"] == "big"
        if not wanted:
            self.big_model = self.ear.big = None  # освобождаем память
            self.recognizer.emit("быстрая модель")
        elif self.ear.big:
            self.recognizer.emit("точная модель")
        else:
            if not models.missing(models.BIG):
                self.recognizer.emit("точная загружается…")
            if not (self.loader and self.loader.is_alive()):
                self.loader = threading.Thread(target=self.load_big, daemon=True)
                self.loader.start()

    def load_big(self):
        """Загружает большую модель, а если её нет, сначала скачивает."""
        try:
            if self.big_again or models.missing(models.BIG):
                self.big_again = False
                models.fetch(models.BIG, self.recognizer.emit,
                             lambda: self.stopping or self.settings["model"] != "big")
                self.recognizer.emit("точная загружается…")
            self.big_model = Model(str(models.folder(models.BIG)))
            self.big_broken = False
        except models.Stopped:
            pass
        except models.DownloadError as error:
            self.recognizer.emit("точной нет, работает быстрая")
            self.model_problem.emit(models.BIG, f"{error}")
        except Exception as error:  # Vosk не говорит, что именно не так
            journal.error("Большая модель не загрузилась", error)
            self.big_broken = True
            self.recognizer.emit("точная не загрузилась, работает быстрая")
            self.model_problem.emit(models.BIG, "Большая модель повреждена или не хватило памяти")

    def use_voice(self):
        name = self.settings["voice"]
        if name not in self.voices:
            name = self.voices[0] if self.voices else ""
        self.speaker = None
        if name in voice.VOICES:
            try:
                if name not in self.piper:
                    self.piper[name] = voice.PiperVoice(name)
                self.speaker = self.piper[name]
            except Exception as error:  # тогда говорим голосом Windows
                self.problem.emit(f"Голос {name} не загрузился: {error}")
        token = self.windows_voices.get(name) or next(iter(self.windows_voices.values()), None)
        if token is not None:
            self.windows_voice.Voice = token
        self.windows_voice.Volume = self.settings["volume"]

    def say(self, answer):
        """Говорит и заодно слушает, не перебили ли. Возвращает False, если перебили."""
        answer = replies.dress(answer, self.settings["character"])
        self.understood.emit(self.assistant.understood)
        self.answered.emit(answer)
        self.set_state("speaking")
        self.ear.forget()
        self.ear.answering = False
        self.ear.talking_back = True
        finished = True
        try:
            if self.speaker:
                until = time.monotonic() + self.speaker.speak(answer, self.settings["volume"])
                finished = self.wait_speech(lambda: time.monotonic() < until + 0.15)
            else:
                self.windows_voice.Speak(voice.speakable(answer), 1)  # 1 = не ждать конца
                finished = self.wait_speech(
                    lambda: not self.windows_voice.WaitUntilDone(0))
        except (sd.PortAudioError, OSError) as error:
            self.problem.emit(f"Не получилось сказать вслух: {error}")
        # Конец своей речи ещё летит до микрофона и ждёт в очереди: его не слушаем
        self.deaf_until = time.monotonic() + ECHO_TAIL
        self.ear.talking_back = False
        self.ear.forget()
        return finished

    def wait_speech(self, speaking):
        """Ждёт конца речи. Из всех команд в это время действует только «замолчи»."""
        checked = 0.0
        while speaking() and not self.stopping:
            self.beat = time.monotonic()
            try:
                phrase, _ = self.hear_sound(0.1)
            except queue.Empty:
                continue
            ear, texts = self.ear, []
            if phrase:
                texts, checked = phrase.texts if phrase.named else [], 0.0
            elif ear.name_heard and (ear.silence > 0.2 or ear.spoken > checked + 0.3):
                checked = ear.spoken
                texts = [ear.after_name(), ear.rough_command()]
            if any(STOP_TALKING.match(text) for text in texts):
                self.be_quiet()
                return False
        return True

    def be_quiet(self):
        voice.player.clear()
        if not self.speaker:
            self.windows_voice.Speak("", 3)  # 3 = выбросить всё недосказанное

    def hear_sound(self, timeout):
        """Берёт кусочек звука, убирает из него эхо колонок и отдаёт уху."""
        sound, position, recorded = self.sounds.get(timeout=timeout)
        self.beat = time.monotonic()
        self.watch_sound(sound, recorded)
        near = np.frombuffer(sound, np.int16).astype(np.float32) / 32768
        cleaned = self.cleaner.clean(near, position)
        if recorded < self.deaf_until:
            return None, 0.0
        return self.ear.feed(*cleaned)

    def watch_sound(self, sound, recorded):
        """Живой микрофон всегда хоть немного шуршит, а зависший шлёт одно и то же."""
        now = time.monotonic()
        if sound.count(sound[:2]) < len(sound) // 2:
            self.alive, self.dead_limit = now, DEAD_SOUND
        elif now - self.alive > self.dead_limit:
            self.dead_limit = DEAD_AGAIN
            raise Stuck("микрофон шлёт пустой звук")
        if now - recorded > LATE:
            waiting = self.sounds.qsize()
            while not self.sounds.empty():
                self.sounds.get_nowait()
            journal.write(f"Распознавание отстало на {now - recorded:.0f} с, "
                          f"пропускаю {waiting} кусочков звука")
            self.renew_hearing()

    def forget_sound(self):
        while not self.sounds.empty():
            self.sounds.get_nowait()
        self.cleaner = RoomCleaner(self.computer)
        self.ear.forget()

    def open_microphone(self):
        time_now = time.monotonic

        def on_sound(data, frames, time, status):
            if not self.abandoned:
                self.sounds.put((bytes(data), self.computer.position, time_now()))

        with AUDIO_LOCK:
            wanted = self.settings["microphone"]
            devices = _microphones()
            device = next((i for i, d in devices.items() if d["name"] == wanted), None)
            name = devices[device]["name"] if device is not None else \
                sd.query_devices(kind="input")["name"]
            # Windows обрезает длинные названия; берём полное, если оно есть
            name = next((d["name"] for d in devices.values()
                         if d["name"].startswith(name)), name)
            stream = sd.RawInputStream(samplerate=RATE, blocksize=RATE // 5, device=device,
                                       dtype="int16", channels=1, callback=on_sound)
        self.problem.emit("" if device is not None or not wanted else
                          "Выбранный микрофон не найден, слушаю основной")
        self.microphone.emit(name)
        return stream

    def listen(self):
        """Слушает один микрофон, пока он работает и настройки не поменялись."""
        self.forget_sound()
        self.alive = self.renewed = time.monotonic()
        try:
            with self.open_microphone():
                self.listen_loop()
        except (sd.PortAudioError, ValueError, queue.Empty, Stuck) as error:
            journal.error("Микрофон молчит, перезапускаю его и распознавание"
                          if isinstance(error, (queue.Empty, Stuck)) else
                          "Микрофон не открылся, пробую ещё раз", error)
            self.renew_hearing()
            self.set_state("error")
            self.problem.emit("Микрофон не отвечает. Проверь, что он подключён")
            self.level.emit(0.0)
            for tick in range(RETRY * 5):
                if self.stopping or self.new_settings is not None:
                    break
                self.beat = time.monotonic()
                time.sleep(0.2)
                if tick % 5 == 0:
                    self.assistant.tick()  # напоминания нужны и без микрофона
                    self.show_timers()
            self.take_settings()
            with AUDIO_LOCK:  # перечитываем список устройств
                voice.player.close()
                sd._terminate()
                sd._initialize()

    def take_settings(self):
        """Применяет новые настройки и команды. True, если сменился микрофон."""
        if self.new_commands is not None:
            self.assistant.commands, self.new_commands = self.new_commands, None
        if self.new_settings is None:
            return False
        old, self.settings = self.settings, self.new_settings
        self.new_settings = None
        self.assistant.settings = self.settings
        self.use_voice()
        self.ear.tune(self.settings["wake_word"], self.settings["sensitivity"])
        self.use_model()
        return old["microphone"] != self.settings["microphone"]

    def listen_loop(self):
        ticks, testing = 0, False
        while not self.stopping and not self.take_settings():
            self.assistant.check_answers()
            if self.big_model and self.settings["model"] == "big" and not self.ear.big:
                self.ear.big = self.big_model
                self.use_model()
            self.ear.answering = self.assistant.is_listening()
            named = self.ear.name_heard
            phrase, level = self.hear_sound(MIC_TIMEOUT)
            self.level.emit(level)
            if time.monotonic() < self.testing_until:
                self.tested.emit(level, self.ear.voice_now, self.ear.overload)
                testing = True
                continue
            if testing:  # сказанное для проверки командой не считается
                testing = False
                self.ear.forget()
                continue
            if self.ear.name_heard and not named:
                self.greet()
            if self.ear.talking and self.ear.spoken < LONG_ANSWER:
                self.assistant.keep_waiting()
            if phrase:
                # Разговоры, не обращённые к Джарвису, в окно не попадают
                self.assistant.hear_phrase(phrase, lambda text: self.heard.emit(
                    text, self.assistant.confidence))
            self.set_state("listening" if self.ear.name_heard or self.assistant.is_listening()
                           else "idle")
            ticks += 1
            if time.monotonic() - self.renewed > REFRESH and not self.ear.talking \
                    and not self.assistant.is_listening():
                self.renew_hearing()
            if ticks % 5 == 0:
                self.assistant.tick()
                voice.player.rest()
            self.show_timers()

    def greet(self):
        """Услышал имя: будит колонки и тихо звякает."""
        try:
            voice.player.wake()
            if self.settings["chime"]:
                voice.chime(self.settings["volume"])
        except (sd.PortAudioError, OSError):
            pass  # без звука команды всё равно работают

    def show_throw(self, kind, result):
        """Показывает бросок, если окно открыто. Возвращает, сколько он длится."""
        if not self.can_show():
            return 0
        self.thrown.emit(kind, str(result))
        return THROW_TIME

    def show_timers(self):
        """Сообщает окошку таймера, что изменилось."""
        now = ([item["when"] for item in self.assistant.schedule.items
                if item["kind"] == "timer"], self.assistant.game_mode)
        if now != self.last_timers:
            self.last_timers = now
            self.timers.emit(*now)
