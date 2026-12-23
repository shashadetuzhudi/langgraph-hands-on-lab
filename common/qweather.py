"""真实和风天气（QWeather）只读 HTTP 客户端，供 M2 的真实天气工具复用。

接口来自既有项目验证过的三个只读端点：
  /geo/v2/city/lookup          城市名 → LocationID / 经纬度 / 标准城市名
  /v7/weather/now              实况天气
  /v7/weather/{3,7}d           逐日预报
  /airquality/v1/current/...   当前空气质量

设计：
  - 凭据只从 common.labconfig.WeatherSettings 传入，不在代码/日志中出现。
  - 返回结构化 dict（英文键、数值尽量转成数字），方便 LLM 工具与代码校验。
  - 可预期错误统一包成 WeatherError 子类，调用方可以安全地把原因展示给用户。
"""
from __future__ import annotations

import threading
from typing import Any

import requests


class WeatherError(RuntimeError):
    """可预期的天气查询错误（城市不存在、上游失败、参数非法等）。"""


class CityNotFound(WeatherError):
    pass


class UpstreamError(WeatherError):
    pass


def _number(value: Any) -> Any:
    """把 API 返回的数字字符串转成 int/float；不是数字就原样返回。"""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return value
    return int(number) if number.is_integer() else number


class QWeatherClient:
    """和风天气只读客户端：线程安全的城市缓存 + 三个查询方法。"""

    def __init__(self, api_key: str, api_host: str, timeout: float = 10.0, trust_env: bool = False):
        if not api_key or not api_host:
            raise WeatherError("和风天气 api_key / api_host 不能为空")
        self._timeout = timeout
        self._api_host = api_host.rstrip("/")
        self._session = requests.Session()
        self._session.trust_env = trust_env
        self._session.headers.update({"X-QW-Api-Key": api_key, "Accept": "application/json"})
        self._geo_cache: dict[str, tuple[str, str, str, str]] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ HTTP
    def _get(self, path: str, **params: Any) -> dict[str, Any]:
        try:
            response = self._session.get(self._api_host + path, params=params, timeout=self._timeout)
        except requests.Timeout as exc:
            raise UpstreamError("和风天气请求超时") from exc
        except requests.RequestException as exc:
            # 不把异常里的 URL/请求头（可能含凭据）直接暴露给调用方或模型
            raise UpstreamError("连接和风天气服务失败") from exc
        if response.status_code >= 400:
            raise UpstreamError(f"和风天气返回 HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise UpstreamError("和风天气返回了非 JSON 响应") from exc
        if not isinstance(payload, dict):
            raise UpstreamError("和风天气返回了意外的数据结构")
        code = payload.get("code")
        if code not in (None, "200"):
            raise UpstreamError(f"和风天气返回业务错误码：{code}")
        return payload

    # ------------------------------------------------------------------ geo
    def locate(self, city: str) -> tuple[str, str, str, str]:
        """返回 (LocationID, 纬度, 经度, 标准城市名)。"""
        name = (city or "").strip()
        if not name:
            raise CityNotFound("请提供城市名")
        if len(name) > 64:
            raise CityNotFound("城市名长度需在 1..64 个字符之间")
        with self._lock:
            cached = self._geo_cache.get(name)
        if cached is not None:
            return cached

        data = self._get("/geo/v2/city/lookup", location=name)
        locations = data.get("location") or []
        if not locations or not locations[0].get("id"):
            raise CityNotFound(f"找不到城市：{name}")
        item = locations[0]
        result = (str(item["id"]), str(item["lat"]), str(item["lon"]), str(item["name"]))
        with self._lock:
            self._geo_cache[name] = result
        return result

    # ------------------------------------------------------------------ weather now
    def weather_now(self, city: str) -> dict[str, Any]:
        location_id, _, _, name = self.locate(city)
        now = self._get("/v7/weather/now", location=location_id).get("now")
        if not isinstance(now, dict):
            raise UpstreamError("实况天气数据暂不可用")
        return {
            "city": name,
            "condition": now.get("text", ""),
            "temp_c": _number(now.get("temp")),
            "feels_like_c": _number(now.get("feelsLike")),
            "humidity_pct": _number(now.get("humidity")),
            "wind_dir": now.get("windDir", ""),
            "wind_scale": now.get("windScale", ""),
            "wind_speed_kmh": _number(now.get("windSpeed")),
            "precip_mm": _number(now.get("precip")),
            "observed_at": now.get("obsTime", ""),
            "source": "QWeather /v7/weather/now",
        }

    # ------------------------------------------------------------------ forecast
    def weather_forecast(self, city: str, days: int = 3) -> dict[str, Any]:
        if days not in (3, 7):
            raise WeatherError("days 仅支持整数 3 或 7")
        location_id, _, _, name = self.locate(city)
        daily = self._get(f"/v7/weather/{days}d", location=location_id).get("daily")
        if not isinstance(daily, list):
            raise UpstreamError("逐日预报数据暂不可用")
        forecast = []
        for item in daily:
            forecast.append({
                "date": item.get("fxDate", ""),
                "day_condition": item.get("textDay", ""),
                "night_condition": item.get("textNight", ""),
                "temp_min_c": _number(item.get("tempMin")),
                "temp_max_c": _number(item.get("tempMax")),
                "precip_mm": _number(item.get("precip")),
                "wind_dir_day": item.get("windDirDay", ""),
                "wind_scale_day": item.get("windScaleDay", ""),
                "source": f"QWeather /v7/weather/{days}d",
            })
        return {"city": name, "days": days, "forecast": forecast}

    # ------------------------------------------------------------------ air quality
    def air_quality(self, city: str) -> dict[str, Any]:
        _, latitude, longitude, name = self.locate(city)
        air = self._get(f"/airquality/v1/current/{latitude}/{longitude}")
        indexes = air.get("indexes") or []
        if not indexes or not isinstance(indexes[0], dict):
            raise UpstreamError("空气质量数据暂不可用")
        current = indexes[0]
        pollutant = current.get("primaryPollutant") or {}
        aqi_display = current.get("aqiDisplay")
        if aqi_display is None:
            aqi_display = current.get("aqi")
        return {
            "city": name,
            "aqi": _number(aqi_display),
            "category": current.get("category", ""),
            "primary_pollutant": pollutant.get("name") if isinstance(pollutant, dict) else None,
            "index_code": current.get("code", ""),
            "index_name": current.get("name", ""),
            "source": "QWeather /airquality/v1/current",
        }
