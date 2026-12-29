# Чужие части внутри Джарвиса

Код самого Джарвиса распространяется по лицензии MIT (файл LICENSE). В готовую программу
входят и чужие библиотеки, у каждой своя лицензия. Их тексты лежат в папке `licenses`
рядом с программой.

| Часть | Зачем нужна | Лицензия |
|---|---|---|
| Python | на нём написана программа | PSF |
| [piper-tts](https://github.com/OHF-Voice/piper1-gpl) и eSpeak NG | переводят буквы в звуки речи | GPL-3.0-or-later |
| [Qt и PySide6](https://doc.qt.io/qtforpython/) | окна | LGPL-3.0 |
| [Vosk](https://github.com/alphacep/vosk-api) | распознавание речи | Apache-2.0 |
| [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) | распознавание и голос | Apache-2.0 |
| requests | сеть | Apache-2.0 |
| numpy, psutil, SoundCard, idna | расчёты, процессы, звук | BSD |
| sounddevice, comtypes, pycaw, mss, cffi, winrt, urllib3, charset-normalizer | звук и функции Windows | MIT |
| certifi | проверка безопасных соединений | MPL-2.0 |

Из-за piper-tts готовая программа целиком подчиняется GPL-3.0: раздавать её можно,
но исходный код должен оставаться открытым. Он лежит в этом же репозитории.

## Модели речи и голоса

Всё, кроме большой модели Vosk, лежит внутри установщика.

| Модель | Лицензия |
|---|---|
| Vosk, маленькая и большая русские модели | Apache-2.0 |
| GigaAM v3 | MIT |
| Silero VAD | MIT |
| Голоса Piper «Дмитрий» и «Денис» | обучены на записях со свободной лицензией CC0 |
