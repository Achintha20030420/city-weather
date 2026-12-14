import json
from datetime import datetime, timedelta
from math import isfinite
from pathlib import Path


LEGACY_CITIES = {
    "kazan": ("Kazan", 55.7961, 49.1064),
    "moscow": ("Moscow", 55.7558, 37.6173),
    "saint-petersburg": ("Saint Petersburg", 59.9343, 30.3351),
    "yekaterinburg": ("Yekaterinburg", 56.8389, 60.6057),
    "novosibirsk": ("Novosibirsk", 55.0084, 82.9357),
    "yoshkar-ola": ("Yoshkar-Ola", 56.63877, 47.89078),
}
CITIES = {}
CITY_OPTIONS = []
with Path(__file__).with_name("cities.jsonl").open(encoding="utf-8") as catalog:
    for line in catalog:
        key, city, region, latitude, longitude, alias = json.loads(line)
        name, latitude, longitude = LEGACY_CITIES.get(key, (city, latitude, longitude))
        CITIES[key] = (name, latitude, longitude)
        CITY_OPTIONS.append((key, f"{name} ({region})", f"{city} {alias} {name} {region}"))

API_URL = "https://api.open-meteo.com/v1/forecast"
INVALID_CITY = "Choose a city from the list."
CONDITIONS = {
    0: ("clear", "Clear sky"), 1: ("clear", "Mainly clear"),
    2: ("cloudy", "Partly cloudy"), 3: ("cloudy", "Overcast"),
    45: ("fog", "Fog"), 48: ("fog", "Freezing fog"),
    **dict.fromkeys((51, 53, 55), ("rain", "Drizzle")),
    **dict.fromkeys((56, 57), ("rain", "Freezing drizzle")),
    **dict.fromkeys((61, 63, 65), ("rain", "Rain")),
    **dict.fromkeys((66, 67), ("rain", "Freezing rain")),
    **dict.fromkeys((80, 81, 82), ("rain", "Rain showers")),
    **dict.fromkeys((71, 73, 75, 77), ("snow", "Snow")),
    **dict.fromkeys((85, 86), ("snow", "Snow showers")),
    **dict.fromkeys((95, 96, 97, 99), ("storm", "Thunderstorm")),
}
RETRY_MESSAGE = "Weather is temporarily unavailable. Please try again."


class WeatherUnavailable(Exception):
    """The provider failed or returned unusable weather data."""


HOURLY_ICONS = {"cloudy": "☁️", "fog": "🌫️", "rain": "🌧️", "snow": "🌨️", "storm": "⛈️"}


def forecast_timeline(payload, now, current):
    hourly = payload.get("hourly")
    if not isinstance(hourly, dict):
        return [], []
    columns = [hourly.get(key) for key in ("time", "temperature_2m", "weather_code", "is_day")]
    if not all(isinstance(column, list) for column in columns):
        return [], []

    rows = []
    limit = now + timedelta(hours=24)
    for time, temp, code, is_day in zip(*columns):
        try:
            when = datetime.fromisoformat(time)
        except (TypeError, ValueError):
            continue
        if not now < when <= limit or type(temp) not in (int, float) or not isfinite(temp):
            continue
        mode, condition = CONDITIONS.get(code, ("cloudy", "Condition unavailable")) if type(code) is int else ("cloudy", "Condition unavailable")
        icon = ("☀️" if is_day else "🌙") if mode == "clear" else HOURLY_ICONS[mode]
        rows.append({"time": when, "temperature": temp, "condition": condition, "icon": icon})

    if not rows:
        return [], []
    mode = current["wallpaper"]
    icon = ("🌙" if current["night"] else "☀️") if mode == "clear" else HOURLY_ICONS[mode]
    rows.append({"time": now, "temperature": current["temperature"], "condition": current["condition"], "icon": icon, "now": True})
    daily = payload.get("daily")
    for event, icon in (("sunrise", "🌅"), ("sunset", "🌇")):
        values = daily.get(event) if isinstance(daily, dict) else None
        for value in values if isinstance(values, list) else []:
            try:
                when = datetime.fromisoformat(value)
            except (TypeError, ValueError):
                continue
            if now < when <= limit:
                rows.append({"time": when, "condition": event.title(), "icon": icon, "temperature": None})

    rows.sort(key=lambda row: row["time"])
    temperatures = [row["temperature"] for row in rows if row["temperature"] is not None]
    low, high = min(temperatures), max(temperatures)
    points = [(index * 88 + 44, round(35 - 28 * (row["temperature"] - low) / max(high - low, 1), 1))
              for index, row in enumerate(rows) if row["temperature"] is not None]
    return rows, points


AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
POLLEN_TYPES = ("alder", "birch", "grass", "mugwort", "olive", "ragweed")
AQI_BANDS = ((20, "Good", "low"), (40, "Fair", "low"), (60, "Moderate", "moderate"),
             (80, "Poor", "high"), (100, "Very poor", "high"))
UV_BANDS = ((2, "Low", "low"), (5, "Moderate", "moderate"),
            (7, "High", "high"), (10, "Very high", "high"))


def measurement(value):
    if type(value) in (int, float) and isfinite(value) and value >= 0:
        return value
    return None


def next_precipitation_probability(payload, now):
    hourly = payload.get("hourly")
    if not isinstance(hourly, dict):
        return None
    times = hourly.get("time")
    probabilities = hourly.get("precipitation_probability")
    if not isinstance(times, list) or not isinstance(probabilities, list):
        return None
    next_hour = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    target = next_hour.isoformat(timespec="minutes")
    for time, probability in zip(times, probabilities):
        if time == target:
            value = measurement(probability)
            return value if value is not None and value <= 100 else None
    return None


def environment_cards(latitude, longitude, precipitation):
    try:
        current_fields = ["european_aqi", "uv_index", *(f"{plant}_pollen" for plant in POLLEN_TYPES)]
        response = requests.get(AIR_QUALITY_URL, params={
            "latitude": latitude, "longitude": longitude, "current": ",".join(current_fields),
        }, timeout=(2, 3))
        response.raise_for_status()
        current = response.json().get("current")
    except (requests.RequestException, ValueError, AttributeError):
        current = None
    if not isinstance(current, dict):
        current = {}

    def index_card(title, key, bands, highest, detail):
        value = measurement(current.get(key))
        if value is None:
            return (title, "Unavailable", detail, "muted")
        display = int(value + .5)
        label, tone = next(((label, tone) for cutoff, label, tone in bands if display <= cutoff),
                           (highest, "high"))
        return (title, str(display), f"{label} · {detail}" if detail else label, tone)

    pollen = [measurement(current.get(f"{plant}_pollen")) for plant in POLLEN_TYPES]
    reported = [value for value in pollen if value is not None]
    peak = max(reported, default=0)
    if peak > 0:
        pollen_card = ("Pollen", f"{peak:g}", "Peak reported · grains/m³", "moderate")
    elif len(reported) == len(POLLEN_TYPES):
        pollen_card = ("Pollen", "None", "No pollen reported", "low")
    else:
        pollen_card = ("Pollen", "Unavailable", "Coverage varies by city and season", "muted")

    return [
        ("Precipitation", f"{precipitation:g}%" if precipitation is not None else "Unavailable",
         "Chance · next hour", "blue" if precipitation is not None else "muted"),
        pollen_card,
        index_card("Air quality", "european_aqi", AQI_BANDS, "Extremely poor", "European AQI"),
        index_card("UV index", "uv_index", UV_BANDS, "Extreme", ""),
    ]


def daily_forecast(payload, today):
    daily = payload.get("daily")
    if not isinstance(daily, dict) or not isinstance(daily.get("time"), list):
        return []

    phase_codes = {}
    hourly = payload.get("hourly")
    if isinstance(hourly, dict):
        columns = [hourly.get(key) for key in ("time", "weather_code", "is_day")]
        if all(isinstance(column, list) for column in columns):
            for time, code, daylight in zip(*columns):
                if not isinstance(time, str) or type(code) is not int or code not in CONDITIONS or daylight not in (0, 1):
                    continue
                key = (time.split("T", 1)[0], daylight)
                phase_codes[key] = max(code, phase_codes.get(key, code))

    fields = ("temperature_2m_max", "temperature_2m_min", "precipitation_probability_max", "weather_code")
    rows = {}
    for index, day in enumerate(daily["time"]):
        if not isinstance(day, str):
            continue
        values = []
        for field in fields:
            column = daily.get(field)
            values.append(column[index] if isinstance(column, list) and index < len(column) else None)
        rows[day] = values

    forecast = []
    for offset in range(-1, 7):
        day = today + timedelta(days=offset)
        iso = day.isoformat()
        high, low, chance, code = rows.get(iso, (None, None, None, None))
        icons = []
        if offset >= 0:
            for daylight in (1, 0):
                phase_code = phase_codes.get((iso, daylight))
                if daylight and phase_code is None:
                    phase_code = code
                mode, condition = CONDITIONS.get(phase_code, ("", "Unavailable")) if type(phase_code) is int else ("", "Unavailable")
                icon = ("☀️" if daylight else "🌙") if mode == "clear" else HOURLY_ICONS.get(mode, "—")
                phase = "Day" if daylight else "Night"
                icons.append((icon, f"{phase}: {condition}"))
        forecast.append({
            "date": day,
            "label": {-1: "Yesterday", 0: "Today"}.get(offset, day.strftime("%a")),
            "high": high if type(high) in (int, float) and isfinite(high) else None,
            "low": low if type(low) in (int, float) and isfinite(low) else None,
            "chance": chance if offset >= 0 and type(chance) in (int, float) and 0 <= chance <= 100 else None,
            "icons": icons,
        })
    return forecast


