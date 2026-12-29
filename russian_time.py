"""Понимает время, сказанное словами: «десять минут», «во вторник в двадцать один час»."""
import re
from datetime import datetime, timedelta

ONES = {"ноль": 0, "один": 1, "одна": 1, "одну": 1, "одного": 1, "два": 2, "две": 2,
        "двух": 2, "три": 3, "трёх": 3, "четыре": 4, "пять": 5, "шесть": 6, "семь": 7,
        "восемь": 8, "девять": 9}
TEENS = {word: number for number, word in enumerate(
    "десять одиннадцать двенадцать тринадцать четырнадцать пятнадцать шестнадцать "
    "семнадцать восемнадцать девятнадцать".split(), 10)}
TENS = {"двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50, "шестьдесят": 60,
        "семьдесят": 70, "восемьдесят": 80, "девяносто": 90}
HUNDREDS = {"сто": 100, "двести": 200, "триста": 300, "четыреста": 400, "пятьсот": 500,
            "шестьсот": 600, "семьсот": 700, "восемьсот": 800, "девятьсот": 900}
ORDINALS = {word: number for number, word in enumerate(
    "первого второго третьего четвёртого пятого шестого седьмого восьмого девятого "
    "десятого одиннадцатого двенадцатого тринадцатого четырнадцатого пятнадцатого "
    "шестнадцатого семнадцатого восемнадцатого девятнадцатого двадцатого".split(), 1)}
ORDINALS["тридцатого"] = 30

MONTHS = ("января февраля марта апреля мая июня июля августа сентября октября "
          "ноября декабря").split()
WEEKDAYS = [("понедельник",), ("вторник",), ("среда", "среду"), ("четверг",),
            ("пятница", "пятницу"), ("суббота", "субботу"), ("воскресенье",)]
WEEKDAYS_IN = ["в понедельник", "во вторник", "в среду", "в четверг", "в пятницу",
               "в субботу", "в воскресенье"]

UNITS = [(1, r"секунд\w*", ("секунда", "секунды", "секунд")),
         (60, r"минут\w*", ("минута", "минуты", "минут")),
         (3600, r"час(а|ов|ик|у)?", ("час", "часа", "часов")),
         (86400, r"день|дня|дней|сутки|суток", ("день", "дня", "дней")),
         (604800, r"недел\w+", ("неделя", "недели", "недель"))]
# Утро, день, вечер, ночь: в какие часы переводить и что иметь в виду без точного часа
DAY_PARTS = {"утра": "morning", "утром": "morning", "дня": "day", "днём": "day",
             "вечера": "evening", "вечером": "evening", "ночи": "night", "ночью": "night"}
# Точная модель пишет «е» вместо «ё»: «четвертого», «днем»
for _table in (ONES, ORDINALS, DAY_PARTS):
    _table.update({word.replace("ё", "е"): value for word, value in _table.items()})
USUAL_HOUR = {"morning": 9, "day": 13, "evening": 19, "night": 23}


class TimeError(ValueError):
    """Время понято, но поставить его нельзя. Текст ошибки можно произнести."""


def plural(number, forms):
    """plural(5, ("минута", "минуты", "минут")) -> «5 минут»."""
    if number % 10 == 1 and number % 100 != 11:
        form = forms[0]
    elif number % 10 in (2, 3, 4) and number % 100 not in (12, 13, 14):
        form = forms[1]
    else:
        form = forms[2]
    return f"{number} {form}"


def number_words(number, feminine=False):
    """21 -> «двадцать один» (или «двадцать одна» минута)."""
    if number >= 10000:
        return " ".join(number_words(int(digit)) for digit in str(number))
    if number == 0:
        return "ноль"
    words = []
    thousands, number = divmod(number, 1000)
    if thousands:
        words.append(plural(thousands, ("тысяча", "тысячи", "тысяч"))
                     .replace(str(thousands), number_words(thousands, True)))
    for table in (HUNDREDS, TENS, TEENS):
        for word, value in table.items():
            if number >= value > 0 and (table is not TEENS or number < 20):
                size = {id(HUNDREDS): 100, id(TENS): 10}.get(id(table), 100)
                if number // size * size == value or table is TEENS and number == value:
                    words.append(word)
                    number -= value
                    break
    if number:
        ones = "один два три четыре пять шесть семь восемь девять".split()
        words.append({1: "одна", 2: "две"}.get(number) if feminine and number < 3
                     else ones[number - 1])
    return " ".join(words)


def ordinal_words(number):
    """25 -> «двадцать пятого»."""
    for word, value in ORDINALS.items():
        if value == number:
            return word
    return f"{number_words(number // 10 * 10)} {ordinal_words(number % 10)}"


def year_words(year):
    """2027 -> «две тысячи двадцать седьмого»."""
    return f"две тысячи {ordinal_words(year % 100)}" if 2000 < year < 2100 else str(year)


def clock_words(hour, minute):
    """9:05 -> «девять ноль пять»."""
    minutes = "ноль ноль" if minute == 0 else number_words(minute)
    if 0 < minute < 10:
        minutes = "ноль " + minutes
    return f"{number_words(hour)} {minutes}"


