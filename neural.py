"""Умный режим: отправляет вопрос нейросети и возвращает короткий ответ.

Нейросеть здесь умеет только отвечать текстом. Её ответ Джарвис читает вслух
и никогда не выполняет как команду. Отправляется только текст вопроса, звук
с микрофона остаётся на компьютере.
"""
import base64
import ctypes
import re
import time
from ctypes import wintypes
from datetime import date

import requests

import fresh
import storage

KEYS_FILE = storage.FOLDER / "keys.json"
TIMEOUT = {"fast": (6, 12), "smart": (6, 12)}  # секунд на соединение и на ответ
ENOUGH = {"fast": 14, "smart": 20}  # после стольких секунд спрашиваем сразу самую надёжную
SEARCH_TIMEOUT = (6, 20)  # с поиском Google ответ идёт дольше
MAX_ANSWER = 600    # букв: длиннее слушать утомительно

SERVICES = {"gemini": "Gemini", "deepseek": "DeepSeek", "openai": "ChatGPT", "grok": "Grok"}
# Какую модель спрашивать. Берём быстрые и недорогие; если модель переименуют,
# поменять её можно здесь
MODELS = {"gemini": "gemini-3.5-flash-lite", "deepseek": "deepseek-flash",
          "openai": "gpt-6-luna", "grok": "grok-4.7"}
# Модели Gemini по порядку: (название, насколько долго думать). Если первая занята
# или бесплатные вопросы к ней на сегодня кончились, спрашиваем следующую.
# gemini-4-neon работает только с платным ключом, остальные и с бесплатным
GEMINI = {"fast": [("gemini-3.5-flash-lite", "low"), ("gemini-3.1-flash-lite", "low"),
                   ("gemini-4-hydrogen", "low"), ("gemini-helium", "low")],
          "smart": [("gemini-4-neon", "medium"), ("gemini-helium", "high"),
                    ("gemini-4-hydrogen", "medium"), ("gemini-3.8-flash", "high"),
                    ("gemini-3.5-flash-lite", "high"), ("gemini-3.1-flash-lite", "high")]}
ADDRESS = {"gemini": "https://generativelanguage.googleapis.com/v1beta",
           "deepseek": "https://api.deepseek.com",
           "openai": "https://api.openai.com/v1",
           "grok": "https://api.grok.com/v1"}

RULES = ("Ты голосовой помощник Джарвис. Твой ответ прочитают вслух, поэтому отвечай "
         "по-русски, коротко, одно-три простых предложения, без списков, разметки, ссылок "
         "и смайликов. Вопрос распознан с голоса, в нём могут быть ошибки. Тебя может "
         "спрашивать ребёнок. Управлять компьютером ты не можешь, об этом не говори, "
         "если не спрашивают. Если не знаешь ответа, так и скажи.")


class NeuralError(Exception):
    """Нейросеть не ответила. Текст можно показать человеку."""


class NotConfigured(NeuralError):
    """Нет ключа или интернета."""


class Refused(NeuralError):
    """Эта модель отказала. wait: через сколько секунд есть смысл просить снова."""

    def __init__(self, text, wait=3600):
        super().__init__(text)
        self.wait = wait


# --- Ключи: отдельный файл, зашифрованный для этого пользователя Windows ---

class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _crypt(function, data):
    source = _Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)),
                                          ctypes.POINTER(ctypes.c_char)))
    result = _Blob()
    if not getattr(ctypes.windll.crypt32, function)(
            ctypes.byref(source), None, None, None, None, 0, ctypes.byref(result)):
        raise OSError("Windows не смогла обработать ключ")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(result.data, ctypes.c_void_p))


def load_keys():
    """Сохранённые ключи: {"gemini": "...", ...}. Чужой или испорченный файл не мешает."""
    keys = {}
    for service, secret in storage.read_json(KEYS_FILE, dict).items():
        try:
            keys[service] = _crypt("CryptUnprotectData", base64.b64decode(secret)).decode()
        except (OSError, ValueError, TypeError):
            pass
    return keys


def save_keys(keys):
    storage.write_json(KEYS_FILE, {
        service: base64.b64encode(_crypt("CryptProtectData", key.encode())).decode()
        for service, key in keys.items() if key})


# --- Разговор с нейросетью ---

