import json
from pathlib import Path
from urllib.parse import urlencode

from jinja2 import Environment
from pyodide.http import pyfetch
import weather


class ProviderError(Exception):
    pass


class Response:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        if self.data is None:
            raise ProviderError

    def json(self):
        return self.data


class CachedProvider:
    RequestException = ProviderError

    def __init__(self, responses):
        self.responses = responses

    def get(self, url, **kwargs):
        return Response(self.responses.get(url))


def url_for(endpoint, **values):
    if endpoint == "static":
        path = "./" + values.pop("filename")
    else:
        path = "./"
        if endpoint == "weather_api":
            values["format"] = "json"
    return path + ("?" + urlencode(values) if values else "")


async def provider_data(url, params):
    try:
        response = await pyfetch(url + "?" + urlencode(params))
        return await response.json() if response.ok else None
    except (OSError, ValueError):
        return None


async def render(city, json_only):
    import asyncio

    data = None
    error = None
    if city not in weather.CITIES:
        city, error = "", weather.INVALID_CITY
    else:
        _, latitude, longitude = weather.CITIES[city]
        coordinates = {"latitude": latitude, "longitude": longitude}
        params = dict(coordinates, current="temperature_2m,wind_speed_10m,weather_code,is_day",
                      temperature_unit="celsius", wind_speed_unit="kmh", timezone="GMT")
        if json_only:
            forecast = await provider_data(weather.API_URL, params)
            air = None
        else:
            params["current"] += ",apparent_temperature"
            params.update(timezone="auto", forecast_days=7, past_days=1,
                          hourly="temperature_2m,weather_code,is_day,precipitation_probability",
                          daily="sunrise,sunset,temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code")
            fields = ["european_aqi", "uv_index", *(f"{plant}_pollen" for plant in weather.POLLEN_TYPES)]
            forecast, air = await asyncio.gather(
                provider_data(weather.API_URL, params),
                provider_data(weather.AIR_QUALITY_URL, dict(coordinates, current=",".join(fields))),
            )
        weather.requests = CachedProvider({weather.API_URL: forecast, weather.AIR_QUALITY_URL: air})
        try:
            data = weather.fetch_weather(city, include_forecast=not json_only)
        except weather.WeatherUnavailable:
            error = weather.RETRY_MESSAGE
    if json_only:
        return json.dumps(data if data is not None else {"error": error}, ensure_ascii=False, indent=2)
    environment = Environment(autoescape=True)
    environment.globals["url_for"] = url_for
    template = environment.from_string(Path("template.html").read_text(encoding="utf-8"))
    return template.render(cities=weather.CITY_OPTIONS, selected=city, weather=data, error=error)
