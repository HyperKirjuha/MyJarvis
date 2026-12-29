"""Слух Джарвиса: ловит имя и точно разбирает команду.

  1. Слушатель имени (маленькая Vosk) всё время ждёт слово «Джарвис».
  2. Фильтр речи (Silero) отличает голос от шума, стука клавиш и тишины.
  3. Точный слушатель (GigaAM) проверяет, правда ли прозвучало имя.
  4. Команду после имени разбирают двое: GigaAM и Vosk, маленькая или
     большая. Что из услышанного похоже на команду, решает assistant.py.
"""
import json
import re
from collections import namedtuple
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np
import sherpa_onnx
from vosk import KaldiRecognizer

import models
from programs import sound_key

RATE = 16000         # частота звука, которую понимают модели
MAX_GAIN = 20        # во сколько раз усиливать при чувствительности 100
LOUD_ENOUGH = 16000  # до какой громкости усиливать (предел звука 32767)

WINDOW = 512            # кусочек звука для фильтра речи, 0,03 секунды
BEFORE = 0.6            # сколько секунд звука помнить до начала речи
MAX_PHRASE = 25         # самая длинная фраза, секунд
PAUSE = 1.0             # столько секунд тишины после команды означают её конец
PAUSE_OTHER = 0.6       # то же для фраз без имени
PAUSE_NAME = 4.0        # сказано только имя: столько секунд ждём саму команду
PAUSE_MORE = 2.5        # фраза оборвалась на «открой…», «найди…»: ждём продолжения
CHECK_AFTER = 0.25      # после такой паузы проверяем, не имя ли это было
QUIET = 0.2             # тише этой доли голоса: человек замолчал, а говорит кто-то далеко
NEARER = 3              # во столько раз громче прежнего: заговорил человек у микрофона
STEADY = 15             # по стольким кусочкам по 0,2 секунды узнаём ровный шум
ANSWER_LEVEL = 0.15     # ответ не бывает тише этой доли голоса, назвавшего имя
MIN_SPEECH = 0.5        # звуки короче полсекунды пропускаем, если это не ответ и не имя
MIN_COMMAND = 4         # обрывки короче четырёх букв командой не считаем
LONG_SILENCE = 0.6      # тишину длиннее этой точному слушателю не даём
LONG_TALK = 4           # секунд речи без имени: это разговор не с нами
CLEAR_NAME = 0.9        # имя узнано уверенно
MIN_NAME = 0.35         # секунд: имя короче не произнести, это отдельный звук
SPOKEN_NAME = 0.4       # столько секунд длится имя, которое Vosk услышала целиком
CLEAR_MATCH = 0.84      # команда из списка узнана уверенно
SAME_SOUND = 0.6        # микрофон повторяет колонки: это их звук, а не человек
OVERLOAD = 32700        # громче микрофон не умеет: такой звук уже хрипит


# Как ещё модель может услышать имя
VARIANTS = {"джарвис": ["джарвис", "джервис"]}
# Похожие слова: без них слушатель имени принимал бы за него «сервис» и «джинсы»
DECOYS = ("жарко жарка сервис джинсы джаз жарить чары завис парис нарцисс карниз сюрприз капризы "
          "дарвин дарвина чарли парень дарить давись кивис артист чарльз джой жизнь держись джон дэвис").split()
# После этих слов человек точно ещё не договорил
UNFINISHED = re.compile(r"(^|.* )(открой|закрой|запусти|включи|найди|напиши|нажми|создай|"
                        r"напомни|спроси|открой канал|в|на|и|интернете|гугле|ютубе)")
# Короткие, но всё же команды: клавиша End
SHORT_ORDERS = {"энд", "энт", "энтер"}
# Звуки, а не слова: «а», «э», «ммм»
GROANS = set("а э ы у о и е ё ю я м н мм ммм эм эээ ээ аа ааа хм гм ах эх ох ух ой ай".split())

# Услышанная фраза. named: было ли имя; sure: False, если имя только почудилось;
# texts: варианты команды, начиная с самого точного;
# agreement: насколько совпало услышанное двумя слушателями, от 0 до 1;
# match: функция, которая слушает фразу ещё раз и ищет в ней команду из списка
Phrase = namedtuple("Phrase", "named sure texts agreement match",
                    defaults=(1.0, lambda phrases: ""))


def names_for(wake_word):
    return VARIANTS.get(wake_word, [wake_word])


