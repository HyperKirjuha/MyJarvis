"""Мозг Джарвиса: решает, что делать с услышанной фразой."""
import os
import queue
import re
import threading
import time
from collections import namedtuple
from datetime import datetime, timedelta
from difflib import SequenceMatcher

import channels
import closing
import creator
import folders
import keyboard
import neural
import obs
import programs
import russian_time as rt
import sites
import storage
import system
from extras import ExtraSkills
from hearing import Phrase, after_wake, is_scrap, names_for
from schedule import Schedule, is_late
from jokes import Jokes
from skills import MoreSkills

WAIT_ANSWER = 10  # сколько секунд ждать ответа на вопрос
WAIT_COMMAND = 8  # сколько секунд слушать без имени после «Слушаю» и «Повтори»
WAIT_MORE = 3  # сколько секунд слушать без имени после любого ответа
WAIT_OBS_LOAD = 45  # сколько секунд ждать записи, если OBS только открывается
WAIT_OBS = 8  # то же, если OBS уже открыт
WAIT_CLOSE = 3  # сколько секунд ждать, пока программа закроется сама
WAIT_NEURAL = {"fast": 45, "smart": 75}  # сколько секунд ждать ответа нейросети
WAIT_STREAM = 25  # сколько секунд ждать начала или конца трансляции
PHRASE_SCORE = 0.8  # насколько точно надо произнести свою команду
MAX_TIMER = 1000 * 3600  # самый длинный таймер: 1000 часов

# «открой», «откройте», «открыть», «запусти», «включи»...
OPEN_WORD = re.compile(r"(откро|откры|запусти|включи)\w*")
# Слова, которые в названии программы не важны
FILLERS = {"пожалуйста", "мне", "ка", "программу", "приложение", "игру", "сайт", "страницу"}
START = r"\b(начни|начать|начинай|включи|запусти)\w* "
# Но «напомни закрыть окно» и «напиши открой дверь» это другие команды
NOT_ORDER = r"^(?!напом|напиш|напеч|набер|спрос|найди|найти|поищи|узна|загугл|созда|нажми)"
CLOSE = NOT_ORDER + r"(\w+ )?закр(ой|ыть|ывай|оем|ои|уй)\w*\b"
OPEN = re.compile(NOT_ORDER + r"(?:\w+ )?(откро\w*|откры\w*|запусти\w*) (.+)")
# «Открой Ютуб», «зайди на сайт Гугл», «открой Твич в браузере»
VISIT = re.compile(r"(?:\w+ )?(?:откро|откры|запусти|включи|зайди|зайти|перейди)\w* "
                   r"(?:мне )?(?:(?:на|в) )?(?P<name>.+?)(?: (?:в|через) браузер\w*)?")
# «… и поищи Глента»: перед «поищи» союз могут и не расслышать
VISIT_AND_FIND = re.compile(
    r"(?P<visit>(?:\w+ )?(?:откро|откры|запусти|зайди|зайти|перейди)\w* .+?)"
    r"(?:(?: и| а)?(?: потом| затем| там)?) (?P<verb>поищи|найди|найти|ищи|загугли|посмотри|включи)\w* "
    r"(?:(?:мне|там|на н[её]м|в н[её]м) )*(?P<text>.+)")
AND = re.compile(r" (?:и|а)(?: потом| затем| ещ[её]| также)? | (?:потом|затем) ")
# Дальше свободный текст, в нём «и» ничего не значит
FREE_TEXT = re.compile(r"(\w+ )?(напиш|напеч|набер|спрос|найди|найти|поищи|узна|напом|созда|загугл"
                       r"|посмотри|почему|зачем|что|как|кто|где)")
STOP = r"\b(стоп|останови|остановить|закончи|выключи|прекрати)\w* "
# «Джарвис, замолчи»: listener.py по этим словам обрывает речь на полуслове
QUIET_WORDS = "замолчи|замолкни|помолчи|молчи|тихо|хватит|стоп|стой|перестань|заткнись|достаточно"
BE_QUIET = re.compile(rf"^({QUIET_WORDS})( (говорить|пожалуйста|болтать))?$")
STOP_TALKING = re.compile(rf"({QUIET_WORDS})\b")  # дальше может идти голос самого Джарвиса
YES = {"да", "точно", "подтверждаю", "конечно", "ага", "выключай", "перезагружай", "начинай",
       "закрой", "закрывай", "верно", "правильно", "именно", "открывай"}
NO = {"нет", "не", "неа", "отмена", "отмени", "стой"}

# Если команда не понята, ищем среди этих самую похожую по звучанию
PHRASES = ["выключи компьютер", "выключение компьютера", "перезагрузи компьютер",
           "который час", "сколько времени", "выключи звук", "включи звук",
           "начни запись", "стоп запись", "останови запись", "начни трансляцию",
           "стоп трансляция", "расскажи анекдот", "громче", "тише",
           "отмени таймер", "отмени напоминание", "открой диспетчер задач",
           "новая вкладка", "закрой вкладку", "следующая вкладка", "предыдущая вкладка",
           "сохрани клип", "какая погода", "погода на завтра", "сделай скриншот",
           "скриншот первого экрана", "скриншот второго экрана", "скриншот двух экранов",
           "перемотай вперёд", "перемотай назад", "что ты умеешь", "замолчи",
           "нажми энтер", "нажми пробел", "нажми эскейп", "нажми пейдж ап", "нажми пейдж даун",
           "подбрось монетку", "кинь кубик", "я пошёл спать", "выключи мониторы",
           "включи мониторы", "сколько я записываю", "выключи режим записи", "спасибо",
           "открой первое видео", "открой второе видео", "открой третье видео",
           "голосование"]
