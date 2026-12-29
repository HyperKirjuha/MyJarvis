"""Погода с сайта Open-Meteo: бесплатно и без ключа."""
import requests

TIMEOUT = (5, 10)
PLACES = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"
MY_PLACE = "https://ipwho.is/"

# Коды погоды Всемирной метеорологической организации
SKY = {0: "ясно", 1: "почти ясно", 2: "переменная облачность", 3: "пасмурно",
       45: "туман", 48: "туман с изморозью", 51: "лёгкая морось", 53: "морось",
       55: "сильная морось", 56: "ледяная морось", 57: "ледяная морось",
       61: "небольшой дождь", 63: "дождь", 65: "сильный дождь", 66: "ледяной дождь",
       67: "ледяной дождь", 71: "небольшой снег", 73: "снег", 75: "сильный снег",
       77: "снежная крупа", 80: "небольшой ливень", 81: "ливень", 82: "сильный ливень",
       85: "снегопад", 86: "сильный снегопад", 95: "гроза", 96: "гроза с градом",
       99: "гроза с градом"}


CITIES = {"питере": "Санкт-Петербург", "санкт петербурге": "Санкт-Петербург",
          "нижнем новгороде": "Нижний Новгород", "ростове на дону": "Ростов-на-Дону",
          "набережных челнах": "Набережные Челны", "сочи": "Сочи"}


class WeatherError(Exception):
    """Погоду узнать не вышло. Текст можно сказать вслух."""


def tell(city="", tomorrow=False):
    """Погода одной фразой. Пустой city: город определяется по интернету."""
    try:
        name, latitude, longitude = find_city(city) if city else my_city()
        data = _get(FORECAST, {
            "latitude": latitude, "longitude": longitude, "timezone": "auto",
            "forecast_days": 2, "wind_speed_unit": "ms",
            "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,weather_code,"
                     "precipitation_probability_max"})
        return describe(name, data, tomorrow)
    except requests.RequestException:
        raise WeatherError("Не получилось узнать погоду, нет интернета") from None
    except (KeyError, IndexError, TypeError, ValueError):
        raise WeatherError("Сайт погоды ответил непонятно") from None


def _get(address, values):
    reply = requests.get(address, params=values, timeout=TIMEOUT)
    reply.raise_for_status()
    return reply.json()


def find_city(city):
    found = _search(city)
    if not found:
        raise WeatherError(f"Не нашёл город {city}. Проверь его в настройках")
    return found["name"], found["latitude"], found["longitude"]


def _search(city):
    """Город с точно таким названием, а если их несколько, самый большой.

    Без этого вместо «Тарту» сайт первым предлагает сирийский «Тартус».
    """
    found = _get(PLACES, {"name": city, "count": 20, "language": "ru"}).get("results") or []
    same = [place for place in found if _plain(place["name"]) == _plain(city)]
    return max(same, key=lambda place: place.get("population") or 0) if same \
        else found[0] if found else None


def _plain(name):
    return name.lower().replace("ё", "е").strip()


def nominative(name):
    """«казани» -> «казань»: сайт знает города только в именительном падеже.

    Склонять точно программа не умеет, поэтому пробует разные окончания.
    """
    name = name.strip()
    if name in CITIES:
        return CITIES[name]
    variants = [name]
    if name.endswith("е"):
        variants += [name[:-1], name[:-1] + "а"]
    elif name.endswith("и"):
        variants += [name[:-1] + "ь", name[:-1] + "я", name[:-1] + "а"]
    elif name.endswith("ом"):
        variants += [name[:-2] + "ый", name[:-2] + "ий", name[:-2] + "ое"]
    for variant in variants[1:] + variants[:1]:
        try:
            found = _search(variant)
        except requests.RequestException:
            break
        if found and _plain(found["name"]) == _plain(variant):
            return variant
    return name


def my_city():
    place = _get(MY_PLACE, {"lang": "ru", "fields": "success,city,latitude,longitude"})
    if not place.get("success"):
        raise WeatherError("Не понял, в каком ты городе. Впиши его в настройках")
    return place["city"], place["latitude"], place["longitude"]


def describe(name, data, tomorrow):
    day = data["daily"]
    number = 1 if tomorrow else 0
    low, high = (round(day[k][number]) for k in ("temperature_2m_min", "temperature_2m_max"))
    rain = day["precipitation_probability_max"][number] or 0
    if tomorrow:
        text = f"{name}, завтра {SKY.get(day['weather_code'][1], 'погода обычная')}, " \
               f"от {degrees(low, True)} до {degrees(high, True)}"
    else:
        now = data["current"]
        temperature, feels = round(now["temperature_2m"]), round(now["apparent_temperature"])
        text = f"{name}, сейчас {SKY.get(now['weather_code'], 'погода обычная')}, " \
               f"{degrees(temperature)}"
        if abs(temperature - feels) >= 3:
            text += f", ощущается как {degrees(feels)}"
        text += f". Днём до {degrees(high, True)}"
    if rain >= 40:
        text += f". Вероятность осадков {rain} {ending(rain, 'процент', 'процента', 'процентов')}"
    return text


def degrees(number, after_to=False):
    sign = "минус " if number < 0 else ""
    size = abs(number)
    if after_to:  # «до минус семи градусов» программа не склоняет, поэтому без слова
        return f"{sign}{size}"
    return f"{sign}{size} {ending(size, 'градус', 'градуса', 'градусов')}"


def ending(number, one, few, many):
    if number % 100 in range(11, 15):
        return many
    return one if number % 10 == 1 else few if number % 10 in (2, 3, 4) else many
