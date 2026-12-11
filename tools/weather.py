"""Read-only current weather by city."""

import json
from datetime import datetime, timedelta
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

GEOCODING = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"

mcp = FastMCP(
    "城市天气",
    host="0.0.0.0",
    port=8000,
    stateless_http=True,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["weather:8000", "localhost:8000", "127.0.0.1:8000"],
    ),
)


def fetch_json(endpoint: str, params: dict) -> dict:
    with urlopen(f"{endpoint}?{urlencode(params)}", timeout=8) as response:
        return json.load(response)


def location_name(place: dict) -> str:
    return " / ".join(dict.fromkeys(
        place[key] for key in ("country", "admin1", "admin2", "name") if place.get(key)
    ))


@mcp.tool()
def current_weather(city: str, region: str = "", country_code: str = "") -> dict:
    """查询任意城市的当前天气。city 只传城市名（如西安）；region 可传省州（如陕西）；country_code 可传两位国家代码（如 CN）。重名时返回候选地点。"""
    city, region, country_code = city.strip(), region.strip(), country_code.strip().upper()
    if not 2 <= len(city) <= 80 or len(region) > 80 or "," in city or "," in region:
        return {"ok": False, "reason": "请提供城市名，并将省州单独填写。"}
    if country_code and not (len(country_code) == 2 and country_code.isascii() and country_code.isalpha()):
        return {"ok": False, "reason": "国家代码应为两位英文字符。"}

    params = {"name": f"{city}, {region}" if region else city, "count": 20, "language": "zh"}
    if country_code:
        params["countryCode"] = country_code

    try:
        candidates = fetch_json(GEOCODING, params).get("results", [])
        if not candidates:
            return {"ok": False, "reason": "未找到该城市，请核对城市名或补充省州、国家。"}
        exact = [p for p in candidates if p["name"].casefold() == city.casefold()]
        places = exact or candidates
        capitals = [p for p in places if p.get("feature_code") in {"PPLC", "PPLA"}]
        if len(capitals) == 1 and capitals[0] == places[0]:
            places = capitals
        if len(places) != 1:
            return {
                "ok": False,
                "reason": "找到多个匹配地点，请指定省州或国家。",
                "candidates": list(dict.fromkeys(map(location_name, places)))[:5],
            }
        place = places[0]
        timezone = ZoneInfo(place["timezone"])
        current = fetch_json(FORECAST, {
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "current": "temperature_2m,precipitation,wind_speed_10m",
            "timezone": timezone.key,
            "timeformat": "unixtime",
        })["current"]
        valid_at = datetime.fromtimestamp(current["time"], timezone)
        temperature = float(current["temperature_2m"])
        precipitation = float(current["precipitation"])
        wind_speed = float(current["wind_speed_10m"])
    except (URLError, TimeoutError):
        return {"ok": False, "reason": "Open-Meteo 暂时无法访问，请稍后重试。"}
    except (KeyError, TypeError, ValueError, ZoneInfoNotFoundError, OverflowError, OSError):
        return {"ok": False, "reason": "Open-Meteo 返回的当前天气数据不完整。"}

    if abs(datetime.now(timezone) - valid_at) > timedelta(minutes=45):
        return {"ok": False, "reason": "Open-Meteo 返回的数据时间超出当前天气范围。"}
    return {
        "ok": True,
        "location": location_name(place),
        "valid_at": valid_at.isoformat(timespec="minutes"),
        "timezone": timezone.key,
        "temperature_c": temperature,
        "precipitation_mm": precipitation,
        "wind_speed_kmh": wind_speed,
        "source": "Open-Meteo",
        "data_type": "当前天气模型数据",
    }


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
