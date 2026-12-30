"""Джарвис: голосовой помощник. Этот файл запускает программу.

Команды работают без интернета. Звук с микрофона никуда не отправляется
и не сохраняется. Если включён умный режим, нейросети уходит только текст
вопроса.
"""
import ctypes
import os
import subprocess
import sys
import threading
import time

from PySide6.QtCore import QObject, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

import journal
import listener as hearing_thread
import models
import storage
import updates
import voice
from countdown import Countdown
from listener import Listener
from model_fix import Adopter
from poll_window import PollWindow
from first_run import SetupWindow, clean_up
from windows import STYLE, CommandsWindow, MainWindow, SettingsWindow, make_icon

SERVER = "MyJarvis-single-instance"
GUARD_EVERY = 5    # раз в столько секунд сторож проверяет, жив ли слушатель
FROZEN = 45        # столько секунд без признаков жизни: слушатель завис


def already_running(request="show"):
    """Если Джарвис уже работает, просит его показать окно или закрыться."""
    socket = QLocalSocket()
    socket.connectToServer(SERVER)
    if not socket.waitForConnected(500):
        return False
    socket.write(request.encode())
    socket.waitForBytesWritten(500)
    socket.waitForDisconnected(1000)
    return True


def ask_to_quit():
    """Перед обновлением и удалением: закрывает Джарвиса, запущенного из этой же папки."""
    until = time.monotonic() + 15
    while already_running(f"quit {sys.executable}") and time.monotonic() < until:
        time.sleep(0.5)
    time.sleep(1)  # окно уже закрыто, но программа ещё отпускает свои файлы