# А в длинных командах исправляем отдельные слова: «тайлер на час» -> «таймер на час»
KEYWORDS = ["таймер", "напомни", "напоминание", "открой", "запусти", "создай", "папку",
            "режим", "начни", "запись", "трансляцию", "компьютер", "выключи", "анекдот",
            "закрой", "вкладку", "погода", "скриншот", "нажми", "напиши", "перемотай",
            "канал", "диспетчер", "интернете", "спроси", "диске", "монетку", "кубик",
            "мониторы", "видео"]
# С этих слов начинаются команды, которые нейросеть выполнить не может
ORDERS = ["закрой", "открой", "запусти", "включи", "выключи", "перемотай", "нажми"]
WORD_SCORE = 0.75
SURE = 0.86  # команду, понятую хуже, сначала переспрашиваем
OPEN_KEY, CLOSE_KEY = programs.sound_key("открой"), programs.sound_key("закрой")
HINT_SCORE = 0.6  # насколько команда из списка похожа на услышанное
# В этих фразах дальше идёт свободный текст, готовый список для них не годится
FREE = r"\b(напом|спроси|найди|поищи|узнай|созда|папк|таймер|напиши|напечат|нажми|канал|загугл)"

NOT_READY = "Умный режим не настроен"

Target = namedtuple("Target", "name target")


def similarity(first, second):
    return SequenceMatcher(None, first, second, autojunk=False).ratio()


def phrase_key(phrase):
    """Звучание команды без слов «открой», «включи», «пожалуйста»."""
    words = re.findall(r"\w+", phrase.lower())
    main = [w for w in words if not OPEN_WORD.fullmatch(w) and w != "пожалуйста"]
    return programs.sound_key(" ".join(main or words))


