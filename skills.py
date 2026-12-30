"""Команды для браузера, музыки, погоды, скриншотов и клавиатуры."""
import re
from collections import namedtuple
from urllib.parse import quote_plus

import requests

import browser
import keyboard
import poll
import russian_time as rt
import screenshots
import weather

REWIND = 10  # на сколько секунд перематывать, если не сказано
ORDER = ("перв", "втор", "трет", "четв", "пят", "шест", "седьм", "восьм", "девят", "десят")
ORDINAL = rf"(?P<n>(?:{'|'.join(ORDER)})\w*|\w+надцат\w+|двадцат\w+)"
TWITCH = r"\b(тич|тви[чтц]\w*|твитч\w*|туич\w*|twitch)\b"
# «Нажми …»; перед ним бывает обрывок имени, а само слово иногда пропадает
PRESS = r"^(?:(?!не )\w{1,5} )?нажми\w*\s*|^(?=(?:клавишу|кнопку) \w)"
Page = namedtuple("Page", "name target")

SCREEN_NUMBERS = {"перв": 0, "втор": 1, "трет": 2, "четверт": 3, "четвёрт": 3,
                  "один": 0, "два": 1, "три": 2}

# Что Джарвис умеет: (что сказать, что будет). Этот же список показывает окно «Команды»
HELP = [
    ("«открой …»", "программа по названию"),
    ("«открой Ютуб», «Гугл», «Твич»…", "сайт в браузере"),
    ("«открой Ютуб и поищи …»", "две команды сразу; ещё «открой Steam и сделай громче»"),
    ("«закрой …»", "сначала спросит «Точно закрыть?»; зависшую закроет принудительно"),
    ("«открой диспетчер задач»", "диспетчер задач Windows"),
    ("«замолчи» / «стоп»", "сразу перестаёт говорить"),
    ("«новая вкладка» / «закрой вкладку»", "вкладки браузера; ещё «следующая вкладка»"),
    ("«найди в Гугле …»", "поиск Google в браузере"),
    ("«найди на Ютубе …»", "поиск видео"),
    ("«открой первое видео»", "на главной или в поиске YouTube, до десятого"),
    ("«открой канал …»", "канал на YouTube"),
    ("«открой мой канал»", "ссылка задаётся в настройках; ещё «мой канал на Твиче»"),
    ("«пауза» / «дальше» / «назад»", "музыка и видео, даже в свёрнутом окне"),
    ("«перемотай вперёд / назад»", "на 10 секунд; можно «на минуту»"),
    ("«сохрани клип»", "последние минуты игры, запись NVIDIA"),
    ("«какая погода»", "сейчас; можно «погода на завтра» и «погода в Казани»"),
    ("«скриншот»", "экран, где мышка; «скриншот первого экрана», «двух экранов»"),
    ("«нажми энтер»", "любая клавиша или сочетание: «нажми контрол эс»; «бэкспейс», «капс», «эф пять» "
     "можно и без «нажми»"),
    ("«напиши …»", "печатает там, где стоит курсор; Enter не нажимает"),
    ("«найди в интернете …»", "ответ нейросети, нужен умный режим"),
    ("«спроси …»", "вопрос нейросети"),
    ("«громче» / «тише»", "громкость"),
    ("«выключи / включи звук»", "звук компьютера"),
    ("«который час»", "время"),
    ("«таймер на 10 минут»", "до 1000 часов, отсчёт виден в окошке; «отмени таймер»"),
    ("«напомни завтра в 9, что…»", "напоминание; «отмени напоминание»"),
    ("«создай папку … на диске Д»", "новая папка"),
    ("«выключи режим игры»", "снова показывает окошко таймера"),
    ("«начни / стоп запись»", "запись в OBS"),
    ("«начни / стоп трансляцию»", "эфир в OBS и страница канала"),
    ("«сколько я записываю?»", "сколько идёт запись в OBS"),
    ("«выключи режим записи»", "возвращает уведомления Windows"),
    ("«расскажи анекдот»", "анекдот"),
    ("«подбрось монетку» / «кинь кубик»", "с анимацией в главном окне"),
    ("«выключи / включи мониторы»", "гаснут только экраны, игра и запись идут"),
    ("«я пошёл спать»", "выключает звук и усыпляет компьютер, см. настройки"),
    ("«перезагрузи компьютер»", "спросит «Точно?»; за 10 секунд можно сказать «отмени»"),
    ("«выключи компьютер»", "сначала спросит «Точно?»"),
    ("«голосование»", "выбрать, что добавить в Джарвиса"),
    ("«что ты умеешь?»", "этот список")]

SHORT_HELP = ("Я открываю и закрываю программы, управляю браузером, музыкой и громкостью, "
              "делаю скриншоты, печатаю текст, ставлю таймеры и напоминания, "
              "рассказываю погоду и анекдоты. Полный список показал в окне")


class KeyNamed:
    """Вместо регулярного выражения: сказано только название клавиши, «бэкспейс»."""

    def search(self, command):
        return keyboard.single_key(command)