def check_key(service, key):
    """Проверяет ключ. У Gemini ещё и задаёт пробный вопрос: ключ бывает верным,
    а вопросы на сегодня закончились."""
    _request(service, key, "models")
    if service == "gemini":
        _ask_gemini(key, "Скажи одно слово: да", False, "fast", lambda text: None)


def ask(service, key, question, search=True, mode="fast", tell=lambda text: None):
    """Короткий ответ на вопрос.

    search: можно искать свежее в интернете; "must": искать обязательно, об этом
    попросили; mode: fast или smart,
    tell получает замечание для окна, если пришлось обойтись без чего-то.
    """
    if not key:
        raise NotConfigured("не введён ключ")
    if service == "gemini":
        answer = _ask_gemini(key, question, search, mode, tell)
    else:
        search = search == "must" or search and fresh.needed(question)
        try:
            answer = _ask(service, key, question, search)
        except NotConfigured:
            raise
        except NeuralError:
            if not search:
                raise
            # Поиск бывает платным отдельно: тогда отвечает по памяти
            answer = _ask(service, key, question, False)
    answer = clean(answer)
    if not answer:
        raise NeuralError("пришёл пустой ответ")
    return answer


_refused = {}  # (ключ, модель, поиск): до какого времени её не спрашивать


def _ask_gemini(key, question, search, mode, tell):
    """Спрашивает модели по очереди, пока одна не ответит.

    Сначала с поиском Google. Бесплатным ключам он запрещён: тогда свежие
    данные находит fresh.py, а нейросеть отвечает без поиска.
    """
    problems = []
    if search:
        for model, level in GEMINI[mode]:
            answer = _try(key, question, model, level, True, SEARCH_TIMEOUT, problems)
            if answer:
                return answer
            if problems and problems[-1] is not None:
                break  # поиск запрещён или не работает сразу у всех моделей
        if search == "must" or fresh.needed(question):
            notes = fresh.notes(question)
            if notes:
                question = (f"Вопрос: {question}\n\nСвежая справка из интернета, используй её, "
                            f"только если она относится к вопросу:\n{notes}")
            else:
                tell("Свежих данных не нашлось, ответ по памяти нейросети")
    started = time.monotonic()
    quick = [model for model, _ in GEMINI["fast"][:2]]
    for attempt in range(3):  # «перегружена» обычно проходит за пару секунд
        busy = []
        for model, level in GEMINI[mode]:
            late = time.monotonic() - started > ENOUGH[mode]
            if model not in quick and (late or attempt):
                continue
            answer = _try(key, question, model, level, False, TIMEOUT[mode], problems)
            if answer:
                return answer
            if (hash(key), model, False) not in _refused:
                busy.append(model)
        if not busy or time.monotonic() - started > ENOUGH[mode]:
            break
        time.sleep(1.5)
    lines = list(dict.fromkeys(filter(None, reversed(problems))))
    raise NeuralError("\n".join(lines[:4]) or "все модели Gemini отказали, попробуй позже")


def _try(key, question, model, level, search, timeout, problems):
    """Ответ одной модели или пусто. Причину отказа дописывает в problems."""
    plan = (hash(key), model, search)
    until, reason = _refused.get(plan, (0, None))
    if time.monotonic() < until:
        problems.append(reason)
        return ""
    _refused.pop(plan, None)
    body = {"model": model, "input": question, "store": False,
            "system_instruction": f"{RULES} Сегодня {date.today():%d.%m.%Y}.",
            "generation_config": {"thinking_level": level}}
    if search:
        body["tools"] = [{"type": "google_search"}]
    try:
        data = _request("gemini", key, "interactions", body, timeout)
        answer = _texts(data.get("steps"), "model_output")
        if not answer:
            problems.append(f"{model}: пустой ответ")
        return answer
    except NotConfigured:
        raise
    except Refused as error:
        reason = f"{model}{' с поиском' if search else ''}: {error}"
        if error.wait:
            _refused[plan] = (time.monotonic() + error.wait, reason)
        problems.append(reason)
    return ""


def _ask(service, key, question, search):
    model = MODELS[service]
    if service == "deepseek":
        if search:
            found = _request(service, key, "v1/tools/search", {"query": question, "count": 4})
            notes = "\n".join(f"- {r.get('title', '')}: {r.get('summary', '')}"
                              for r in found.get("results", []))
            question = f"Вопрос: {question}\n\nНайдено в интернете:\n{notes}"
        data = _request(service, key, "chat/completions", {
            "model": model, "thinking": {"type": "disabled"},
            "messages": [{"role": "system", "content": RULES},
                         {"role": "user", "content": question}]})
        return data["choices"][0]["message"]["content"] or ""
    body = {"model": model, "instructions": RULES, "input": question, "store": False}
    if service == "openai":
        body["reasoning"] = {"effort": "low"}
    if search:
        body["tools"] = [{"type": "web_search"}]
    return _texts(_request(service, key, "responses", body).get("output"), "message")


