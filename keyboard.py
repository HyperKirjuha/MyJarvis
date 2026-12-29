"""Нажимает клавиши и печатает текст в том окне, которое сейчас активно."""
import ctypes
import os
import re
import time
from ctypes import wintypes
from difflib import SequenceMatcher

from programs import sound_key

user32 = ctypes.WinDLL("user32")
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
KEY_UP, UNICODE, SCANCODE, EXTENDED = 2, 4, 8, 1

# Название клавиши: код Windows
CODES = {"enter": 0x0D, "space": 0x20, "esc": 0x1B, "tab": 0x09, "backspace": 0x08,
         "delete": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23,
         "pageup": 0x21, "pagedown": 0x22, "left": 0x25, "up": 0x26, "right": 0x27,
         "down": 0x28, "shift": 0x10, "ctrl": 0x11, "alt": 0x12, "win": 0x5B,
         "printscreen": 0x2C, "pause": 0x13,
         "+": 0xBB, "-": 0xBD, ",": 0xBC, ".": 0xBE, "/": 0xBF, "`": 0xC0,
         "[": 0xDB, "]": 0xDD, "\\": 0xDC, ";": 0xBA, "'": 0xDE,
         "capslock": 0x14, "numlock": 0x90, "scrolllock": 0x91, "menu": 0x5D,
         "=": 0xBB, "*": 0x6A,
         "next track": 0xB0, "previous track": 0xB1, "play": 0xB3}