def after_wake(text, names):
    """Что сказано после имени помощника. None, если имени в фразе нет."""
    words = text.split()
    for number, word in enumerate(words):
        if word in names:
            return " ".join(words[number + 1:])
    return None


def find_similar(text, name):
    """Ищет в тексте слово, похожее на имя: «жавис громче» -> (0.92, 0, 1).

    Возвращает (похожесть, номер слова, сколько слов заняло имя).
    """
    key = sound_key(name)
    starts = set(key[:2]) | ({"ч"} if "ш" in key[:2] else set())
    words = ["" if word in DECOYS else sound_key(word) for word in text.split()]
    best = (0.0, 0, 1)
    for count in (1, 2):
        for number in range(len(words) - count + 1):
            parts = words[number:number + count]
            if count == 2 and (max(map(len, parts)) > 5 or len("".join(parts)) > len(key) + 1):
                continue  # имя могло распасться только на короткие куски
            word = "".join(parts) if all(parts) else ""
            # Имя должно прозвучать целиком: «жа» и «джас» ещё не «Джарвис»
            if word[:1] in starts and len(word) >= len(key) - 2:
                score = SequenceMatcher(None, word, key, autojunk=False).ratio()
                best = max(best, (score, number, count), key=lambda b: b[0])
    return best


def load_exact():
    """Точный слушатель. None, если его модель не скачана: тогда обходимся без него."""
    folder = models.folder(models.EXACT)
    model = folder / "model.int8.onnx"
    if not model.exists():
        return None
    return sherpa_onnx.OfflineRecognizer.from_nemo_ctc(
        model=str(model), tokens=str(folder / "tokens.txt"), num_threads=3)


class SpeechFilter:
    """Говорит про каждый кусочек звука, есть ли в нём человеческий голос."""

    def __init__(self, strictness, shortest=0.1):
        silero = sherpa_onnx.SileroVadModelConfig(
            model=str(models.folder(models.NOISE) / models.NOISE.check), threshold=strictness,
            min_silence_duration=0.1, min_speech_duration=shortest)
        self.vad = sherpa_onnx.VoiceActivityDetector(
            sherpa_onnx.VadModelConfig(silero_vad=silero, sample_rate=RATE), 30)
        self.rest = np.zeros(0, np.float32)

    def forget(self):
        self.vad.reset()
        self.rest = np.zeros(0, np.float32)

    def check(self, samples):
        """Список ответов «это речь?» для каждых 0,03 секунды."""
        self.rest = np.concatenate([self.rest, samples])
        answers = []
        while len(self.rest) >= WINDOW:
            self.vad.accept_waveform(self.rest[:WINDOW])
            self.rest = self.rest[WINDOW:]
            answers.append(self.vad.is_speech_detected())
            while not self.vad.empty():
                self.vad.pop()
        return answers


