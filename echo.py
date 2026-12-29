"""Эхоподавление: вычитает из микрофона звук, который играет сам компьютер.

Computer слушает то же, что идёт в колонки. EchoCanceller подбирает, как этот
звук меняется по пути до микрофона, и вычитает его. Голос человека остаётся.
Ничего не записывается: звук живёт в памяти пару секунд.
"""
import ctypes
import threading
import time
import warnings

import numpy as np
from comtypes import CLSCTX_ALL
from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

RATE = 16000
BLOCK = 512          # звук обрабатывается кусочками по 0,03 секунды
PARTS = 14           # сколько таких кусочков длится эхо в комнате: 0,45 секунды
LATE = 0.03          # запас на то, что звук колонок приходит неровно, секунд
CHECK = 60           # раз в столько кусочков сверять часы колонок и микрофона
KEEP = 3             # сколько секунд звука колонок помнить
SILENT = 1e-4        # тише этого колонки молчат


class Computer(threading.Thread):
    """Постоянно слушает звук, который компьютер отправляет в одни из колонок."""

    def __init__(self, speaker_id):
        super().__init__(daemon=True)
        self.speaker_id = speaker_id
        self.lock = threading.Lock()
        self.sound = np.zeros(KEEP * RATE, np.float32)
        self.position = 0      # сколько звука пришло всего
        self.stopping = False
        self.working = False

    def stop(self):
        self.stopping = True

    def run(self):
        import soundcard
        ctypes.windll.ole32.CoInitializeEx(None, 0)
        warnings.simplefilter("ignore", soundcard.SoundcardRuntimeWarning)
        try:
            source = soundcard.get_microphone(self.speaker_id, include_loopback=True)
            with source.recorder(RATE, channels=1, blocksize=RATE // 50) as recorder:
                self.working = True
                while not self.stopping:
                    self.add(recorder.record(numframes=RATE // 50)[:, 0])
        except Exception:  # колонки отключили; Speakers заметит и попробует снова
            pass
        self.working = False

    def add(self, sound):
        with self.lock:
            self.sound = np.concatenate([self.sound, sound.astype(np.float32)])[-KEEP * RATE:]
            self.position += len(sound)

    def piece(self, start, length):
        """Кусочек по номеру отсчёта. None, если его уже или ещё нет."""
        with self.lock:
            begin = len(self.sound) - (self.position - start)
            if begin < 0 or begin + length > len(self.sound):
                return None
            return self.sound[begin:begin + length].copy()


class Speakers(threading.Thread):
    """Все колонки и наушники сразу.

    Звонок часто идёт не туда, куда музыка: в Windows для связи выбирается своё
    устройство, а Discord и Zoom позволяют указать любое.
    """
    REFRESH = 4   # раз в столько секунд искать новые устройства
    LOOK = 0.2    # раз в столько секунд проверять, не заиграло ли какое-нибудь
    IDLE = 30     # столько секунд тишины, и устройство больше не слушаем

    def __init__(self):
        super().__init__(daemon=True)
        self.all = {}      # номер устройства в Windows: Computer
        self.stopping = False

    @property
    def position(self):
        """Сколько звука пришло с каждого устройства. Запоминается вместе с микрофоном."""
        return {name: computer.position for name, computer in list(self.all.items())}

    @property
    def working(self):
        return any(computer.working for computer in list(self.all.values()))

    def stop(self):
        self.stopping = True
        for computer in list(self.all.values()):
            computer.stop()

    def run(self):
        ctypes.windll.ole32.CoInitializeEx(None, 0)
        meters, looked, played = {}, 0.0, {}
        while not self.stopping:
            now = time.monotonic()
            try:
                if now - looked > self.REFRESH:
                    looked = now
                    meters = self._meters()
                for name, meter in meters.items():
                    if meter.GetPeakValue() > 0:
                        played[name] = now
            except Exception:  # Windows как раз меняет устройства
                looked = 0.0
            wanted = {name for name in meters if now - played.get(name, -1e9) < self.IDLE}
            current = {n: c for n, c in self.all.items() if n in wanted and c.is_alive()}
            for name in wanted - set(current):
                current[name] = Computer(name)
                current[name].start()
            for name in set(self.all) - set(current):
                self.all[name].stop()
            self.all = current
            time.sleep(self.LOOK)

    @staticmethod
    def _meters():
        """Измерители громкости всех включённых колонок и наушников."""
        enumerator = AudioUtilities.GetDeviceEnumerator()
        found = enumerator.EnumAudioEndpoints(0, 1)  # вывод звука, включённые
        devices = [found.Item(i) for i in range(found.GetCount())]
        return {device.GetId(): device.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None)
                .QueryInterface(IAudioMeterInformation) for device in devices}


class EchoCanceller:
    """Фильтр Калмана в частотах: сам подстраивается и не портит голос человека."""

    def __init__(self):
        bins = BLOCK + 1
        self.far = np.zeros((PARTS, bins), np.complex64)     # звук колонок
        self.path = np.zeros((PARTS, bins), np.complex64)    # как он меняется по пути
        self.doubt = np.full((PARTS, bins), 1.0, np.float32)  # насколько в этом не уверены
        self.last_far = np.zeros(BLOCK, np.float32)
        self.noise = np.full(bins, 1e-3, np.float32)
        self.window = np.sqrt(np.hanning(2 * BLOCK + 1)[:-1]).astype(np.float32)
        self.last_error = np.zeros(BLOCK, np.float32)
        self.last_echo = np.zeros(BLOCK, np.float32)
        self.tail = np.zeros(BLOCK, np.float32)

    def block(self, near, far):
        """Возвращает (звук без эха, он же с добитыми остатками эха)."""
        self.far = np.roll(self.far, 1, axis=0)
        self.far[0] = np.fft.rfft(np.concatenate([self.last_far, far]))
        self.last_far = far
        echo = np.fft.irfft((self.far * self.path).sum(0))[BLOCK:].astype(np.float32)
        error = near - echo

        spectrum = np.fft.rfft(np.concatenate([np.zeros(BLOCK, np.float32), error]))
        power = np.abs(self.far) ** 2
        self.noise = 0.8 * self.noise + 0.2 * np.abs(spectrum) ** 2
        total = 0.5 * (power * self.doubt).sum(0) + self.noise + 1e-6
        step = self.doubt * self.far.conj() / total
        change = np.fft.irfft(step * spectrum, axis=1)
        change[:, BLOCK:] = 0
        self.path = 0.999 * self.path + np.fft.rfft(change, axis=1)
        shrink = 1 - 0.5 * np.clip(self.doubt * power / total, 0, 1)
        self.doubt = shrink * self.doubt + 6e-3 * np.abs(self.path) ** 2 + 1e-7
        return error, self.polish(error, echo)

    def response(self):
        """Подобранный путь звука, как отклик комнаты на щелчок."""
        return np.fft.irfft(self.path, axis=1)[:, :BLOCK].ravel()

    def polish(self, error, echo):
        """Приглушает частоты, где кроме остатков эха почти ничего нет."""
        both = np.fft.rfft(self.window * np.concatenate([self.last_error, error]))
        rest = np.fft.rfft(self.window * np.concatenate([self.last_echo, echo]))
        self.last_error, self.last_echo = error, echo
        power = np.abs(both) ** 2
        gain = np.clip(1 - 1.5 * np.abs(rest) ** 2 / (power + 1e-9), 0.05, 1)
        sound = np.fft.irfft(both * gain).astype(np.float32) * self.window
        result = sound[:BLOCK] + self.tail
        self.tail = sound[BLOCK:]
        return result


def shift_between(old, new):
    """На сколько отсчётов (с долями) сдвинулся отклик комнаты. None, если неясно."""
    size = 2 * len(old)
    cross = np.fft.rfft(new, size) * np.fft.rfft(old, size).conj()
    fine = 16  # точность: доля отсчёта
    match = np.fft.irfft(cross, size * fine)
    near = 8 * fine
    match = np.concatenate([match[-near:], match[:near + 1]])
    best = int(match.argmax())
    power = np.sqrt((old ** 2).sum() * (new ** 2).sum()) / fine
    if power < 1e-9 or match[best] < 0.5 * power or best in (0, 2 * near):
        return None
    return (best - near) / fine


class RoomCleaner:
    """Убирает эхо всех колонок по очереди. Молчащие почти не тратят процессор."""

    def __init__(self, speakers):
        self.speakers = speakers
        self.cleaners = {}
        self.waiting = np.zeros(0, np.float32)

    def clean(self, near, positions):
        """То же, что Cleaner.clean, но positions: сколько пришло с каждых колонок."""
        self.waiting = np.concatenate([self.waiting, near])
        size = len(self.waiting) // BLOCK * BLOCK
        sound, self.waiting = self.waiting[:size], self.waiting[size:]
        soft, played = sound, np.zeros(size, np.float32)
        for name, computer in list(self.speakers.all.items()):
            if name not in positions or not size:
                continue
            cleaner = self.cleaners.get(name)
            if cleaner is None or cleaner.computer is not computer:
                cleaner = self.cleaners[name] = Cleaner(computer)
            sound, softer, far = cleaner.clean(sound, positions[name] - len(self.waiting))
            played = played + far
            if cleaner.quiet <= PARTS:
                soft = softer if np.dot(softer, softer) < np.dot(soft, soft) else soft
        return sound, soft, played


class Cleaner:
    """Убирает из микрофона эхо одних колонок."""

    def __init__(self, computer):
        self.computer = computer
        self.canceller = EchoCanceller()
        self.waiting = np.zeros(0, np.float32)
        self.start = None      # какому отсчёту колонок соответствует начало waiting
        self.rate = 1.0        # часы колонок и микрофона идут чуть по-разному
        self.old = None        # отклик комнаты при прошлой сверке
        self.blocks = 0
        self.playing = 0.0     # громкость компьютера сейчас
        self.quiet = 99        # сколько кусочков подряд компьютер молчит

    def clean(self, near, position=None):
        """Возвращает (звук без эха, приглушённый звук для фильтра речи, звук колонок).

        position: сколько звука колонок уже пришло, когда записался этот кусочек.
        """
        if position is None:
            position = self.computer.position
        self.waiting = np.concatenate([self.waiting, near])
        ready = len(self.waiting) // BLOCK
        if self.start is None:
            # Последний отсчёт микрофона звучал примерно сейчас
            self.start = position - int(LATE * RATE) - len(self.waiting)
        out, soft, played = [], [], []
        for _ in range(ready):
            block, self.waiting = self.waiting[:BLOCK], self.waiting[BLOCK:]
            far = self.read()
            if far is None:
                self.start = None
                far = np.zeros(BLOCK, np.float32)
            self.playing = float(np.sqrt(np.mean(far ** 2)))
            self.quiet = 0 if self.playing > SILENT else self.quiet + 1
            if self.quiet <= PARTS:
                error, polished = self.canceller.block(block, far)
                self.check_clocks()
            else:
                error = polished = block  # компьютер молчит, вычитать нечего
            out.append(error)
            soft.append(polished)
            played.append(far)
            if self.start is None:
                self.start = position - int(LATE * RATE) - len(self.waiting)
        if not out:
            empty = np.zeros(0, np.float32)
            return empty, empty, empty
        return tuple(np.concatenate(x).astype(np.float32) for x in (out, soft, played))

    def read(self):
        """Следующий кусочек звука колонок, растянутый под часы микрофона."""
        if not self.computer.working:
            return None
        whole = int(self.start)
        length = int(BLOCK * self.rate) + 5
        sound = self.computer.piece(whole - 1, length)
        for _ in range(8):  # свежий звук колонок может чуть запоздать
            if sound is not None or whole + length < self.computer.position - RATE:
                break
            time.sleep(0.01)
            sound = self.computer.piece(whole - 1, length)
        if sound is None:
            return None
        place = self.start - whole + 1 + np.arange(BLOCK) * self.rate
        self.start += BLOCK * self.rate
        i = place.astype(int)
        x = (place - i).astype(np.float32)
        a, b, c, d = (sound[i + k] for k in (-1, 0, 1, 2))
        return b + 0.5 * x * (c - a + x * (2 * a - 5 * b + 4 * c - d + x * (3 * (b - c) + d - a)))

    def check_clocks(self):
        """Если отклик комнаты «уползает», часы разошлись: подправляет скорость."""
        self.blocks += 1
        if self.blocks % CHECK:
            return
        new = self.canceller.response()
        if self.old is not None:
            shift = shift_between(self.old, new)
            if shift:
                change = shift / (CHECK * BLOCK)
                self.rate = float(np.clip(self.rate - 0.4 * change, 0.9995, 1.0005))
        self.old = new