def word_at(words, i):
    return words[i] if 0 <= i < len(words) else ""


def read_number(words, i):
    """Число, начиная со слова i: (значение, следующее слово) или (None, i)."""
    total, part, limit, start = 0, 0, 1000, i
    while i < len(words):
        word = words[i]
        if word.startswith("тысяч") and total == 0:
            total, part, limit = (part or 1) * 1000, 0, 1000
        elif word in HUNDREDS and limit > 100:
            part, limit = part + HUNDREDS[word], 100
        elif word in TENS and limit > 10:
            part, limit = part + TENS[word], 10
        elif word in TEENS and limit > 10:
            part, limit = part + TEENS[word], 0
        elif word in ONES and limit > 1:
            part, limit = part + ONES[word], 0
        else:
            break
        i += 1
    return (total + part, i) if i > start else (None, start)


def read_ordinal(words, i):
    """«двадцать пятого» -> 25."""
    if word_at(words, i) in ORDINALS:
        return ORDINALS[words[i]], i + 1
    tens = TENS.get(word_at(words, i))
    last = ORDINALS.get(word_at(words, i + 1), 99)
    return (tens + last, i + 2) if tens and last < 10 else (None, i)


def read_unit(words, i):
    for seconds, pattern, _ in UNITS:
        if re.fullmatch(pattern, word_at(words, i)):
            return seconds
    return None


def read_duration(words, i=0):
    """Длительность в секундах: (секунды, следующее слово) или (None, i)."""
    total, start = 0, i
    while i < len(words):
        j = i + 1 if words[i] == "и" and total else i
        word, amount = word_at(words, j), None
        if word in ("полчаса", "получаса"):
            total, i = total + 1800, j + 1
            continue
        if word in ("пол", "половину"):
            amount, j = 0.5, j + 1
        elif word in ("полтора", "полторы"):
            amount, j = 1.5, j + 1
        elif read_unit(words, j):
            amount = 1
        else:
            amount, j = read_number(words, j)
            if amount is not None and words[j:j + 2] == ["с", "половиной"]:
                amount, j = amount + 0.5, j + 2
        if amount is None:
            break
        unit = read_unit(words, j)
        if unit is None:
            if total and total % 3600 == 0 and amount < 60 and j == len(words):
                total, i = total + amount * 60, j  # «час тридцать»
            break
        total, i = total + amount * unit, j + 1
    return (round(total), i) if i > start else (None, start)


def say_duration(seconds):
    """5400 -> «1 час 30 минут». Дни не выделяем: таймер считают в часах."""
    parts = []
    for size, _, forms in reversed(UNITS[:3]):
        amount, seconds = divmod(seconds, size)
        if amount:
            parts.append(plural(amount, forms))
    return " ".join(parts)


def say_moment(when):
    """«во вторник, 29 декабря, в 21:00»."""
    year = f" {when.year} года" if when.year != datetime.now().year else ""
    return (f"{WEEKDAYS_IN[when.weekday()]}, {when.day} {MONTHS[when.month - 1]}{year}, "
            f"в {when:%H:%M}")


def _to_24(hour, part):
    if part == "morning" and hour == 12 or part == "night" and hour == 12:
        return 0
    if part == "day" and hour <= 6 or part == "evening" and 3 < hour < 12 \
            or part == "night" and 9 <= hour < 12:
        return hour + 12
    return hour