def forget_own_libraries():
    """Чтобы программы, которые открывает Джарвис, не взяли его библиотеки вместо своих."""
    ctypes.windll.kernel32.SetDllDirectoryW(None)
    for name in ("QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "QML_IMPORT_PATH"):
        os.environ.pop(name, None)
    own = str(storage.CODE).lower()
    os.environ["PATH"] = ";".join(p for p in os.environ["PATH"].split(";")
                                  if not p.lower().startswith(own))


class Jarvis(QObject):
    def __init__(self, app, hidden=False):
        super().__init__()
        self.app = app
        self.settings = storage.load_settings()
        commands = storage.load_commands()

        self.listener = Listener(self.settings, with_windows=hidden)
        self.frozen = []  # зависшие слушатели: удалять их, пока они стоят, нельзя
        self.main = MainWindow(self.settings["wake_word"])
        self.options = SettingsWindow(self.settings, lambda word: self.listener.knows_word(word))
        self.commands = CommandsWindow(commands)
        self.polls = PollWindow()
        self.windows = [self.main, self.options, self.commands, self.commands.adder, self.polls]

        self.main.settings_button.clicked.connect(self.options.bring_up)
        self.main.commands_button.clicked.connect(self.commands.bring_up)
        self.options.saved.connect(self.apply_settings)
        self.commands.changed.connect(lambda items: self.listener.apply_commands(items))
        self.options.mic_test_started.connect(lambda sec: self.listener.test_microphone(sec))

        self.lacking = None  # какой модели не хватает
        self.adopter = Adopter()
        self.adopter.moved.connect(self.main.show_model_progress)
        self.adopter.failed.connect(lambda text: self.main.show_model_problem(self.lacking, text))
        self.adopter.done.connect(self.model_adopted)
        self.main.model_again.connect(self.download_model)
        self.main.model_chosen.connect(lambda path: self.adopter.start(self.lacking, path))

        self.menu = QMenu()
        self.menu.addAction("Открыть окно", self.main.bring_up)
        self.menu.addSeparator()
        self.menu.addAction("Выход", lambda: self.quit("выбран «Выход» в трее"))
        self.tray = QSystemTrayIcon(make_icon())
        self.tray.setToolTip("Джарвис слушает")
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.on_tray)
        self.tray.show()

        self.countdown = Countdown(self.settings["timer_place"])
        self.countdown.moved.connect(self.remember_place)

        self.server = QLocalServer()
        QLocalServer.removeServer(SERVER)
        self.server.newConnection.connect(self.on_second_start)
        self.server.listen(SERVER)

        self.start_listener()
        self.checked = time.monotonic()
        self.guard = QTimer(self)
        self.guard.timeout.connect(self.check_listener)
        self.guard.start(GUARD_EVERY * 1000)
        if not hidden:
            self.main.bring_up()
        if self.settings["polls"]:
            self.polls.check()
        self.installer = None  # скачанное обновление: запустится, когда Джарвис закроется
        self.updater = updates.Updater()
        self.updater.ready.connect(self.install_update)
        if storage.INSTALLED:
            self.updater.check()

    def install_update(self, path):
        self.installer = path
        self.quit("ставлю обновление")

    def links(self):
        """Что из слушателя куда идёт."""
        ear, main = self.listener, self.main
        return [(ear.state, main.set_state), (ear.level, main.set_level),
                (ear.microphone, main.set_microphone), (ear.recognizer, main.recognizer.setText),
                (ear.tested, self.options.show_mic_level), (ear.heard, main.set_heard),
                (ear.understood, main.set_understood), (ear.answered, main.set_answer),
                (ear.problem, main.set_problem), (ear.ready, self.on_ready),
                (ear.notice, self.show_notice), (ear.help_asked, self.commands.bring_up),
                (ear.timers, self.countdown.set_timers), (ear.thrown, main.show_throw),
                (ear.model_problem, self.on_model_problem),
                (ear.poll_asked, self.polls.ask)]

    def start_listener(self):
        for signal, action in self.links():
            signal.connect(action)
        self.listener.can_show = lambda: self.main.isVisible() and not self.main.isMinimized()
        self.listener.start()

    def check_listener(self):
        """Сторож: если слушатель завис или умер, ставит на его место нового."""
        now, before = time.monotonic(), self.checked
        self.checked = now
        old = self.listener
        if now - before > GUARD_EVERY * 4:
            if old.beat:  # компьютер спал, слушатель тут ни при чём: даём ему проснуться
                old.beat = now
            return
        if old.frozen_for() < FROZEN:
            return
        journal.write(f"Слушатель завис на {old.frozen_for():.0f} с, запускаю нового. "
                      f"Где стоял: {journal.where(old.thread_id)}")
        old.abandon()
        self.frozen.append(old)
        # Зависший мог держать и замок, и колонки
        hearing_thread.AUDIO_LOCK = threading.Lock()
        voice.player = voice.Player()
        self.replace_listener(again=True)

    def replace_listener(self, again):
        for signal, action in self.links():
            signal.disconnect(action)
        old = self.listener
        self.listener = Listener(old.new_settings or old.settings, again=again)
        self.start_listener()

    def on_model_problem(self, item, text):
        self.lacking = item
        self.main.show_model_problem(item, text)
        if item is not models.BIG:  # без неё Джарвис не работает совсем: показываем окно
            self.main.bring_up()

    def download_model(self):
        self.listener.big_again = self.listener.big_broken
        self.start_again()

    def model_adopted(self):
        self.listener.big_broken = False
        self.start_again()

    def start_again(self):
        """Модель появилась или её надо скачать: пробуем ещё раз без перезапуска программы."""
        self.main.fix.hide()
        if self.lacking is models.BIG:
            self.listener.apply_settings(self.settings)
        else:
            self.listener.wait(3000)  # он уже остановился, но поток мог не успеть закрыться
            self.main.set_problem("Загружаюсь…")
            self.replace_listener(again=False)

    def on_ready(self, programs, voices):
        self.commands.adder.set_programs(programs)
        self.options.set_voices(voices)

    def apply_settings(self, settings):
        self.main.wake_word = settings["wake_word"]
        self.main.set_state(self.main.orb.state)
        self.listener.apply_settings(settings)

    def remember_place(self, place):
        self.settings["timer_place"] = place
        try:
            storage.save_settings(self.settings)
        except OSError:
            pass  # не страшно: место вспомнится до перезапуска

    def show_notice(self, text):
        self.tray.showMessage("Джарвис", text, make_icon(), 15000)

    def on_tray(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.main.bring_up()

    def on_second_start(self):
        socket = self.server.nextPendingConnection()
        socket.waitForReadyRead(300)
        request = bytes(socket.readAll()).decode(errors="ignore")
        socket.disconnectFromServer()
        socket.deleteLater()
        if not request.startswith("quit "):
            self.main.bring_up()
        elif request[5:].lower() == sys.executable.lower():
            QTimer.singleShot(0, lambda: self.quit("попросил установщик"))

    def quit(self, reason):
        journal.write(f"Закрываюсь: {reason}")
        self.guard.stop()
        self.tray.hide()
        self.countdown.close()
        for window in self.windows:
            window.really_close = True
        self.listener.stop()
        self.listener.wait(8000)  # даём договорить и отпустить микрофон
        self.app.quit()
        if self.installer:
            subprocess.Popen([self.installer, "/SILENT", "/NORESTART", "/RELAUNCH=1"],
                             env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
        if any(old.isRunning() for old in self.frozen):
            os._exit(0)  # зависший поток не дал бы программе закрыться


def main():
    # Чтобы на панели задач был значок Джарвиса, а не Python
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MyJarvis")
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setWindowIcon(make_icon())
    app.setQuitOnLastWindowClosed(False)
    if storage.INSTALLED:
        forget_own_libraries()
        # С этими словами программу запускает установщик, а не человек
        if "--quit" in sys.argv:
            ask_to_quit()
            return 0
        if "--remove" in sys.argv:
            clean_up(everything="--all" in sys.argv)
            return 0
        if "--setup" in sys.argv:
            return SetupWindow(sys.argv[sys.argv.index("--setup") + 1:]).work(app)
    if already_running():
        return 0
    jarvis = Jarvis(app, hidden="--hidden" in sys.argv)
    code = app.exec()
    journal.write(f"Программа закрылась, код {code}")
    return code


if __name__ == "__main__":
    sys.exit(main())