class Ear:
    def __init__(self, model, wake_word, sensitivity, exact=None):
        self.model = model      # маленькая Vosk
        self.big = None         # большая Vosk, если её выбрали и она загрузилась
        self.exact = exact
        self.talking_back = False  # Джарвис сейчас говорит сам: ждём только «замолчи»
        self.loudness = 1.0     # недавняя громкость, медленно спадает
        self.last_gain = 1.0
        self.overload = False   # микрофон хрипит от громкости
        self.answering = False  # ждём ответа, поэтому имя не обязательно
        self.volumes = []       # громкость последних трёх секунд
        self.person = 0.0       # как громко говорил тот, кто последним назвал имя
        self.tune(wake_word, sensitivity)

    def tune(self, wake_word, sensitivity):
        """Настраивает слух. Чувствительность от 0 до 100."""
        self.names = names_for(wake_word)
        self.gain = MAX_GAIN ** (sensitivity / 100)
        strictness = 0.7 - 0.35 * sensitivity / 100
        self.command_filter = SpeechFilter(strictness)
        # Ответа Джарвис ждёт сам, поэтому слушает внимательнее: «да» очень короткое
        self.answer_filter = SpeechFilter(max(0.4, strictness * 0.85), shortest=0.03)
        self.filter = self.command_filter
        # Насколько слушатель имени должен быть уверен, что услышал его
        self.confidence = 0.9 - 0.4 * sensitivity / 100
        # Насколько слово должно быть похоже на имя: если его услышал только
        # точный слушатель и если с ним согласна Vosk
        self.alone = 0.9 - 0.2 * sensitivity / 100
        self.together = 0.7 - 0.2 * sensitivity / 100
        words = [w for w in dict.fromkeys(self.names + DECOYS)
                 if self.model.vosk_model_find_word(w) >= 0]
        grammar = json.dumps(words + ["[unk]"], ensure_ascii=False)
        self.name = KaldiRecognizer(self.model, RATE, grammar)
        self.name.SetWords(True)
        # Сколько звука он получил всего. Reset это время не обнуляет, и мы не должны:
        # иначе старые слова часами считались бы свежими
        self.heard_now = 0
        self.forget()

    def forget(self):
        """Забывает недослушанную фразу."""
        self.sound = np.zeros(0, np.float32)
        self.far = np.zeros(0, np.float32)  # что в это время играл компьютер
        self.gap = [np.zeros(0, np.float32)] * 2  # пропущенная тишина
        self.name.Reset()
        self.start = self.heard_now  # с какого отсчёта слушателя имени начинается self.sound
        self.talking = False     # кто-то сейчас говорит
        self.voice_now = False   # голос слышен прямо в эту секунду
        self.name_heard = False  # имя уже прозвучало, фраза ещё идёт
        self.spoken = 0.0        # сколько секунд речи в этой фразе
        self.silence = 0.0       # сколько секунд тихо после неё
        self.voice_level = 0.0   # громкость голоса в этой фразе
        self.checked = 0.0       # сколько речи было при последней проверке имени
        self.exact_text = None   # разбор точного слушателя и сколько речи в нём было
        self.command = None
        self.name_words, self.command_words = [], []

    def boost(self, sound):
        """Усиливает тихий звук, а громкий не трогает, чтобы он не хрипел."""
        samples = np.asarray(sound, np.float32)
        peak = max(float(np.abs(samples).max(initial=0)) * 32768, 1.0)
        self.loudness = max(peak, self.loudness * 0.97)
        gain = min(self.gain, max(1.0, LOUD_ENOUGH / self.loudness))
        # Усиление меняем плавно: резкий скачок посреди слова его портит
        gains = np.full(len(samples), gain, np.float32)
        ramp = min(160, len(samples))
        gains[:ramp] = np.linspace(min(self.last_gain, gain * 1.5), gain, ramp)
        self.last_gain = gain
        return np.clip(samples * gains, -1, 1), peak * gain

    def feed(self, sound, soft=None, far=None):
        """Принимает кусочек звука. Возвращает (Phrase или None, громкость 0..1).

        sound: звук микрофона, soft: он же без остатков эха, чтобы искать в нём
        голос, far: что в это время играл сам компьютер.
        """
        if isinstance(sound, bytes):
            sound = np.frombuffer(sound, np.int16).astype(np.float32) / 32768
        samples, peak = self.boost(sound)
        voice = samples if soft is None else np.clip(soft * self.last_gain, -1, 1)
        self.overload = peak / self.last_gain >= OVERLOAD
        level = min(1.0, peak / LOUD_ENOUGH)
        self.find_voice(voice)
        self.remember(samples, np.zeros(len(samples), np.float32) if far is None else far)
        data = as_bytes(samples)
        self.heard_now += len(samples)
        self.name_words += accept(self.name, data)
        if self.command:
            self.command_words += accept(self.command, data)

        if not self.talking:
            self.sound, self.far = (x[-int(BEFORE * RATE):] for x in (self.sound, self.far))
            self.start = self.heard_now - len(self.sound)
            now = self.start / RATE
            self.name_words = [w for w in self.name_words if w["end"] > now]
            return None, level
        if not self.name_heard and self.time_to_check():
            self.checked = self.spoken
            self.name_heard = self.find_name() is not None and not self.computer_said_it()
        if self.command is None and (self.name_heard or self.answering):
            self.command = KaldiRecognizer(self.big or self.model, RATE)
            self.command.SetWords(True)
            self.command_words += accept(self.command, as_bytes(self.sound))
        if self.silence >= self.pause() or len(self.sound) > MAX_PHRASE * RATE:
            return self.finish(), level
        return None, level

    def remember(self, samples, far):
        """Копит фразу. Долгую тишину внутри неё пропускает: разбирать её незачем."""
        if self.talking and self.silence > LONG_SILENCE:
            self.gap = [np.concatenate(pair)[-int(BEFORE * RATE):]
                        for pair in zip(self.gap, (samples, far))]
            return
        self.sound = np.concatenate([self.sound, self.gap[0], samples])
        self.far = np.concatenate([self.far, self.gap[1], far])
        self.gap = [np.zeros(0, np.float32)] * 2

    def find_voice(self, samples):
        # Громкость без усиления: оно всё время меняется, и сравнивать было бы нельзя
        volume = float(np.sqrt(np.mean(samples ** 2))) / self.last_gain if len(samples) else 0.0
        self.volumes = (self.volumes + [volume])[-STEADY:]
        if self.talking and not (self.name_heard or self.talking_back) and self.spoken > BEFORE \
                and volume > self.voice_level * NEARER:
            self.start_over()
        loud = volume > self.voice_level * QUIET
        if self.answering and not self.talking:
            loud = volume > self.person * ANSWER_LEVEL
        # В речи громкость скачет, а шум ровный: он не громче самого себя
        loud = loud and (len(self.volumes) < STEADY or volume > min(self.volumes) * 1.6)
        wanted = self.answer_filter if self.answering else self.command_filter
        if wanted is not self.filter and not self.talking:
            self.filter = wanted
            self.filter.forget()
        for is_speech in self.filter.check(samples):
            if is_speech and loud:
                self.voice_level = max(self.voice_level, volume)
                self.talking = True
                self.spoken += WINDOW / RATE
                self.silence = 0.0
            else:
                self.silence += WINDOW / RATE
        self.voice_now = self.talking and self.silence < 0.3

    def start_over(self):
        """До сих пор тихо говорили вдали: телевизор, соседи. Фраза начинается сейчас."""
        self.sound, self.far = (x[-int(BEFORE * RATE):] for x in (self.sound, self.far))
        self.gap = [np.zeros(0, np.float32)] * 2
        self.start = self.heard_now - len(self.sound)
        self.name_words = [w for w in self.name_words if w["end"] > self.start / RATE]
        self.spoken = self.silence = self.voice_level = self.checked = 0.0
        self.exact_text = self.command = None
        self.command_words = []

    def pause(self):
        """Сколько тишины сейчас означает, что человек договорил."""
        if not self.name_heard:
            return PAUSE if self.answering else PAUSE_OTHER
        if self.silence < PAUSE:
            return PAUSE
        command = self.after_name()
        if not command:
            return PAUSE_NAME
        return PAUSE_MORE if UNFINISHED.fullmatch(command) else PAUSE

    # --- Было ли имя ---

    def vosk_name(self):
        """Имя, которое услышала Vosk: {"word", "conf", "start", "end"} или None."""
        found = [w for w in self.name_words if w["word"] in self.names]
        return max(found, key=lambda w: w["conf"], default=None)

    def find_name(self):
        """(номер слова после имени в тексте точного слушателя) или None."""
        if self.exact is None:
            name = self.vosk_name()
            return 0 if name and name["conf"] >= self.confidence else None
        name = self.vosk_name()
        if name is None and self.silence >= CHECK_AFTER and self.vosk_hears_name():
            # Человек замолчал: пусть Vosk решает сейчас, а не через секунду,
            # иначе Джарвис скажет «Слушаю» поверх команды
            self.name_words += last_words(self.name)
            name = self.vosk_name()
        # Фильтр речи замечает голос с опозданием, и быстрое имя кажется ему коротким
        whole = name is not None and name["end"] - name["start"] >= SPOKEN_NAME
        clear = whole and name["conf"] >= CLEAR_NAME
        if self.spoken < MIN_NAME and not (whole and name["conf"] >= 0.65):
            return None
        score, number, count = find_similar(self.exact_words(), self.names[0])
        if clear and score < 0.5 and not self.talking_back:
            # Точный слушатель пишет имя как «джаас» или «джой», а Vosk уверена
            if not self.exact_words():
                return 0  # точный слушатель короткое слово не разобрал вовсе
            for place, word in enumerate(self.exact_words().split()[:3]):
                if self.starts_like_name(word):
                    return place + 1
        if name is None and self.vosk_hears_name():
            name = {"conf": self.confidence}  # ещё не решила, но похоже
        conf = name["conf"] if name else 0.0
        if self.talking_back:  # поверх своей речи слышно хуже, а «замолчи» безобидно
            return number + count if score >= 0.6 or conf >= 0.5 and score >= 0.5 else None
        near = number <= 2  # к помощнику обращаются в начале фразы
        words = self.exact_words().split()
        begins = conf > 0 or number < len(words) and self.starts_like_name(words[number])
        if near and score >= self.alone and begins \
                or near and conf >= 0.3 and score >= self.together \
                or near and conf >= self.confidence and score >= 0.5:
            return number + count
        return None

    def starts_like_name(self, word):
        """«Джаас» начинается как «Джарвис», а «сервис» нет."""
        name = self.names[0]
        return word[:1] == name[:1] or name.startswith("дж") and word[:1] == "ж"

    def time_to_check(self):
        """Пора ли звать точного слушателя: он медленный, поэтому не каждый раз."""
        if self.silence >= CHECK_AFTER:
            return self.spoken >= self.checked + 0.2 \
                and (self.talking_back or self.worth_checking()) \
                or self.vosk_name() is None and self.vosk_hears_name()  # узнала чуть позже
        # Vosk уже слышит имя: проверяем сразу, не дожидаясь паузы
        return self.spoken >= max(0.5, self.checked + 0.6) \
            and (self.checked < 2 or self.talking_back) and self.vosk_hears_name()

    def vosk_hears_name(self):
        partial = json.loads(self.name.PartialResult()).get("partial", "")
        return self.vosk_name() is not None or any(n in partial.split() for n in self.names)

    def worth_checking(self):
        """Имя говорят в начале. Дальше длинный разговор зря не разбираем."""
        return self.checked == 0 or self.spoken < LONG_TALK or self.vosk_name() is not None

    def exact_words(self):
        """Вся фраза глазами точного слушателя. Повторно ту же речь не разбирает."""
        # Поверх своей речи конец слова «стоп» легко принять за тишину: слушаем его ещё раз
        moment = (self.spoken, int(min(self.silence, 0.8) / 0.2) if self.talking_back else 0)
        if self.exact_text is None or self.exact_text[0] != moment:
            # Пока Джарвис говорит, важны только последние секунды: вдруг там «замолчи»
            sound = self.sound[-5 * RATE:] if self.talking_back else self.sound
            self.exact_text = (moment, self.listen_again(sound=sound))
        return self.exact_text[1]

    def after_name(self):
        """Команда после имени. Пусто, если сказано только имя."""
        after = self.find_name()
        if self.exact is None:
            return join(self.command_words)
        text = " ".join(self.exact_words().split()[after or 0:])
        return "" if is_scrap(text) else text

    # --- Фраза закончилась ---

    def finish(self):
        """Собирает фразу из того, что услышали все."""
        phrase = None
        self.name_words += last_words(self.name)
        if self.command:
            self.command_words += last_words(self.command)
        name = self.vosk_name()
        if self.spoken >= MIN_SPEECH or self.answering or self.name_heard \
                or name and name["conf"] >= CLEAR_NAME:
            phrase = self.understand()
        if phrase and self.computer_said_it():
            phrase = None
        if phrase and phrase.named:
            self.person = self.voice_level
        self.forget()
        return phrase

    def understand(self):
        if self.name_heard or self.worth_checking() and self.find_name() is not None:
            if self.command is None:
                self.command = KaldiRecognizer(self.big or self.model, RATE)
                self.command.SetWords(True)
                self.command_words = accept(self.command, as_bytes(self.sound)) \
                    + last_words(self.command)
            texts = self.variants(self.after_name(), self.rough_command())
            return Phrase(True, True, texts, self.agreement, self.matcher())
        if self.answering:
            exact, rough = self.exact_words(), join(self.command_words)
            texts = self.variants(exact, rough)
            # «Да» из гудения или стука: вторая модель там ничего не слышит
            if texts and (rough or len(exact) >= MIN_COMMAND):
                return Phrase(False, True, texts, self.agreement)
        return None

    def rough_command(self):
        """Что после имени услышала Vosk. Одно слово она часто выдумывает из шума."""
        text = after_wake(join(self.command_words), self.names)
        if text is None:
            words = join(self.command_words)
            score, number, count = find_similar(words, self.names[0])
            text = " ".join(words.split()[number + count:]) if score >= 0.5 else ""
        return text if len(text.split()) > 1 or self.after_name() else ""

    def computer_said_it(self):
        """Это прозвучало из колонок: в видео, в игре или в звонке."""
        if self.exact is None or self.talking_back or not len(self.far) \
                or np.sqrt(np.mean(self.far ** 2)) < 1e-3:
            return False
        if likeness(self.sound, self.far) >= SAME_SOUND:
            return True
        far = self.listen_again(sound=self.far)
        name, _, _ = find_similar(far, self.names[0])
        named = self.name_heard or self.find_name() is not None
        said = self.after_name() if named else self.exact_words()
        command = sound_key(said)
        if not command:
            return name >= 0.7
        # В колонках говорили то же самое, что будто бы сказал человек?
        words = far.split()
        if len(command) < 4:  # «да» похоже на «так», поэтому только точное совпадение
            return command in map(sound_key, words)
        size = max(1, len(said.split()))
        same = max((SequenceMatcher(None, command, sound_key(" ".join(words[i:i + size])),
                                    autojunk=False).ratio() for i in range(len(words))), default=0)
        return same >= (0.6 if named and name >= 0.5 else 0.75)

    def matcher(self):
        """Последняя попытка: Vosk выбирает команду из готового списка.

        Она выбирает что-нибудь даже из чепухи, поэтому верим только уверенному
        ответу, а похож ли он на услышанное, проверяет assistant.py.
        """
        name = self.vosk_name()
        since = name["end"] - self.start / RATE if name else 0
        data = as_bytes(self.sound[max(0, int((since - 0.1) * RATE)):])

        def match(phrases):
            known = [p for p in phrases if all(
                self.model.vosk_model_find_word(w) >= 0 for w in p.split())]
            recognizer = KaldiRecognizer(self.model, RATE, json.dumps(
                known + ["[unk]"], ensure_ascii=False))
            recognizer.SetWords(True)
            words = accept(recognizer, data) + last_words(recognizer)
            sure = words and sum(w["conf"] for w in words) / len(words) >= CLEAR_MATCH
            return join(words) if sure and join(words) in known else ""
        return match

    def variants(self, *texts):
        """Разные варианты без пустых и без одиночных «а» и «э»."""
        first, second = map(sound_key, texts)
        self.agreement = SequenceMatcher(None, first, second, autojunk=False).ratio() \
            if first and second else 0.5
        return list(dict.fromkeys(t for t in texts if set(t.split()) - GROANS))

    def listen_again(self, since=0.0, sound=None):
        """Точный слушатель разбирает фразу, начиная с секунды since."""
        if self.exact is None:
            return ""
        sound = (self.sound if sound is None else sound)[max(0, int((since - 0.1) * RATE)):]
        if len(sound) < 0.3 * RATE:
            return ""
        sound = sound * (0.5 / max(float(np.abs(sound).max()), 0.01))
        stream = self.exact.create_stream()
        stream.accept_waveform(RATE, np.concatenate([np.zeros(1600, np.float32), sound]))
        self.exact.decode_stream(stream)
        return stream.result.text.strip().lower()