def clothing_advice(weather, feels_like, precipitation):
    has_feels_like = type(feels_like) in (int, float) and isfinite(feels_like)
    temperature = feels_like if has_feels_like else weather["temperature"]
    if temperature <= -10:
        outfit_image = "thermal"
        outfit = "Thermal base layers, an insulated winter coat, warm trousers and insulated boots."
    elif temperature <= 0:
        outfit_image = "winter"
        outfit = "A winter coat, a warm middle layer, long trousers and boots."
    elif temperature < 10:
        outfit_image = "warm"
        outfit = "A warm jacket over a sweater, long trousers and closed shoes."
    elif temperature < 18:
        outfit_image = "light"
        outfit = "A light jacket or sweater, long trousers and closed shoes."
    elif temperature < 26:
        outfit_image = "mild"
        outfit = "A light shirt with trousers or a skirt. Bring a thin layer if you'll be out later."
    else:
        outfit_image = "hot"
        outfit = "Loose, breathable clothing and a brimmed hat for sunny stretches."

    extras = []
    if temperature <= 0:
        extras.append("Add a hat, scarf and gloves.")
    if weather["wallpaper"] == "snow":
        extras.append("Choose waterproof boots with good grip for snowy paths.")
    elif weather["wallpaper"] in ("rain", "storm") or (precipitation is not None and precipitation >= 40):
        extras.append("Bring a waterproof jacket or an umbrella." if weather["wind_speed"] < 30
                      else "Choose a hooded waterproof jacket for wind and rain.")
    if weather["wind_speed"] >= 30:
        extras.append("Wear a wind-resistant outer layer.")
    if weather["wallpaper"] == "fog":
        extras.append("Wear something bright or reflective if walking near traffic.")
    return {"outfit": outfit, "image": outfit_image, "extras": extras, "temperature": temperature,
            "temperature_label": "Feels like" if has_feels_like else "Current temperature"}


def fetch_weather(city, include_forecast=False):
    name, latitude, longitude = CITIES[city]
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "current": "temperature_2m,wind_speed_10m,weather_code,is_day",
        "temperature_unit": "celsius",
        "wind_speed_unit": "kmh",
        "timezone": "GMT",
    }
    if include_forecast:
        params["current"] += ",apparent_temperature"
        params.update(timezone="auto", forecast_days=7, past_days=1,
                      hourly="temperature_2m,weather_code,is_day,precipitation_probability", daily="sunrise,sunset,temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code")
    try:
        response = requests.get(API_URL, params=params, timeout=(3, 7))
        response.raise_for_status()
        payload = response.json()
        current = payload["current"]
        units = payload["current_units"]
        temperature = current["temperature_2m"]
        wind_speed = current["wind_speed_10m"]
        timestamp = current["time"]
        local_time = datetime.fromisoformat(timestamp)
        if any(type(value) not in (int, float) or not isfinite(value)
               for value in (temperature, wind_speed)):
            raise ValueError("Weather values must be finite numbers")
        if wind_speed < 0 or units["temperature_2m"] != "°C" or units["wind_speed_10m"] != "km/h":
            raise ValueError("Unexpected weather value or units")
        offset = payload["utc_offset_seconds"]
        if type(offset) is not int or abs(offset) >= 86400 or (not include_forecast and offset):
            raise ValueError("Unexpected time zone offset")
        timestamp = (local_time - timedelta(seconds=offset)).isoformat(timespec="minutes")
    except (requests.RequestException, KeyError, TypeError, ValueError, OverflowError) as error:
        raise WeatherUnavailable from error

    code = current.get("weather_code")
    wallpaper, condition = CONDITIONS.get(code, ("cloudy", "Condition unavailable")) if type(code) is int else ("cloudy", "Condition unavailable")
    result = {
        "city": name,
        "condition": condition,
        "wallpaper": wallpaper,
        "night": current.get("is_day") == 0,
        "city_id": city,
        "temperature": temperature,
        "temperature_unit": units["temperature_2m"],
        "wind_speed": wind_speed,
        "wind_speed_unit": units["wind_speed_10m"],
        "data_time": timestamp,
        "timezone": "UTC",
    }

    if include_forecast:
        result["forecast"], result["trend"] = forecast_timeline(payload, local_time, result)
        result["daily_forecast"] = daily_forecast(payload, local_time.date())
        precipitation = next_precipitation_probability(payload, local_time)
        result["clothing"] = clothing_advice(result, current.get("apparent_temperature"), precipitation)
        result["environment"] = environment_cards(latitude, longitude, precipitation)
    return result