def _texts(steps, kind):
    return " ".join(part.get("text", "") for step in steps or [] if step.get("type") == kind
                    for part in step.get("content") or [])


def _request(service, key, path, body=None, timeout=TIMEOUT["fast"]):
    if not re.fullmatch(r"[\x21-\x7e]+", key):
        raise NeuralError("в ключе есть лишние буквы или пробелы")
    headers = {"x-goog-api-key": key, "Api-Revision": "2026-05-20"} if service == "gemini" \
        else {"Authorization": f"Bearer {key}"}
    try:
        reply = requests.request("POST" if body else "GET", f"{ADDRESS[service]}/{path}",
                                 json=body, headers=headers, timeout=timeout,
                                 allow_redirects=False)
    except requests.Timeout:
        raise Refused(f"нет ответа за {timeout[1]} секунд", 600) from None
    except requests.RequestException:
        raise NotConfigured("нет интернета или сайт нейросети не открывается") from None
    if reply.status_code == 200:
        try:
            return reply.json()
        except ValueError:
            raise NeuralError("нейросеть ответила непонятно") from None
    reason = explain(reply.status_code, reply.text)
    detail = f"{reason}. Код {reply.status_code}: {_message(reply, key)}"
    if reason in (WRONG_KEY, WRONG_COUNTRY):
        raise NeuralError(detail)
    raise Refused(detail, 0 if reply.status_code >= 500 else _wait(reply))


def _message(reply, key):
    """Текст ошибки от самой нейросети. Ключ, если он там есть, вырезается."""
    try:
        error = reply.json()
        error = (error[0] if isinstance(error, list) else error)["error"]
        text = error["message"] if isinstance(error, dict) else str(error)
    except (ValueError, KeyError, TypeError):
        text = reply.text
    text = " ".join(str(text).replace(key, "***").split())
    text = re.sub(r"\b(AIza|AQ\.|sk-|xai-)[\w.-]+", "***", text)
    text = re.sub(r"\S*\*{2,}\S*", "***", text)  # сервер показывает конец ключа
    return text[:160]


def _wait(reply):
    """Сколько секунд просит подождать сама нейросеть."""
    try:
        return min(86400, max(30, int(reply.headers.get("Retry-After", 3600))))
    except (ValueError, AttributeError):
        return 3600


WRONG_KEY = "ключ не подошёл"
WRONG_COUNTRY = "эта нейросеть не работает в твоей стране"
TOO_FAST = "слишком много вопросов подряд, подожди минуту"


def explain(status, text):
    """Код ошибки простыми словами."""
    text = text.lower()
    if "location" in text or "country" in text or "region" in text:
        return WRONG_COUNTRY
    if status == 401 or "api key" in text or "api_key" in text:
        return WRONG_KEY
    if status == 402 or "quota" in text or "balance" in text or "credit" in text:
        return "закончились бесплатные вопросы или деньги"
    if status == 429 and ("per day" in text or "limit: 0" in text):
        return "бесплатные вопросы к этой модели на сегодня закончились" \
            if "limit: 0" not in text else "эта модель только для платных ключей"
    if status == 429:
        return TOO_FAST
    if status == 403:
        return "ключу не хватает прав"
    if status == 404:
        return "такой модели больше нет, нужно обновить Джарвиса"
    if status >= 500:
        return "нейросеть сейчас перегружена"
    return f"нейросеть отказалась отвечать, код {status}"


def clean(text):
    """Убирает разметку и ссылки и укорачивает ответ до целого предложения."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\(?https?://\S+", "", text)
    text = re.sub(r"[*_`#>|]+|^\s*[-•]\s+", "", text, flags=re.MULTILINE)
    text = " ".join(text.split())
    if len(text) > MAX_ANSWER:
        cut = text[:MAX_ANSWER]
        end = max(cut.rfind(sign) for sign in ".!?")
        text = cut[:end + 1] if end > 100 else cut.rsplit(" ", 1)[0] + "…"
    return text