class MoreSkills:
    """Часть Assistant. Пользуется его say, ask, launch, settings и in_background."""

    def more_skills(self):
        return [
            (r"^((открой|покажи|включи|запусти) )?(голосовани\w*)$|^(хочу )?проголосова\w*$",
             self.open_poll),
            (r"\bнов\w+ вкладк|\b(открой|создай) вкладк", self.key_in_browser("ctrl+t")),
            (r"\bзакр\w+ (эту |текущую )?вкладк", self.key_in_browser("ctrl+w")),
            (r"\b(следующ\w+|друг\w+) вкладк", self.key_in_browser("ctrl+tab")),
            (r"\b(предыдущ|прошл)\w+ вкладк", self.key_in_browser("ctrl+shift+tab")),
            (r"^загугли\w*\b|^(найди|найти|поищи)\w* (мне )?(в |на )?(гугл\w*|google)\b"
             r"|^открой\w* (мне )?(в|на) (гугл\w*|google)\b",
             self.search_google),
            (r"^(найди|найти|поищи|включи|открой)\w* (мне )?(в|на) (ютуб|ютьюб|youtube)\w* \w",
             self.search_youtube),
            (rf"^(открой|открыть|включи|запусти|покажи|зайди)\w* (?!.*(стрим|трансляц)).*{TWITCH}",
             self.open_twitch),
            (r"^(открой|открыть|включи|запусти|покажи)\w* (мне )?(мой|свой|наш) "
             r"((ютуб|ютьюб) ?)?канал\w*", self.open_my_channel),
            (r"^(открой|включи|найди|запусти)\w* (мне )?(ютуб |ютьюб )?канал\b", self.open_channel),
            (rf"^(открой|включи|запусти|поставь|покажи)\w* (мне )?{ORDINAL} (видео|видос|ролик)\w*",
             self.open_video),
            (r"\b(пере|про)мота\w*", self.rewind),
            (r"^(поставь |нажми )?(на )?пауз\w*$|^продолж\w*( (музык|видео|песн)\w*)?$"
             r"|^(останови|включи|выключи) (музык|видео|песн)\w*$", self.play_pause),
            (r"^(включи |давай |поставь )?(дальше|следующ\w+( (трек|песн|видео|музык|ролик)\w*)?)$",
             self.next_track),
            (r"^(включи |давай |поставь )?(назад|(предыдущ|прошл)\w+"
             r"( (трек|песн|видео|музык|ролик)\w*)?)$", self.previous_track),
            (r"\b(сохран|запиш|сдела)\w* (\w+ )?клип", self.save_clip),
            (r"\bпогод\w*|\bсколько (сейчас )?градус", self.tell_weather),
            (r"\bскрин ?шот\w*|\bскрин\b|\bснимок экрана", self.take_screenshot),
            (PRESS, self.press_keys),
            (KeyNamed(), self.press_keys),
            (r"\bчто ты (умеешь|можешь)|\bкакие .*команды|^помощь$|^помоги$", self.show_help)]

    # --- Браузер ---

    def key_in_browser(self, keys):
        def do(command):
            if not browser.press(keys):
                self.say("Не вижу открытого браузера")
        return do

    def search_google(self, command):
        text = re.sub(r"^загугли\w*|^\w+ (мне )?(в |на )?(гугл\w*|google)", "", command).strip()
        if text:
            self.open_page(f"в Гугле: {text}", browser.google(text), "Ищу {}")
        else:
            self.ask("Что найти?", lambda answer: self.open_page(
                f"в Гугле: {answer}", browser.google(answer), "Ищу {}"), free=True)

    def search_youtube(self, command):
        text = re.sub(r"^\w+ (мне )?(в|на) \w+", "", command).strip()
        self.open_page(f"на Ютубе: {text}", browser.youtube(text), "Ищу {}")

    def open_page(self, name, address, answer="Открываю {}"):
        self.say(answer.format(name) if self.launch(Page(name, address))
                 else "Не получилось открыть браузер")

    def open_twitch(self, command):
        """«Мой канал на Твиче», а «канал Buster на Твиче» ищет чужой."""
        other = re.search(rf"\bканал\w* (?!(на|в) )(.+?) (?:на |в )?{TWITCH}", command)
        if other:
            self.open_page(f"на Твиче: {other[2]}",
                           "https://www.twitch.tv/search?term=" + quote_plus(other[2]), "Ищу {}")
        elif self.settings["twitch"]:
            self.open_page("твой канал на Твиче",
                           f"https://www.twitch.tv/{self.settings['twitch']}")
        else:
            self.say("Впиши свой канал в настройках, поле «Twitch для стрима»")

    def open_my_channel(self, command):
        address = self.settings["my_channel"]
        if not address and self.settings["youtube"]:
            address = f"https://www.youtube.com/@{self.settings['youtube']}"
        if address:
            self.open_page("твой канал", address)
        else:
            self.say("Впиши ссылку на свой канал в настройках, поле «Мой канал»")

    def open_channel(self, command):
        name = re.sub(r"^.*?\bканал\w*", "", command, count=1).strip()
        name = re.sub(r"\s*\b(на|в) (ютуб|ютьюб)\w*$", "", name)
        if not name:
            self.ask("Какой канал открыть?", lambda answer: self.open_channel(f"канал {answer}"),
                     free=True)
            return

        def find():
            try:
                return browser.find_channel(name)
            except requests.RequestException:
                return False

        def show(found):
            if found:
                self.open_page(f"канал {found[0]}", found[1])
            else:
                self.say(f"Не нашёл канал {name}" if found is None
                         else "YouTube не открывается, проверь интернет")
        self.in_background(find, show)

    def open_video(self, command):
        """«Открой второе видео» на главной YouTube или в поиске."""
        word = re.search(ORDINAL, command)["n"]
        number = next((i for i, start in enumerate(ORDER) if word.startswith(start)
                       and "дцат" not in word), None)
        if number is None:
            self.say("Я открываю только первые десять видео")
            return

        def done(result):
            if result != "ok":
                self.say({"no video": "Такого видео нет",
                          "no page": "Сначала открой главную или поиск на Ютубе"}[result])
        self.in_background(lambda: browser.open_video(number), done)

    # --- Музыка и видео ---

    def play_pause(self, command):
        keyboard.press(["play"])

    def next_track(self, command):
        self.skip(True)

    def previous_track(self, command):
        self.skip(False)

    def skip(self, forward):
        if not browser.skip(forward):
            self.say("Не могу переключить. Если это видео на Ютубе, открой его вкладку")

    def rewind(self, command):
        words = command.split()
        seconds = next((value for value in (rt.read_duration(words, i)[0]
                                            for i in range(len(words))) if value), REWIND)
        if any(word in ("назад", "обратно") for word in words):
            seconds = -seconds
        if not browser.rewind(seconds):
            self.say("Не вижу, что перемотать. Сначала включи видео")

    def save_clip(self, command):
        keys = keyboard.split_keys(self.settings["clip_keys"])
        if not keys:
            self.say("Сочетание клавиш для клипа не задано, проверь настройки")
        elif keyboard.press(keys):
            self.say("Нажал сохранение клипа")
        else:
            self.say(self.why_not_pressed())

    # --- Погода ---

    def tell_weather(self, command):
        tomorrow = "завтра" in command.split()
        place = re.search(r"\bпогод\w* .*?\b(?:в|во) (?:городе )?([а-яё -]+?)"
                          r"(?: на завтра| завтра| сейчас| сегодня)?$", command)
        city = self.settings["city"]

        def find():
            try:
                if place:
                    return weather.tell(weather.nominative(place[1]), tomorrow)
                return weather.tell(city, tomorrow)
            except weather.WeatherError as error:
                return str(error)
        self.in_background(find, self.say)

    # --- Скриншоты ---

    def take_screenshot(self, command):
        areas = screenshots.screens()
        words = command.split()
        number = next((n for word in words for start, n in SCREEN_NUMBERS.items()
                       if word.startswith(start)), None)
        if re.search(r"\b(двух|обоих|оба|всех|все|трех|трёх) ", command + " "):
            which, name = "all", "всех экранов"
        elif number is None:
            which, name = screenshots.under_mouse(), "экрана"
        elif number >= len(areas):
            self.say(f"Такого экрана нет, подключено экранов: {len(areas)}")
            return
        else:
            which, name = number, f"экрана {number + 1}"
        try:
            path = screenshots.take(which, self.settings["screenshots"])
        except (OSError, screenshots.mss.ScreenShotError):
            self.say("Не получилось сохранить скриншот, проверь папку в настройках")
            return
        self.say(f"Скриншот {name} готов")
        self.explain(f"Скриншот сохранён: {path}")

    # --- Клавиатура ---

    @staticmethod
    def knows_keys(command):
        text = re.sub(PRESS, "", command)
        return not text or bool(keyboard.keys_from_speech(text))

    def press_keys(self, command):
        text = re.sub(PRESS, "", command)
        if not text:
            self.ask("Какую клавишу нажать?", lambda answer: self.press_keys(f"нажми {answer}"))
            return
        keys = keyboard.keys_from_speech(text)
        if not keys:
            self.say(f"Не знаю клавишу {text}")
        elif not keyboard.press(keys):
            self.say(self.why_not_pressed())

    def type_words(self, command):
        text = re.sub(r"^\w+\s*", "", command)
        if not text:
            self.ask("Что написать?", lambda answer: self.type_words(f"напиши {answer}"), free=True)
        elif not keyboard.type_text(text):
            self.say(self.why_not_pressed())

    @staticmethod
    def why_not_pressed():
        return "В своих окнах я клавиши не нажимаю" if keyboard.in_own_window() \
            else "Windows не дала нажать клавиши в этой программе"

    # --- Голосование ---

    def open_poll(self, command):
        def show(result):
            state, found = result
            if state == "open":
                self.show_poll(found)
                self.say("Открываю голосование")
            else:
                self.say({"voted": "Ты уже проголосовал, спасибо",
                          "none": "Сейчас голосований нет",
                          "offline": "Нет интернета, голосование не открыть"}[state])
        self.in_background(poll.look, show)

    # --- Помощь ---

    def show_help(self, command):
        self.show_commands()
        self.say(SHORT_HELP)