def likeness(sound, far):
    """Насколько громкость микрофона повторяет колонки, от 0 до 1.

    Сравнивает, как меняются со временем полосы частот: у эха рисунок тот же,
    что в колонках, а у человека рядом свой.
    """
    size = min(len(sound), len(far)) // WINDOW
    if size < 12:
        return 0.0
    shape = np.hanning(WINDOW)
    edges = np.array([6, 10, 16, 24, 36, 52, 76, 110])  # от 190 до 3400 герц

    def picture(samples):
        frames = np.abs(np.fft.rfft(samples[:size * WINDOW].reshape(size, WINDOW) * shape)) ** 2
        return np.log(np.add.reduceat(frames[:, :edges[-1]], edges[:-1], axis=1) + 1e-6)
    near, played = picture(sound), picture(far)
    best = 0.0
    for lag in range(0, 9):  # до 0,3 секунды звук летит и отражается
        a, b = near[lag:], played[:size - lag]
        if len(a) < 12:
            break
        a, b = a - a.mean(0), b - b.mean(0)
        best = max(best, float((a * b).sum() / np.sqrt((a ** 2).sum() * (b ** 2).sum() + 1e-9)))
    return best


def is_scrap(text):
    """Обрывок, а не команда: «с», «все», «а», мягкий знак."""
    words = [w for w in text.split() if w not in GROANS]
    if words and words[-1] in SHORT_ORDERS:
        return False
    return len("".join(words)) < MIN_COMMAND


def as_bytes(samples):
    return (np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes()


def accept(recognizer, data):
    """Даёт звук слушателю. Возвращает слова, если он закончил предложение."""
    if recognizer.AcceptWaveform(data):
        return json.loads(recognizer.Result()).get("result", [])
    return []


def last_words(recognizer):
    return json.loads(recognizer.FinalResult()).get("result", [])


def join(words):
    return " ".join(w["word"] for w in words)
