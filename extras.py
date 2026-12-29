"""Мелочи: приветствие, «спасибо», монетка, кубик, сон, мониторы, режим записи."""
import re
import secrets
import time
from datetime import datetime, timedelta

import obs
import quiet
import russian_time as rt
import storage
import system

LONG_AWAY = timedelta(days=3)  # после такого перерыва «Давно не виделись»
RESTART_DELAY = 10             # секунд, чтобы передумать
COIN = {"heads": "Орёл", "tails": "Решка"}
NUMBERS = ("", "один", "два", "три", "четыре", "пять", "шесть")
CANCEL = re.compile(r"(отмени|отменить|отмена|отменяй|стоп|стой|нет|не надо|не перезагружай)"
                    r"( перезагрузк\w*| перезапуск| пожалуйста| компьютер)*")


class ExtraSkills:
    """Часть Assistant. show_throw показывает бросок и говорит, сколько он длится."""

    def extra_skills(self):
        return [
            (r"^(\w+ )?(спасибо|спасибочки|благодар\w+)\b", self.welcome),
            (r"\bмонет(к|о|у|ы)\w*", self.toss_coin),
            (r"\b(кин|брос|подбрось|подкин|кида)\w* (\w+ )?(куби|кост)\w*|^кубик$",
             self.roll_dice),
            (r"\b(пош[её]л|пошла|пойду|иду|ложусь|лягу|пора) (\w+ )?спать\b|^спокойной ночи",
             self.go_to_sleep),
            (r"\b(выключ|отключ|погаси|выруб)\w* (\w+ )?(монитор|экран)\w*", self.screens_off),
            (r"\b(включ|верни|зажги)\w* (\w+ )?(монитор|экран)\w*", self.screens_on),
            (r"\bсколько .*(записыва|пишу|пиш[её]т|запис)", self.tell_recording_time),
            (r"\b(выключ|отключ|заверши|законч|останов|выйди)\w* (из )?режим\w* запис\w*",
             self.leave_recording_mode)]

    # --- Приветствие и вежливость ---

    def greet(self, with_windows):
        """Здоровается при запуске. with_windows: запустился вместе с Windows."""
        now = datetime.now()
        try:
            used = datetime.fromisoformat(storage.load_state()["last_used"])
        except (KeyError, TypeError, ValueError):
            used = None  # самый первый запуск
        if used and now - used > LONG_AWAY:
            text = "Давно не виделись"
        elif with_windows or used is None:
            text = "Доброе утро" if 5 <= now.hour < 12 else \
                "Добрый день" if 12 <= now.hour < 18 else "Добрый вечер"
        else:
            text = "Снова на связи"
        self.remember_use()
        self.say(text)

    def remember_use(self):
        """Запоминает, когда Джарвисом пользовались, но не чаще раза в минуту."""
        if time.monotonic() - self.use_saved > 60:
            self.use_saved = time.monotonic()
            storage.save_state(last_used=datetime.now().isoformat(timespec="seconds"))

    def welcome(self, command):
        self.say("Всегда пожалуйста")

    # --- Монетка и кубик ---

    def toss_coin(self, command):
        side = self.settings["prank_coin"] if self.settings["prank"] else None
        self.throw("coin", side if side in COIN else secrets.choice(list(COIN)))

    def roll_dice(self, command):
        number = self.settings["prank_dice"] if self.settings["prank"] else None
        self.throw("dice", number if number in range(1, 7) else secrets.randbelow(6) + 1)

    def throw(self, kind, result):
        text = COIN[result] if kind == "coin" else f"Выпало {NUMBERS[result]}"
        self.after(self.show_throw(kind, result) or 0, lambda: self.say(text))

    # --- Спать ---

    def go_to_sleep(self, command):
        if self.settings["night"] == "off":
            self.ask("Точно?", self.turn_off_for_night)
        elif obs.is_recording():
            self.ask("Идёт запись, она прервётся. Точно?", lambda answer: self.fall_asleep()
                     if self.agreed(answer) else self.say("Хорошо, не буду"))
        else:
            self.fall_asleep()

    def fall_asleep(self):
        self.say("Спокойной ночи")
        system.set_mute(True)
        if not system.suspend():
            self.explain("Windows не дала уснуть. Проверь, включён ли спящий режим")

    def turn_off_for_night(self, answer):
        if not self.agreed(answer):
            self.say("Хорошо, не буду")
            return
        self.say("Спокойной ночи")
        system.set_mute(True)
        system.shut_down(False)

    # --- Перезагрузка с отсчётом ---

    def ask_restart(self, command):
        self.ask("Точно? Несохранённое пропадёт", self.plan_restart)

    def plan_restart(self, answer):
        if not self.agreed(answer):
            self.say("Хорошо, не буду")
            return
        self.say(f"Перезагружаю через {RESTART_DELAY} секунд. Чтобы остановить, скажи «отмени»")
        self.restart_at = time.monotonic() + RESTART_DELAY

    def cancels_restart(self, texts):
        """«Отмени» во время отсчёта, с именем или без."""
        if self.restart_at is None or not any(CANCEL.fullmatch(text) for text in texts):
            return False
        self.restart_at = None
        self.say("Перезагрузку отменил")
        return True

    def check_restart(self):
        if self.restart_at is not None and time.monotonic() >= self.restart_at:
            self.restart_at = None
            system.shut_down(True)

    # --- Мониторы ---

    def screens_off(self, command):
        self.say("Выключаю мониторы")
        system.screens_off()
        self.dark_since = (time.monotonic(), system.last_input())

    def screens_on(self, command):
        self.dark_since = None
        system.screens_on()
        self.say("Включаю мониторы")

    def check_screens(self):
        """Мышку тронули, экраны загорелись: компьютеру снова можно засыпать самому."""
        if self.dark_since and time.monotonic() - self.dark_since[0] > 3 \
                and system.last_input() != self.dark_since[1]:
            self.dark_since = None
            system.stay_awake(False)

    # --- Режим записи ---

    def tell_recording_time(self, command):
        seconds = obs.recording_seconds()
        self.say("Запись сейчас не идёт" if seconds is None
                 else f"Запись идёт {rt.say_duration(max(1, seconds))}")

    def enter_recording_mode(self):
        """Включает «Не беспокоить» и помнит, что было, даже если Джарвис закроется."""
        if storage.load_state().get("quiet_before"):
            return
        before = quiet.current()
        if before and before != quiet.OFF:
            return  # человек уже включил сам, трогать нечего
        if before and quiet.switch(quiet.ON):
            storage.save_state(quiet_before=before)
        else:
            self.explain("Не получилось включить «Не беспокоить» в Windows")

    def restore_quiet(self):
        """Возвращает уведомления, если выключал их Джарвис."""
        before = storage.load_state().get("quiet_before")
        if not before:
            return
        # Если человек за это время переключил сам, оставляем его выбор
        if quiet.current() != quiet.ON or quiet.switch(before):
            storage.save_state(quiet_before="")

    def leave_recording_mode(self, command):
        self.restore_quiet()
        self.say("Режим записи выключен")