class Moment:
    """Разбирает слова и запоминает, какие из них были про время."""

    def __init__(self, words):
        self.words = words
        self.used = set()
        self.after = None    # «через два часа», в секундах
        self.days = None     # сегодня = 0, завтра = 1
        self.weekday = self.next_week = None
        self.date = None     # (день, месяц или None, год или None)
        self.time = None     # (часы, минуты)
        self.part = None     # утро, день, вечер, ночь
        i = 0
        while i < len(words):
            end = self.read(i)
            if end > i:
                self.used.update(range(i, end))
            i = max(end, i + 1)
        if self.time and self.part:
            self.time = (_to_24(self.time[0], self.part), self.time[1])
        elif self.part and self.has_day():
            self.time = (USUAL_HOUR[self.part], 0)

    def has_day(self):
        return self.days is not None or self.weekday is not None or self.date is not None

    def found(self):
        return bool(self.after or self.has_day() or self.time)

    def read(self, i):
        """Пробует понять слова с номера i. Возвращает, где они закончились."""
        words, word = self.words, self.words[i]
        if word == "через" and self.after is None:
            seconds, end = read_duration(words, i + 1)
            if seconds:
                self.after = seconds
                return end
        if word == "на" and word_at(words, i + 1) in ("сегодня", "завтра", "послезавтра"):
            return i + 1  # «на завтра»: само «завтра» прочитаем следующим шагом
        if word in ("сегодня", "завтра", "послезавтра") and not self.has_day():
            self.days = ("сегодня", "завтра", "послезавтра").index(word)
            return i + 1
        if word in ("утром", "днём", "днем", "вечером", "ночью") and self.part is None:
            self.part = DAY_PARTS[word]
            return i + 1

        start = i + 1 if word in ("в", "во", "к", "на") else i
        j = start
        following = word_at(words, j).startswith("следующ")
        if following or word_at(words, j) in ("этот", "эту", "это", "ближайший", "ближайшую"):
            j += 1
        for number, forms in enumerate(WEEKDAYS):
            if word_at(words, j) in forms and not self.has_day():
                self.weekday, self.next_week = number, following
                return j + 1

        day, j = read_ordinal(words, start)
        if day and not self.has_day():
            if word_at(words, j) in MONTHS:
                month = MONTHS.index(words[j]) + 1
                year, end = self.read_year(j + 1)
                self.date = (day, month, year)
                return end
            if word_at(words, j) == "числа":
                self.date = (day, None, None)
                return j + 1
        return self.read_time(i, start) if self.time is None else i

    def read_year(self, i):
        if word_at(self.words, i) in ("две", "два") and \
                word_at(self.words, i + 1).startswith("тысяч"):
            year, end = read_ordinal(self.words, i + 2)
            if year:
                return 2000 + year, end + (word_at(self.words, end) == "года")
        return None, i

    def read_time(self, i, start):
        words = self.words
        if start > i and word_at(words, start) in ("полдень", "полночь"):
            self.time = (12, 0) if words[start] == "полдень" else (0, 0)
            return start + 1
        half = re.fullmatch(r"пол(\w+)", word_at(words, start))
        if word_at(words, start) in ("половине", "половину", "пол"):
            hour, j = read_ordinal(words, start + 1)
        elif half and half[1] in ORDINALS:
            hour, j = ORDINALS[half[1]], start + 1
        else:
            hour = None
        if hour and hour <= 12:
            self.time = ((hour - 1) or 12, 30)
            return self.read_part(j)

        hour, j = read_number(words, start)
        if hour is None and start > i and word_at(words, start) == "час":
            hour = 1
        if hour is None or hour > 23:
            return i
        said_hour = re.fullmatch(r"час(а|ов)?", word_at(words, j)) is not None
        j += said_hour
        if word_at(words, j) == "ровно":
            j += 1
        minute, k = read_number(words, j)
        if minute == 0 and k < len(words):  # «ноль пять» читается как два числа
            more, end = read_number(words, k)
            if more is not None and more < 10:
                minute, k = more, end
        if minute is not None and minute < 60:
            j = k + word_at(words, k).startswith("минут")
        else:
            minute = 0
        end = self.read_part(j)
        if start == i and not said_hour and end == j:
            return i  # просто число без «в», «часов» или «вечера»
        self.time = (hour, minute)
        return end

    def read_part(self, i):
        if word_at(self.words, i) in ("утра", "дня", "вечера", "ночи"):
            self.part = DAY_PARTS[self.words[i]]
            return i + 1
        return i

    def resolve(self, now):
        """Точные дата и время. None, если сказан день, но не сказано время."""
        if self.after and not self.time:
            return now.replace(microsecond=0) + timedelta(seconds=self.after)
        if not self.time:
            return None
        clock = dict(hour=self.time[0], minute=self.time[1], second=0, microsecond=0)
        today = now.replace(**clock)
        if self.after:
            return today + timedelta(days=self.after // 86400)
        if self.date:
            return self.resolve_date(now, clock)
        if self.weekday is not None:
            when = today + timedelta(days=(self.weekday - now.weekday()) % 7)
            if self.next_week and when.isocalendar()[:2] == now.isocalendar()[:2] \
                    or when <= now:
                when += timedelta(days=7)
            return when
        if self.days is None:
            return today if today > now else today + timedelta(days=1)
        when = today + timedelta(days=self.days)
        if when <= now:
            raise TimeError("Это время уже прошло")
        return when

    def resolve_date(self, now, clock):
        day, month, year = self.date
        for step in range(60):  # ищем ближайшую подходящую дату в будущем
            if month:
                y, m = (year or now.year + step), month
            else:
                y, m = now.year + (now.month - 1 + step) // 12, (now.month - 1 + step) % 12 + 1
            try:
                when = datetime(y, m, day, clock["hour"], clock["minute"])
            except ValueError:
                when = None
            if when and when > now:
                return when
            if year:
                raise TimeError("Это время уже прошло" if when else "Такой даты нет")
        raise TimeError("Такой даты нет")


def split_reminder(words):
    """Делит «завтра в девять что пора спать» на время и текст напоминания."""
    if "что" in words:
        cut = words.index("что")
        moment = Moment(words[:cut])
        if moment.found():
            return moment, " ".join(words[cut + 1:])
    moment = Moment(words)
    rest = [w for i, w in enumerate(words) if i not in moment.used]
    while rest and rest[0] in ("мне", "нам", "что", "чтобы", "пожалуйста", "о", "том", "про"):
        rest.pop(0)
    return moment, " ".join(rest)
