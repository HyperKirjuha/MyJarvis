"""Поиск программ по названию.

Собирает ярлыки из меню «Пуск» и с рабочего стола и ищет среди них тот,
чьё название ЗВУЧИТ похоже на сказанное. Ярлыки только читаются.
"""
import json
import os
import re
from collections import namedtuple
from difflib import SequenceMatcher
from pathlib import Path

import comtypes.client

import storage

NAMES_FILE = storage.CODE / "names.json"
MIN_SCORE = 0.78  # насколько похожим должно быть название (1.0 = точно такое же)

# Ярлыки, которые Джарвис никогда не открывает: удаление программ и т. п.
FORBIDDEN = re.compile(r"uninstall|unins\d|remove|удал|деинстал|setup|installer|"
                       r"установ", re.IGNORECASE)
FORBIDDEN_FOLDERS = {"administrative tools", "startup"}

# Слова, без которых программу обычно и называют
OPTIONAL_WORDS = {"app", "launcher", "player", "desktop", "microsoft", "google",
                  "windows", "for", "the", "software"}

# Как английские буквы примерно звучат по-русски (сначала длинные сочетания)
SOUNDS = [("sch", "ск"), ("tion", "шн"), ("igh", "ай"), ("sh", "ш"), ("ch", "ч"),
          ("ck", "к"), ("ph", "ф"), ("th", "т"), ("oo", "у"), ("ee", "и"),
          ("ea", "и"), ("qu", "кв"), ("ge", "дже"), ("ce", "се"), ("ci", "си"),
          ("a", "а"), ("b", "б"), ("c", "к"), ("d", "д"), ("e", "е"), ("f", "ф"),
          ("g", "г"), ("h", "х"), ("i", "и"), ("j", "дж"), ("k", "к"), ("l", "л"),
          ("m", "м"), ("n", "н"), ("o", "о"), ("p", "п"), ("q", "к"), ("r", "р"),
          ("s", "с"), ("t", "т"), ("u", "у"), ("v", "в"), ("w", "в"), ("x", "кс"),
          ("y", "и"), ("z", "з")]
DIGITS = dict(zip("0123456789", "ноль один два три четыре пять шесть семь восемь девять".split()))
# Буквы, которые на слух легко спутать, считаем одинаковыми
SIMILAR = str.maketrans("ёэыоюбвгджз", "ееиаупфктшс", "ьъй")

Program = namedtuple("Program", "name target sounds")
_targets = {}  # ярлык: какой файл он запускает


def latin_to_russian(text):
    """Примерно, как английское слово звучит по-русски: «Unity» -> «унити»."""
    text = text.lower()
    for letters, sound in SOUNDS:
        text = text.replace(letters, sound)
    return text


def sound_key(text):
    """Превращает название в запись «как звучит»: «Дискорд» -> «тискарт»."""
    text = latin_to_russian(text)
    text = "".join(f" {DIGITS[c]} " if c in DIGITS else c for c in text)
    text = re.sub(r"[^а-яё]", "", text).translate(SIMILAR)
    return re.sub(r"(.)\1+", r"\1", text)


def spoken_forms(name, nicknames):
    """Все варианты, как эту программу могут назвать вслух."""
    clean = re.sub(r"\(.*?\)|\b\d+(\.\w+)+|\b\d{2,}\b|['’]", "", name)
    words = re.findall(r"\w+", clean)
    short = [w for w in words if w.lower() not in OPTIONAL_WORDS]
    forms = [clean, " ".join(short), *nicknames.get(name.lower(), [])]
    return {key for key in map(sound_key, forms) if len(key) >= 2}


def load_nicknames():
    try:
        data = json.loads(NAMES_FILE.read_text(encoding="utf-8-sig"))
        return {name.lower(): list(forms) for name, forms in data.items()}
    except (OSError, ValueError, AttributeError, TypeError) as error:
        print(f"Внимание: не смог прочитать {NAMES_FILE.name}: {error}")
        return {}


def shortcut_target(path, wsh=None):
    """Какой файл запускает ярлык .lnk. Пустая строка, если узнать нельзя."""
    if not path.lower().endswith(".lnk"):
        return ""
    wsh = wsh or comtypes.client.CreateObject("WScript.Shell", dynamic=True)
    try:
        return wsh.CreateShortcut(path).TargetPath or ""
    except (OSError, AttributeError):
        return ""


def known_target(path):
    """То же, но быстро: помнит, что узнали при последнем чтении ярлыков."""
    if path not in _targets:
        _targets[path] = shortcut_target(path)
    return _targets[path]


def is_broken(path, wsh):
    """Ярлык остался, а самой программы уже нет (так бывает после обновлений)."""
    target = _targets[path] = shortcut_target(path, wsh)
    return bool(re.match(r"[A-Za-z]:\\", target)) and "?" not in target \
        and not os.path.exists(target)


def find_shortcuts():
    """Ярлыки из папок меню «Пуск» и рабочего стола: (название, что запускать)."""
    wsh = comtypes.client.CreateObject("WScript.Shell", dynamic=True)
    folders = wsh.SpecialFolders
    for place in ("Programs", "AllUsersPrograms", "Desktop", "AllUsersDesktop"):
        root = Path(folders.Item(place))
        on_desktop = "Desktop" in place
        for path in sorted(root.glob("*") if on_desktop else root.rglob("*")):
            inside = {part.lower() for part in path.relative_to(root).parts[:-1]}
            if path.suffix.lower() in (".lnk", ".url") and not inside & FORBIDDEN_FOLDERS \
                    and not is_broken(str(path), wsh):
                yield path.stem, str(path)


def find_store_apps():
    """Программы из Microsoft Store: у них нет обычных файлов-ярлыков."""
    shell = comtypes.client.CreateObject("Shell.Application", dynamic=True)
    items = shell.NameSpace("shell:AppsFolder").Items()
    for number in range(items.Count):
        item = items.Item(number)
        if "!" in item.Path:
            yield item.Name, "shell:AppsFolder\\" + item.Path


def find_programs():
    """Полный список программ, без повторов."""
    nicknames = load_nicknames()
    found = {}
    for source in (find_shortcuts, find_store_apps):
        try:
            for name, target in source():
                if not FORBIDDEN.search(name) and name.lower() not in found:
                    found[name.lower()] = Program(name, target, spoken_forms(name, nicknames))
        except (OSError, AttributeError) as error:
            print(f"Внимание: часть программ не прочиталась: {error}")
    return list(found.values())


def best_match(said, programs):
    """Самая похожая программа и оценка похожести. Программа None, если похожих нет."""
    said = sound_key(said)
    best, best_rank = None, (0, 0)
    for program in programs:
        for sound in program.sounds:
            score = SequenceMatcher(None, said, sound, autojunk=False).ratio()
            if len(said) >= 4 and sound.startswith(said):
                score = max(score, 0.9)  # назвали только начало: «портал»
            rank = (score, -len(sound))
            if rank > best_rank:
                best, best_rank = program, rank
    return (best if best_rank[0] >= MIN_SCORE else None), best_rank[0]


def find_by_name(name, programs):
    """Программа с точно таким названием, а если её нет, то самая похожая."""
    for program in programs:
        if program.name.lower() == name.lower():
            return program
    return best_match(name, programs)[0]


def launch(program):
    """Открывает программу так же, как двойной щелчок по ярлыку."""
    os.startfile(program.target)