CODES |= {f"f{n}": 0x6F + n for n in range(1, 25)}
CODES |= {c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"}
# Так те же клавиши называет поле «Сохранить клип» в настройках
ALIASES = {"pgup": "pageup", "pgdown": "pagedown", "pgdn": "pagedown", "ins": "insert",
           "del": "delete", "return": "enter", "print": "printscreen", "escape": "esc",
           "control": "ctrl", "meta": "win"}
MODIFIERS = {"shift", "ctrl", "alt", "win"}
EXTENDED_KEYS = {"delete", "insert", "home", "end", "pageup", "pagedown", "left", "up",
                 "right", "down", "win", "menu", "numlock", "printscreen", "next track", "previous track", "play"}

# Как клавиши называют вслух. Проверяются по порядку, как регулярные выражения
SPOKEN = [
    (r"эн?тер\w*|ин?тер|энт[ияе]|инти|ввод|return", "enter"), (r"пробел\w*|спейс", "space"),
    (r"эс?кейп\w*|искейп|эскейб|эск|и?ск[иеэ][йпяб]*|иск[иеэ]|выход|escape|отмена", "esc"), (r"таб\w*|тап|так", "tab"),
    (r"(бэ?к|бак|бег|пэк|без) ?(с?пейс|спэйс|спайс|спец)\w*|бекспейс\w*|забой|стереть|сотри|"
     r"быкспис|удал[ия]|удари|back space", "backspace"),
    (r"д[еиэ]л[иеэ]т\w*|удалить|удаление|дел", "delete"), (r"[иэ]н?с[еэ]р?п?т\w*|вставка|insert", "insert"),
    (r"[хк]оу?[мн]|холм|хоу?|хум?|кхлм|домой|(в |на )?начало|начала|home", "home"),
    (r"[эе]?н[дт]|(в |на )?кон[еи]ц|конца|end", "end"),
    (r"п[еэ]йдж ?ап|страниц\w* вве?р?х?|page up", "pageup"),
    (r"п[еэ]йдж ?да\w+|страниц\w* вниз|page down", "pagedown"),
    (r"влево|лев\w+|налево", "left"), (r"вправ[оа]|прав\w+|направо", "right"),
    (r"вверх|верх|наверх", "up"), (r"вниз|низ", "down"),
    (r"ш[иы]фт\w*", "shift"), (r"контрол\w*|к[оа]нтр[оа]л\w*|control", "ctrl"),
    (r"альт\w*|аль", "alt"), (r"вин\w*|виндовс|пуск|windows", "win"),
    (r"кадс|какс|кас|к[аеэ]пс\w*( ?(л[оа][кг]\w*|ок))?|caps( lock)?", "capslock"),
    (r"н[ау]м\w*( ?л[оа][кг]\w*)?|num lock", "numlock"),
    (r"скрол\w*( ?л[оа][кг]\w*)?|scroll lock", "scrolllock"),
    (r"меню|контекстн\w+", "menu"), (r"принт ?скрин\w*|print screen", "printscreen"),
    (r"пауз\w*", "pause"), (r"равно", "="), (r"звездочк\w+|умножить", "*"),
    (r"плюс", "+"), (r"минус|дефис", "-"), (r"запят\w+", ","), (r"точк\w+", "."),
    (r"слэш|слеш", "/"), (r"тильд\w+", "`"),
    # Английские буквы, как их называют по-русски
    (r"эй", "a"), (r"би|бэ|б", "b"), (r"си|цэ|ц|с", "c"), (r"ди|дэ|д", "d"), (r"и", "e"),
    (r"эф", "f"), (r"джи|гэ", "g"), (r"эйч|аш", "h"), (r"ай", "i"), (r"джей", "j"),
    (r"кей|ка", "k"), (r"эль|эл", "l"), (r"эм", "m"), (r"эн", "n"), (r"оу|о", "o"),
    (r"пи|пэ", "p"), (r"кью|ку", "q"), (r"ар|эр", "r"), (r"эс", "s"), (r"ти|тэ", "t"),
    (r"ю|у", "u"), (r"ви|вэ|в", "v"), (r"дабл ?ю|дубль ?вэ", "w"), (r"икс", "x"),
    (r"уай|вай|игрек", "y"), (r"зед|зэт|зет|з", "z"), (r"а", "a"), (r"е", "e")]
# «Пейдж ап» и «PG up» слышатся как «пэй шап», «пиджак», «пи джей ап», «пич даун»
_PAGE = r"[пб]?[лн]?[еэи][йн]?(дж|тч|ч|ш|ж|д|т)+[еиэй]*[тп]?"
PAGE_UP = re.compile(rf"с?(п{_PAGE[5:]}|п[лн]?[еэ]й?|пг|pg|page)(ап|ак|а|up)|ап")
PAGE_DOWN = re.compile(rf"({_PAGE}|п[лн]?[еэ]й?|пг|pg|page)(да[ув]н|дан|доун|down|dn)|даун"
                       r"|п[еэи]й?(дж|ч|ш|ж)да")
# Клавиши, которые можно назвать без слова «нажми»
ALONE = {"enter", "space", "esc", "tab", "backspace", "delete", "capslock", "shift",
         "pageup", "pagedown", "home", "end", "insert"} \
    | {f"f{n}" for n in range(1, 13)}
# А эти обычные слова без «нажми» клавишами не считаются
ONLY_AFTER_PRESS = {"конца", "начала", "домой", "вставка", "ком", "кон", "хо", "ху", "хон"}
# «Шифтэнд», «альт пейч ап»: сначала отделяем то, что удерживают
HOLD = re.compile(r"(?:(?P<shift>ши[фсв]т?)|(?P<ctrl>к[оа]нтр[оа]ль?|control|ctrl)|(?P<alt>а[лтву]ь?т?|alt)"
                  r"|(?P<win>виндовс|вин)) ?(?P<rest>.{2,})")
# С чем сравнивать, если название услышано с ошибкой
NAMES = {"энтер": "enter", "пробел": "space", "эскейп": "esc", "бэкспейс": "backspace",
         "делит": "delete", "капслок": "capslock", "контрол": "ctrl", "инсерт": "insert",
         "принтскрин": "printscreen", "пейджап": "pageup", "пейдждаун": "pagedown",
         "шифт": "shift", "нумлок": "numlock"}
NUMBERS = ("ноль один два три четыре пять шесть семь восемь девять десять одиннадцать "
           "двенадцать").split()


class _KeyInput(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class _Input(ctypes.Structure):
    # Windows ждёт размер самого большого вида ввода (мыши), отсюда добавка
    _fields_ = [("type", wintypes.DWORD), ("key", _KeyInput), ("rest", ctypes.c_byte * 8)]


def _send(*keys):
    """keys: (код, скан-код, флаги). Возвращает False, если Windows не разрешила."""
    events = (_Input * len(keys))(*[_Input(1, _KeyInput(vk, scan, flags, 0, 0))
                                    for vk, scan, flags in keys])
    return user32.SendInput(len(keys), events, ctypes.sizeof(_Input)) == len(keys)


def in_own_window():
    """Впереди окно самого Джарвиса. Туда он не печатает и клавиш не нажимает:
    иначе мог бы сам поменять настройки, например поле «Сохранить клип»."""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
    return pid.value == os.getpid()


def press(keys):
    """Нажимает сочетание: press("ctrl+t"), press(["alt", "f10"])."""
    if in_own_window():
        return False
    names = split_keys(keys) if isinstance(keys, str) else list(keys)
    done = True
    events = []
    for name in names:
        code = CODES[name]
        extended = EXTENDED if name in EXTENDED_KEYS else 0
        events.append((code, user32.MapVirtualKeyW(code, 0), extended))
    for event in events:
        done = _send(event) and done
    time.sleep(0.06)  # игры и ShadowPlay не замечают слишком быстрых нажатий
    for code, scan, flags in reversed(events):
        done = _send((code, scan, flags | KEY_UP)) and done
    return done


def split_keys(text):
    """«Alt+F10» -> ["alt", "f10"]. Пустой список, если сочетание непонятное."""
    names = [part.strip().lower() for part in re.split(r"\+(?=.)", text)]
    names = [ALIASES.get(name, name) for name in names if name != "num"]
    return names if text.strip() and all(name in CODES for name in names) else []


def type_text(text):
    """Печатает текст там, где стоит курсор. Раскладку переключать не нужно.

    Только текст: Enter и Tab не нажимает никогда, даже если они есть в строке.
    """
    if in_own_window():
        return False
    text = "".join(c for c in " ".join(text.split()) if c.isprintable())
    data = text.encode("utf-16-le")
    done = True
    for i in range(0, len(data), 2):
        code = int.from_bytes(data[i:i + 2], "little")
        done = _send((0, code, UNICODE), (0, code, UNICODE | KEY_UP)) and done
        time.sleep(0.004)
    return done


def keys_from_speech(text):
    """«контрол шифт эскейп» -> ["ctrl", "shift", "esc"]. None, если непонятно."""
    words = [w for w in text.lower().replace("ё", "е").split()
             if w not in ("клавишу", "клавиши", "кнопку", "на", "стрелку", "стрелка",
                          "стрелочку", "букву", "цифру", "и", "пожалуйста", "самый", "самое")
             or w == "и" and len(text.split()) == 1]
    held = HOLD.fullmatch(" ".join(words))
    if held:
        rest = keys_from_speech(held["rest"])
        if rest:
            return [next(k for k in ("shift", "ctrl", "alt", "win") if held[k])] + rest
    whole = "".join(words)
    if PAGE_UP.fullmatch(whole) or PAGE_DOWN.fullmatch(whole):
        return ["pagedown" if PAGE_DOWN.fullmatch(whole) else "pageup"]
    if 4 <= len(whole) <= 11 and whole[0] in "пб" and not _key(" ".join(words)):
        up, down = (_likeness(sound_key(whole), name) for name in ("пейджап", "пейдждаун"))
        if max(up, down) >= 0.6:
            return ["pageup" if up > down else "pagedown"]
    if words == ["опять"]:  # так слышится «эф пять»
        return ["f5"]
    if len(words) == 1 and words[0] in NUMBERS[10:]:  # таких цифр нет, а «эф» не расслышано
        return [f"f{NUMBERS.index(words[0])}"]
    words = re.sub(r"\b(а[лт]?[ьп]?т? ?та[бп]|алтап)\b", "альт таб", " ".join(words)).split()
    keys = []
    while words:
        if words[0] in ("эф", "ф", "f", "еф", "эв", "аф", "е", "э") and len(words) > 1:
            number = NUMBERS.index(words[1]) if words[1] in NUMBERS else \
                int(words[1]) if words[1].isdigit() else 0
            if 1 <= number <= 12:
                keys.append(f"f{number}")
                words = words[2:]
                continue
        for find in (_key, _similar_key):
            count = next((n for n in (2, 1) if len(words) >= n and find(" ".join(words[:n]))), 0)
            if count:
                keys.append(find(" ".join(words[:count])))
                words = words[count:]
                break
        else:
            return None
    return keys or None


def single_key(text):
    """Клавиша, названная без «нажми»: «бэкспейс», «капс лок». Иначе None."""
    if text in ONLY_AFTER_PRESS:
        return None
    keys = keys_from_speech(text)
    return keys[0] if keys and len(keys) == 1 and keys[0] in ALONE else None


def _key(word):
    if word in NUMBERS[:10]:
        return str(NUMBERS.index(word))
    if word.replace(" ", "") in CODES:
        return word.replace(" ", "")
    return next((key for pattern, key in SPOKEN if re.fullmatch(pattern, word)), None)


def _similar_key(word):
    """Самая похожая по звучанию клавиша: «бексвейс» -> backspace."""
    word = sound_key(word.replace(" ", ""))
    if len(word) < 4:
        return None
    best = max(NAMES, key=lambda name: _likeness(word, name))
    return NAMES[best] if _likeness(word, best) >= 0.72 else None


def _likeness(word, name):
    return SequenceMatcher(None, word, sound_key(name), autojunk=False).ratio()