class Assistant(MoreSkills, ExtraSkills):
    """Говорит через функцию say, поэтому не зависит ни от окна, ни от звука.

    notify показывает сообщение возле часов: его видно и при выключенном звуке.
    explain показывает в окне подробности, которые вслух говорить незачем.
    """

    def __init__(self, say, settings=None, notify=lambda text: None,
                 explain=lambda text: None, show_commands=lambda: None, ring=lambda: None,
                 show_throw=lambda kind, result: 0, show_poll=lambda found: None):
        self.speak = say         # возвращает False, если Джарвиса перебили
        self.show_throw = show_throw
        self.show_poll = show_poll
        self.more_until = 0      # до какого времени следующую команду можно без имени
        self.planned = []        # что сделать чуть позже: (когда, что)
        self.restart_at = None   # когда перезагрузить компьютер
        self.dark_since = None   # когда погасили мониторы
        self.use_saved = -100.0
        self.next_order = None   # вторая команда из «открой … и найди …»
        self.show_commands = show_commands
        self.ring = ring         # звонок таймера
        self.game_mode = False   # в режиме игры окошко таймера спрятано
        self.explain = explain
        self.notify = notify
        self.settings = settings or dict(storage.DEFAULT_SETTINGS)
        self.commands = storage.load_commands()
        self.programs = programs.find_programs()
        self.schedule = Schedule()
        self.answer = None       # кто разберёт следующую фразу без имени
        self.answer_until = 0
        self.free_answer = False
        self.recording = None    # чего ждём от OBS: (идёт ли запись, до какого времени)
        self.streaming = None    # то же про трансляцию
        self.jokes = Jokes()
        self.understood = ""     # как понята последняя команда, для окна

        self.confidence = 0      # насколько уверен в услышанном, в процентах
        self.closing = None      # чего ждём: (программа, что говорить, до какого времени)
        self.answers = queue.Queue()  # сюда приходят ответы нейросети
        self.question = 0        # номер последнего вопроса нейросети
        self.asked_until = 0     # до какого времени ждём её ответа
        self.results = queue.Queue()  # сделанное в отдельных потоках: (что вызвать, с чем)

        # Команды по порядку: первая подходящая и выполняется
        self.skills = [
            (BE_QUIET.pattern, self.be_quiet),
            (r"^(напиши|напечатай|набери)\w*", self.type_words),
            # В вопросе может быть любое слово, поэтому вопросы проверяем раньше всех
            (r"^(найди|найти|поищи|посмотри|узнай)\w* (.*\b)?(в )?интернет\w*", self.search_web),
            (r"^(спроси|спросить|спросите)\b", self.ask_neural),
            *creator.skills(self),  # только на компьютере создателя
            *self.extra_skills(),
            *self.more_skills(),
            (CLOSE, self.ask_to_close),
            (r"\b(выключ|отключ|заверши|законч|останов|выйди)\w* (из )?"
             r"(режим\w* игр\w*|игров\w+ режим\w*)", self.leave_game_mode),
            (r"\bдиспетчер\w*", self.open_task_manager),
            # «включи компьютер» модель слышит вместо «выключи»; всё равно спросим «Точно?»
            (r"\b(\w*ключ|выруб)\w* (.*\b)?(компьютер\w*|комп|пк)\b",
             self.ask_shut_down),
            (r"\bперезагру\w*", self.ask_restart),
            (r"\b(отмени|отменить|удали|убери) (последн\w+ )?таймер", self.cancel_timer),
            (r"\b(отмени|отменить|удали|убери) (последн\w+ )?напоминан", self.cancel_reminder),
            (r"\b(выключ|отключ|выруб)\w* звук", self.mute),
            (r"\b(включи|верни)\w* звук", self.unmute),
            (START + "запись", self.start_recording),
            (STOP + "запись", self.stop_recording),
            (START + "(трансляц|стрим)", self.start_streaming),
            (STOP + "(трансляц|стрим)", self.stop_streaming),
            (r"\bанекдот|\bшутк|\bпошути|\bрассмеши", self.tell_joke),
            (r"\bнапом(н|ин)\w*", self.remind),
            (r"\bтаймер\w*", self.set_timer),
            (r"\bсозда\w* .*\bпапк|\bсозда\w* папк", self.make_folder),
            (r"\b(который|второй) час\b|^который \w+$|\bсколько (сейчас )?врем|\bсколько на часах", self.tell_time),
        ]

    # --- Разговор ---

    def say(self, text):
        """Отвечает и ещё немного слушает следующую команду без имени."""
        finished = self.speak(text)
        self.more_until = 0 if finished is False else time.monotonic() + WAIT_MORE
        return finished

    def after(self, seconds, action):
        """Делает что-то чуть позже, не задерживая слух."""
        self.planned.append((time.monotonic() + seconds, action))

    @staticmethod
    def agreed(answer):
        return bool(answer) and set(answer.split()) <= YES

    def ask(self, question, answer, free=False):
        """Задаёт вопрос; следующую фразу, даже без имени, получит answer.

        free: ответом может быть любой текст, даже «закрой дверь».
        """
        if self.say(question) is False:
            return  # человек перебил: ответа на вопрос уже не ждём
        self.answer = answer
        self.free_answer = free
        self.answer_until = time.monotonic() + (
            WAIT_COMMAND if answer == self.obey else WAIT_ANSWER)

    def is_waiting(self):
        return self.answer is not None and time.monotonic() < self.answer_until

    def is_listening(self):
        """Можно ли сейчас говорить без имени."""
        return self.is_waiting() or self.restart_at is not None \
            or time.monotonic() < self.more_until

    def keep_waiting(self):
        """Человек уже начал отвечать: даём ему договорить."""
        if self.is_waiting():
            self.answer_until = max(self.answer_until, time.monotonic() + 3)
        elif time.monotonic() < self.more_until:
            self.more_until = max(self.more_until, time.monotonic() + 2)

    def hear(self, text):
        """Обрабатывает фразу, записанную текстом."""
        command = after_wake(text, names_for(self.settings["wake_word"]))
        named = command is not None
        self.hear_phrase(Phrase(named, True, [t for t in [command if named else text] if t]))

    def hear_phrase(self, phrase, show=lambda text: None):
        """Обрабатывает фразу. Без имени слушается, только если ждёт ответа.

        show получает вариант, который Джарвис принял за услышанный.
        """
        if phrase.texts and self.cancels_restart(phrase.texts):
            return
        answer = self.answer if self.is_waiting() else None
        if not phrase.named and answer is None:
            more, self.more_until = time.monotonic() < self.more_until, 0
            if not more or not self.is_clear_order(phrase):
                return
        if phrase.named:
            self.remember_use()
        if answer not in (None, self.obey) and self.is_new_command(phrase):
            answer = self.answer = None  # человек передумал отвечать и дал новую команду
        if answer == self.obey and not phrase.named \
                and all(is_scrap(text) for text in phrase.texts):
            return  # посторонний звук: продолжаем ждать команду
        if answer is None or answer == self.obey:
            heard, skill, command, match = self.choose(phrase.texts, phrase.match)
            if not phrase.sure and skill is None:
                return  # имя только почудилось, и команды нет: это был разговор
            self.answer = self.next_order = None
            self.understood = command if skill else ""
            self.confidence = round(100 * (0.4 * phrase.agreement + 0.6 * match))
            show(heard)
            if not command:
                self.ask("Слушаю", self.obey)
            else:
                self.more_until = 0
                self.perform(skill, command, match)
                if skill and skill != self.be_quiet and not self.more_until:
                    self.more_until = time.monotonic() + WAIT_MORE
        elif phrase.texts:
            self.answer = None
            text = self.choose_answer(phrase.texts)
            self.understood = text
            self.confidence = round(100 * phrase.agreement)
            show(text)
            answer(text)

    def is_clear_order(self, phrase):
        """Сказанное без имени сразу после ответа: верим только точным командам.

        Рядом могут разговаривать другие люди, поэтому отдельные клавиши и сон
        без имени не принимаем, а незнакомые фразы пропускаем молча.
        """
        _, skill, command, match = self.choose(phrase.texts[:1])
        return skill is not None and match == 1 and not keyboard.single_key(command) \
            and skill not in (self.go_to_sleep, self.type_words, self.press_keys, self.save_clip) \
            and not self.two_orders(command)

    def is_new_command(self, phrase):
        """Вместо ответа на вопрос прозвучало «закрой Roblox» или «Джарвис, пауза»."""
        texts = phrase.texts
        if not texts or any(set(text.split()) <= YES | NO for text in texts):
            return False
        if phrase.named:
            _, skill, command, match = self.choose(texts, phrase.match)
            return skill is not None and not keyboard.single_key(command) \
                and (match == 1 or self.looks_like_order(command))
        return not self.free_answer and bool(re.match(r"закр|откр|запусти", texts[0])) \
            and self.program_order(texts[0]) is not None

    @staticmethod
    def choose_answer(texts):
        """Короткое «да» один слушатель слышит как «дак», другой верно.

        Но если хоть кто-то услышал «нет», согласием это не считаем.
        """
        words = {word for text in texts for word in text.split()}
        if not words & NO:
            return next((t for t in texts if set(t.split()) <= YES), texts[0])
        return next(t for t in texts if set(t.split()) & NO)

    def obey(self, command):
        """Команда, сказанная после «Слушаю»."""
        _, skill, command, match = self.choose([command])
        self.perform(skill, command, match)

    def perform(self, skill, command, match):
        """Выполняет понятую команду, а если уверенности мало, сначала переспрашивает."""
        if skill is None:
            self.refuse(command)
        elif match >= SURE and (match == 1 or not self.two_orders(command)):
            skill(command)
        else:
            self.confirm(f"Не уверен, что понял. Ты сказал «{command}»?",
                         lambda: skill(command))

    def confirm(self, question, action):
        """Делает action только после «да». После «нет» просит повторить."""
        def decide(answer):
            rest = [word for word in answer.split() if word not in NO]
            if self.agreed(answer):
                action()
            elif rest and self.choose([" ".join(rest)])[3] == 1:
                self.obey(" ".join(rest))  # «нет, открой Steam»
            else:
                self.ask("Хорошо, тогда повтори команду", self.obey)
        self.ask(question, decide)

    def refuse(self, command):
        for number, word in enumerate(command.split()):
            if OPEN_WORD.fullmatch(word):  # программа не нашлась, скажем какая
                self.open(" ".join(command.split()[number + 1:]))
                return
        if self.settings["smart"] and len(command.split()) > 1:
            # Похоже на свою команду, но расслышана плохо: нейросеть тут не поможет
            if self.looks_like_order(command):
                self.ask(f"Не знаю команду «{command}». Скажи по-другому", self.obey)
            else:
                self.ask_service(command)
        else:
            self.say("Этого я пока не умею")

    @staticmethod
    def looks_like_order(command):
        """Начинается с искажённого «закрой», «открой», «запусти»."""
        words = command.split()
        starts = words[:2] + ["".join(words[:2])]
        return any(similarity(programs.sound_key(word), programs.sound_key(order)) >= 0.72
                   for word in starts for order in ORDERS)

    def choose(self, texts, match=lambda phrases: ""):
        """Выбирает вариант, который можно выполнить.

        Возвращает (что услышано, что делать, исправленная команда, похожесть 0..1).
        """
        spare = None  # «нажми» расслышали, а клавишу нет: вдруг она есть в другом варианте
        for fix in (lambda text: text, self.fix_words, self.fix_phrase):
            for text in texts:
                command = re.sub(r"^н[ао]жми(?=[а-я]{3})", "нажми ", fix(text))
                # Второй вариант менее точный: названию программы в нём верим меньше
                skill = self.find_skill(command, 0.0 if text == texts[0] else 0.9) \
                    if command else None
                if text != texts[0] and OPEN_WORD.fullmatch(command):
                    continue  # неточный вариант потерял название программы
                if skill == self.press_keys and not self.knows_keys(command):
                    spare = spare or (text, skill, command, 1.0)
                    continue
                if skill:
                    if skill == self.start_streaming and command != text:
                        skill = self.confirm_streaming  # эфир по ошибке не начинаем
                    return text, skill, command, 1.0 if command == text else \
                        similarity(programs.sound_key(text), programs.sound_key(command))
        if spare:
            return spare
        first = texts[0] if texts else ""
        if first and not re.search(FREE, first):
            command = match(self.all_phrases())
            score = similarity(programs.sound_key(first), programs.sound_key(command))
            if command and score >= HINT_SCORE:
                skill = self.find_skill(command)
                if skill == self.start_streaming:
                    skill = self.confirm_streaming
                return first, skill, command, score
        return first, None, first, 0.0

    def all_phrases(self):
        """Все команды и названия программ, которые можно сказать целиком."""
        nicknames = programs.load_nicknames()
        names = [form for p in self.programs for form in nicknames.get(p.name.lower(), [])]
        return PHRASES + [c["phrase"].lower() for c in storage.MODES + self.commands] \
            + [f"{verb} {name}" for verb in ("открой", "закрой")
               for name in dict.fromkeys(names)] \
            + [f"открой {site.forms[0]}" for site in sites.SITES]

    def program_order(self, command, score=0.0):
        """«Закрой …» и «открой …» с названием программы важнее всех других команд."""
        if "вкладк" in command or re.search(r"откр\w* диспетчер", command):
            return None  # для них есть свои команды
        if re.search(CLOSE, command):
            return self.ask_to_close
        site = self.site_order(command)
        if site:
            return site
        order = OPEN.search(command)
        if not order or order[1].startswith("запусти") \
                and re.search(r"\b(стрим|трансляц|запис)", order[2]):
            return None
        name = self.program_name(order[2])
        program, found = programs.best_match(name, self.programs)
        return (lambda _: self.open(name)) if program and found >= max(score, 0.85) else None

    def site_order(self, command):
        """«Открой Ютуб» и «открой Ютуб и поищи Глента»."""
        both = VISIT_AND_FIND.fullmatch(command)
        if both:
            name = self.program_name(VISIT.fullmatch(both["visit"])["name"]) \
                if VISIT.fullmatch(both["visit"]) else ""
            site = sites.SITES[1] if name in sites.CHROME else sites.find(name)
            known = both["verb"] == "включи" and self.find_skill(f"включи {both['text']}", 0.9)
            if site and site.search and not known:
                return lambda _: self.open_page(
                    f"{site.name} и ищу {both['text']}", sites.find_page(site, both["text"]))
        visit = VISIT.fullmatch(command)
        name = self.program_name(visit["name"]) if visit else ""
        site = name and sites.find(name, programs.best_match(name, self.programs)[1])
        if not site:
            return None
        if site.name == "Twitch" and self.settings["twitch"]:
            return self.open_twitch  # там свой канал
        return lambda _: self.open_page(site.name, site.target)

    def two_orders(self, command):
        """«Открой Steam и сделай громче» -> две команды. None, если команда одна."""
        if FREE_TEXT.match(command):
            return None
        for gap in AND.finditer(command):
            first, second = command[:gap.start()], command[gap.end():]
            verb = re.match(r"(?:\w+ )?(откр\w+|закр\w+|запусти\w*) ", first)
            name = AND.split(second)[0]  # дальше может быть и третья команда
            if verb and programs.best_match(name, self.programs)[1] >= 0.9:
                second = f"{verb[1]} {second}"  # «открой Steam и Discord»
            if self.find_skill(first, 0.9) and self.find_skill(second, 0.9):
                return first, second
        return None

    def do_both(self, first, second):
        self.find_skill(first, 0.9)(first)
        self.next_order = second

    def check_next_order(self):
        """Вторая команда ждёт, пока закончится разговор о первой."""
        if self.next_order and not self.is_waiting() and self.closing is None:
            command, self.next_order = self.next_order, None
            self.find_skill(command, 0.9)(command)

    def find_skill(self, command, score=0.0):
        orders = self.two_orders(command) if not self.site_order(command) else None
        if orders:
            return lambda _: self.do_both(*orders)
        order = self.program_order(command, score)
        if order:
            return order
        for pattern, skill in self.skills:
            found = pattern.search(command) if hasattr(pattern, "search") \
                else re.search(pattern, command)
            if found:
                return skill
        saved = self.find_command(command)
        if saved:
            return lambda _: self.run_command(saved)
        words = command.split()
        if "громче" in words or "тише" in words:
            return self.change_volume
        for number, word in enumerate(words):
            if OPEN_WORD.fullmatch(word):
                rest = " ".join(words[number + 1:])
                name = self.program_name(rest)
                program, found = programs.best_match(name, self.programs)
                if not name or program and found >= score:
                    return lambda _: self.open(rest)
        return None

    @staticmethod
    def fix_words(command):
        words = []
        for word in re.sub(r"\b(за|от) (кро\w+)", r"\1\2", command).split():
            key = programs.sound_key(word)
            if similarity(key, OPEN_KEY) == similarity(key, CLOSE_KEY) >= WORD_SCORE:
                words.append(word)  # «накрой»: открыть или закрыть? Лучше переспросим
                continue
            best = max(KEYWORDS, key=lambda k: similarity(key, programs.sound_key(k)))
            close = similarity(key, programs.sound_key(best)) >= WORD_SCORE
            words.append(best if close and len(word) > 3 else word)
        return " ".join(words)

    @staticmethod
    def fix_phrase(command):
        key = programs.sound_key(command)
        best = max(PHRASES, key=lambda p: similarity(key, programs.sound_key(p)))
        return best if similarity(key, programs.sound_key(best)) >= WORD_SCORE else ""

    def change_volume(self, command):
        louder = "громче" in command.split()
        system.change_volume(louder)
        self.say("Громче" if louder else "Тише")

    def tick(self):
        """Вызывается примерно раз в секунду."""
        self.check_recording()
        self.check_streaming()
        self.check_closing()
        self.check_screens()
        now = datetime.now()
        for item in self.schedule.take_due(now):
            late = is_late(item, now)
            if item["kind"] == "timer":
                text = "Время вышло"
                self.ring()
                if late:
                    text = f"Таймер закончился {rt.say_moment(item['when'])}"
            else:
                text = f"Напоминаю: {item['text']}"
                if late:
                    text = f"Пропущенное напоминание {rt.say_moment(item['when'])}: {item['text']}"
            self.notify(text)
            self.say(text)

    # --- Открыть программу по названию ---

    @staticmethod
    def program_name(text):
        return " ".join(word for word in text.split() if word not in FILLERS
                        and not OPEN_WORD.fullmatch(word))

    def open(self, text):
        name = self.program_name(text)
        if not name:
            self.ask("Что открыть?", self.open)
            return
        program, found = programs.best_match(name, self.programs)
        site = sites.find(name, found)
        if site:
            self.open_page(site.name, site.target)
            return
        if program is None:
            # Вдруг программу установили только что: перечитываем ярлыки
            self.programs = programs.find_programs()
            program, found = programs.best_match(name, self.programs)
        if program is None:
            self.say(f"Не нашёл программу {name}")
        elif found < SURE:
            self.confirm(f"Не уверен, что понял. Открыть {program.name}?",
                         lambda: self.start(program))
        else:
            self.start(program)

    def start(self, program):
        if self.launch(program):
            self.say(f"Открываю {program.name}")
        else:
            self.say(f"Не получилось открыть {program.name}")

    def launch(self, program):
        try:
            programs.launch(program)
            return True
        except OSError:
            return False

    # --- Диспетчер задач и закрытие программ ---

    def open_task_manager(self, command):
        try:
            system.open_task_manager()
            self.say("Открываю диспетчер задач")
        except OSError:
            self.say("Не получилось открыть диспетчер задач")

    def ask_to_close(self, command):
        self.close(re.sub(CLOSE, "", command))

    def close(self, text):
        name = self.program_name(text)
        if not name:
            self.ask("Что закрыть?", self.close)
        elif name in names_for(self.settings["wake_word"]) + ["себя"]:
            self.say("Себя я не закрываю. Выйти можно через значок возле часов")
        elif closing.is_system_name(name):
            self.say("Это часть Windows, её закрывать нельзя")
        else:
            program = closing.find(name, self.programs)
            if program is None:
                self.say(f"Не вижу открытой программы {name}")
            else:
                self.ask(f"Точно закрыть {program.name}?",
                         lambda answer: self.close_program(program, answer))

    def close_program(self, program, answer):
        if not set(answer.split()) <= YES:
            self.say("Хорошо, не буду")
            return
        closing.ask_to_close(program)
        self.closing = (program, time.monotonic() + WAIT_CLOSE)

    def force_close(self, program, answer):
        if not set(answer.split()) <= YES:
            self.say("Хорошо, не буду")
        elif not closing.alive(program) or closing.kill(program):
            self.say(f"Закрыл {program.name}")
        else:
            self.say(f"Windows не разрешила закрыть {program.name}")

    def check_closing(self):
        """Ждёт, пока программа закроется сама, и только потом убирает её из трея."""
        if self.closing is None:
            return
        program, until = self.closing
        if closing.alive(program):
            if closing.has_windows(program):
                if time.monotonic() > until and not self.is_waiting():
                    self.closing = None
                    self.ask(f"{program.name} не закрывается, несохранённое пропадёт. "
                             "Закрыть принудительно?",
                             lambda answer: self.force_close(program, answer))
                return
            if not closing.finish(program):
                self.closing = None
                self.say(f"Windows не разрешила закрыть {program.name}")
                return
        self.closing = None
        self.say(f"Закрыл {program.name}")

    # --- Долгие дела в отдельном потоке ---

    def in_background(self, work, done):
        """Выполняет work, не задерживая слух, а потом отдаёт результат в done."""
        def run():
            try:
                result = work()
            except Exception as error:  # поток не должен умирать молча
                self.results.put((lambda _: self.say("Что-то пошло не так"), None))
                self.explain(f"Ошибка: {error}")
            else:
                self.results.put((done, result))
        threading.Thread(target=run, daemon=True).start()

    def be_quiet(self, command):
        """Речь уже оборвал listener.py. Ждать ответа нейросети тоже не надо."""
        self.question += 1
        self.asked_until = 0
        self.next_order = None

    # --- Умный режим ---

    def search_web(self, command):
        question = re.sub(r"^\w+ (мне )?|\b(в )?интернет\w*", "", command)
        self.ask_neural(question, search="must")

    def ask_neural(self, command, search=True):
        question = re.sub(r"^(спроси\w*)( у)?( нейросет\w*| интернет\w*)?", "", command)
        question = " ".join(question.split())
        if question:
            self.ask_service(question, search)
        elif not self.smart_ready():
            self.say(NOT_READY)
        else:
            self.ask("Что узнать?", lambda answer: self.ask_service(answer, search), free=True)

    def smart_ready(self):
        return self.settings["smart"] and bool(neural.load_keys().get(self.settings["service"]))

    def ask_service(self, question, search=True):
        """Спрашивает в отдельном потоке: таймеры и окно ждать ответа не должны."""
        if not self.smart_ready():
            self.say(NOT_READY)
            return
        service, key = self.settings["service"], neural.load_keys()[self.settings["service"]]
        self.understood = f"вопрос нейросети: {question}"
        self.question += 1
        number = self.question

        mode = self.settings["answer_mode"]
        notes = []

        def work():
            try:
                answer = neural.ask(service, key, question, search, mode, notes.append)
                reason = " ".join(notes)
            except neural.NotConfigured as error:
                answer, reason = NOT_READY, str(error)
            except Exception as error:  # чужой сервис не должен ломать Джарвиса
                known = isinstance(error, neural.NeuralError)
                answer = "Нейросеть не ответила"
                reason = str(error) if known else "она прислала что-то непонятное"
            self.answers.put((number, answer, reason))

        self.asked_until = time.monotonic() + WAIT_NEURAL[mode]
        self.say("Сейчас узнаю")
        threading.Thread(target=work, daemon=True).start()

    def check_answers(self):
        """Читает вслух пришедший ответ. Командой он никогда не становится."""
        self.check_restart()
        self.check_next_order()
        for item in [item for item in self.planned if time.monotonic() >= item[0]]:
            self.planned.remove(item)
            item[1]()
        while not self.results.empty():
            done, result = self.results.get()
            done(result)
        while not self.answers.empty():
            number, answer, reason = self.answers.get()
            if number == self.question:  # на старый вопрос отвечать уже не надо
                self.asked_until = 0
                self.say(answer)
                if reason:
                    self.explain(f"{answer}\n({reason})")
        if self.asked_until and time.monotonic() > self.asked_until:
            self.question += 1  # опоздавший ответ уже не нужен
            self.asked_until = 0
            self.say("Нейросеть не ответила")
            self.explain("Нейросеть не ответила: она слишком долго молчит. Попробуй ещё раз")

    # --- Режимы и свои команды ---

    def find_command(self, said):
        said = phrase_key(said)
        best, best_score = None, PHRASE_SCORE
        for command in self.commands + storage.MODES:
            score = SequenceMatcher(None, said, phrase_key(command["phrase"]),
                                    autojunk=False).ratio()
            if score > best_score:
                best, best_score = command, score
        return best

    def leave_game_mode(self, command):
        self.game_mode = False
        self.say("Режим игры выключен")

    def run_command(self, command):
        if command["phrase"] == "режим игры":
            self.game_mode = True
        elif command["phrase"] == "режим записи":
            self.enter_recording_mode()
        self.say(f"Включаю {command['phrase']}" if command in storage.MODES else "Выполняю")
        # Список мог устареть: программы обновляются и меняют свои ярлыки
        self.programs = programs.find_programs()
        for target in command["open"]:
            if not self.open_target(target):
                self.say(f"Не получилось открыть {os.path.basename(target)}")
        if command["phrase"] == "режим записи":
            # Сам Discord менять статус из другой программы не разрешает
            self.say("Не забудь поставить «Не беспокоить» в Discord")

    def open_target(self, target):
        """Открывает сайт, файл или программу из списка."""
        if re.match(r"https?://", target) or os.path.isabs(target):
            return self.launch(Target(target, target))
        program = programs.find_by_name(target, self.programs)
        if program is None:
            return False
        exe = os.path.basename(programs.shortcut_target(program.target))
        if exe and system.has_window(exe):
            return True  # уже открыта: второй запуск мог бы прервать игру
        if exe.lower() == obs.EXE and obs.is_open():
            return True  # OBS спрятан в трей
        return self.launch(program)

    # --- Запись в OBS ---

    def start_recording(self, command):
        if obs.is_recording():
            self.say("Запись уже идёт")
        elif obs.is_open():
            self.press_record(True)
        else:
            if self.launch_obs(record=True):
                self.say("Открываю OBS и начинаю запись")
                self.recording = (True, time.monotonic() + WAIT_OBS_LOAD)

    def launch_obs(self, **options):
        program = programs.find_by_name("OBS Studio", self.programs)
        exe = programs.shortcut_target(program.target) if program else ""
        if not exe:
            self.say("Не нашёл OBS")
            return False
        try:
            obs.start(exe, **options)
        except OSError:
            self.say("Не получилось открыть OBS")
            return False
        return True

    def stop_recording(self, command):
        if obs.is_recording():
            self.press_record(False)
        else:
            self.say("Запись сейчас не идёт")

    def press_record(self, wanted):
        if obs.press_record_button():
            self.recording = (wanted, time.monotonic() + WAIT_OBS)
        else:
            self.say("Не смог нажать кнопку записи в OBS. Может, он ещё загружается")

    def check_recording(self):
        """Говорит об успехе, только когда OBS сам отметил это в журнале."""
        if self.recording is None:
            return
        wanted, until = self.recording
        if obs.is_recording() == wanted:
            self.recording = None
            self.say("Запись пошла" if wanted else "Запись остановлена")
        elif time.monotonic() > until:
            self.recording = None
            self.say("Запись не началась. Посмотри, что пишет OBS" if wanted
                     else "Запись не остановилась. Посмотри, что пишет OBS")

    # --- Трансляция в OBS ---

    def confirm_streaming(self, command):
        def decide(answer):
            if set(answer.split()) <= YES:
                self.start_streaming(command)
            else:
                self.say("Хорошо, не буду")
        self.ask("Начать трансляцию?", decide)

    def start_streaming(self, command):
        if obs.is_streaming():
            self.say("Трансляция уже идёт")
        elif obs.is_open():
            self.press_stream(True)
        elif self.launch_obs(stream=True):
            self.say("Открываю OBS и начинаю трансляцию")
            self.streaming = (True, time.monotonic() + WAIT_OBS_LOAD)

    def stop_streaming(self, command):
        if obs.is_streaming():
            self.press_stream(False)
        else:
            self.say("Трансляция сейчас не идёт")

    def press_stream(self, wanted):
        if obs.press_stream_button():
            self.streaming = (wanted, time.monotonic() + WAIT_STREAM)
        else:
            self.say("Не смог нажать кнопку трансляции в OBS. Может, он ещё загружается")

    def check_streaming(self):
        """Страницу стрима открывает, только когда эфир действительно начался."""
        if self.streaming is None:
            return
        wanted, until = self.streaming
        if obs.is_streaming() == wanted:
            self.streaming = None
            self.say("Трансляция началась" if wanted else "Трансляция остановлена")
            if wanted:
                self.open_channels()
        elif time.monotonic() > until:
            self.streaming = None
            self.say("Трансляция не началась. Проверь в OBS, подключён ли твой канал"
                     if wanted else "Трансляция не остановилась. Посмотри, что пишет OBS")

    def open_channels(self):
        pages = channels.pages(self.settings)
        for page in pages:
            self.launch(Target(page, page))
        if not pages:
            self.say("Название канала в настройках не заполнено, страницу не открываю")

    # --- Анекдоты ---

    def tell_joke(self, command):
        self.say(self.jokes.next())

    # --- Таймер ---

    def set_timer(self, command):
        words = command.split()
        for start in range(len(words)):
            seconds, _ = rt.read_duration(words, start)
            if seconds is not None:
                break
        if not seconds:
            self.ask("На сколько поставить таймер?", self.set_timer_answer)
        elif seconds > MAX_TIMER:
            self.say("Самый длинный таймер — тысяча часов")
        else:
            self.schedule.add("timer", datetime.now() + timedelta(seconds=seconds))
            self.say(f"Таймер: {rt.say_duration(seconds)}")

    def set_timer_answer(self, text):
        if any(rt.read_duration(text.split(), i)[0] for i in range(len(text.split()))):
            self.set_timer(text)
        else:
            self.say("Не понял время. Таймер не поставил")

    def cancel_timer(self, command):
        self.say("Таймер отменён" if self.schedule.cancel_last("timer")
                 else "Таймеров нет")

    # --- Напоминания ---

    def remind(self, command):
        words = command.split()
        start = next(i for i, w in enumerate(words) if re.match("напом(н|ин)", w))
        if any(w.startswith("кажд") for w in words):
            self.say("Повторять напоминания я пока не умею, только один раз")
            return
        moment, text = rt.split_reminder(words[start + 1:])
        self.plan(moment, text)

    def plan(self, moment, text):
        """Уточняет, чего не хватает, и ставит напоминание."""
        try:
            when = moment.resolve(datetime.now())
        except rt.TimeError as error:
            if "прошло" in str(error):
                self.ask(f"{error}. Во сколько напомнить?",
                         lambda answer: self.plan_time(moment, text, answer))
                return
            self.say(f"{error}. Напоминание не поставил")
            return
        if when is None:
            question = "Во сколько напомнить?" if moment.has_day() else "Когда напомнить?"
            self.ask(question, lambda answer: self.plan_time(moment, text, answer))
        elif not text:
            self.ask("О чём напомнить?", lambda answer: self.plan(moment, answer), free=True)
        else:
            self.schedule.add("reminder", when, text)
            self.say(f"Напомню {rt.say_moment(when)}: {text}")

    def plan_time(self, moment, text, answer):
        words = answer.split()
        if rt.read_number(words, 0)[0] is not None:
            words.insert(0, "в")  # ответили просто «девять»
        more = rt.Moment(words)
        if not more.found():
            self.say("Не понял время. Напоминание не поставил")
            return
        if moment.has_day() and not more.has_day():
            more.days, more.weekday, more.date = moment.days, moment.weekday, moment.date
            more.next_week = moment.next_week
        self.plan(more, text)

    def cancel_reminder(self, command):
        item = self.schedule.cancel_last("reminder")
        self.say(f"Отменил напоминание: {item['text']}" if item else "Напоминаний нет")

    # --- Папки ---

    def make_folder(self, command):
        name, letter = folders.parse(command)
        if not name:
            self.ask("Как назвать папку?", lambda answer: self.name_folder(answer, letter),
                     free=True)
        else:
            self.name_folder(name, letter)

    def name_folder(self, name, letter):
        if letter == "?":
            self.ask("На каком диске?", lambda answer: self.pick_disk(name, answer))
            return
        self.say(folders.create(name, letter or folders.default_disk(self.settings["disk"])))

    def pick_disk(self, name, answer):
        letter = folders.letter_from(answer.split())
        self.say(folders.create(name, letter) if letter
                 else "Не понял, какой диск. Папку не создал")

    # --- Звук, время, выключение ---

    def mute(self, command):
        self.say("Выключаю звук")  # сначала говорим, потом нас уже не слышно
        system.set_mute(True)

    def unmute(self, command):
        system.set_mute(False)
        self.say("Звук включён")

    def tell_time(self, command):
        self.say(f"Сейчас {datetime.now():%H:%M}")

    def ask_shut_down(self, command):
        self.ask("Точно?", self.shut_down)

    def shut_down(self, answer):
        """Нужно ясное «да»; всё остальное считается отказом."""
        if self.agreed(answer):
            self.say("Выключаю")
            system.shut_down(False)
        else:
            self.say("Хорошо, не буду")
