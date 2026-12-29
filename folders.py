"""Создание папок по голосовой команде. Ничего не удаляет и не перезаписывает."""
import ctypes
import os
import re
import string

# Как могут прозвучать буквы дисков
LETTERS = {"B": "б бэ би", "C": "с си цэ це ц эс сэ се", "D": "д дэ де ди", "E": "е э и йе",
           "F": "ф эф еф", "G": "г гэ же жэ джи ж", "H": "х аш ха эйч", "I": "ай",
           "J": "джей йот", "K": "к ка кей", "L": "л эль эл", "M": "м эм", "N": "н эн",
           "O": "о оу", "P": "п пэ пи", "Q": "ку", "R": "р эр ар", "S": "ш",
           "T": "т тэ ти", "U": "у ю", "V": "в вэ ви", "W": "дабл", "X": "икс",
           "Y": "игрек", "Z": "з зет зэт"}
LETTER_OF = {sound: letter for letter, sounds in LETTERS.items() for sound in sounds.split()}
FIXED, REMOVABLE = 3, 2


def root_of(letter):
    return f"{letter}:\\"


def list_disks():
    """Буквы дисков и флешек, которые сейчас есть на компьютере."""
    kernel32 = ctypes.windll.kernel32
    mask = kernel32.GetLogicalDrives()
    return [letter for number, letter in enumerate(string.ascii_uppercase)
            if mask >> number & 1
            and kernel32.GetDriveTypeW(root_of(letter)) in (FIXED, REMOVABLE)
            and os.path.isdir(root_of(letter))]


def letter_of(sound):
    """Буква по звучанию. «Бэ» почти всегда ослышка: если диска B нет, это «дэ»."""
    letter = LETTER_OF.get(sound)
    return "D" if letter == "B" and "B" not in list_disks() else letter


def default_disk(chosen):
    """Диск из настроек, а если его не выбирали, то диск с Windows."""
    return chosen or os.environ.get("SystemDrive", "C:")[0].upper()


def letter_from(words):
    """Буква диска из ответа вроде «дэ» или «на диске си»."""
    words = [w for w in words if w not in ("на", "диск", "диске", "диски", "диска")]
    return letter_of(words[0]) if len(words) == 1 else None


def parse(text):
    """Разбирает «создай папку видео на диске дэ».

    Возвращает (название, буква). Буква: None, если диск не назван,
    и "?", если назван, но не расслышан.
    """
    # «видео на диске» модель слышит как «виде она диски»
    text = re.sub(r"(\w) она (диск\w*)", r"\1о на \2", text)
    text = re.sub(r"\bвиде\b", "видео", text)
    text = re.sub(r" на скис\b", " на диске с", text)
    text = re.sub(r" надеюсь к\w*$", " на диске", text)
    # «на дискеце», «на дитске це»: буква слиплась или слово исказилось
    text = re.sub(r" на ди\w?ск[еи]([а-я]{1,2})$", r" на диске \1", text)
    text = re.sub(r" на дит?с?к[еи]? ", " на диске ", text)
    # «на десять д», «на дест цэ»: так тоже слышится «на диске»
    text = re.sub(r" на д[еи]с\w* (\w{1,3})$",
                  lambda m: f" на диске {m[1]}" if m[1] in LETTER_OF else m[0], text)
    letter = None
    disk = re.search(r"\bна диск\w*(?: (?!папк)(\w+))?", text)
    if disk:
        letter = letter_of(disk[1]) or "?"
        text = " ".join((text[:disk.start()] + text[disk.end():]).split())
    name = re.search(r"\bпапк\w*\s*(.*)", text)
    name = name[1] if name else ""
    return re.sub(r"^(с названием|под названием|с именем|по имени)\s+", "", name).strip(), letter


def create(name, letter):
    """Создаёт папку и возвращает, что ответить."""
    disks = list_disks()
    if letter not in disks:
        return f"Диска {letter} нет. Есть: {', '.join(disks)}"
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip(" .")
    if not name:
        return "Не понял название папки"
    try:
        os.mkdir(os.path.join(root_of(letter), name))
    except FileExistsError:
        return f"Папка {name} на диске {letter} уже есть"
    except OSError:
        return f"Не получилось создать папку на диске {letter}"
    return f"Создал папку {name} на диске {letter}"
