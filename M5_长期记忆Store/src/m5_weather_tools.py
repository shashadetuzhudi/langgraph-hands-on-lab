"""M5 真实天气工具（供真实 LLM + Store 实战使用）：两个只读和风天气工具。

与 M4 的天气工具同思路，但放在 M5 章节内（章节代码不跨章 import）。
成功返回 {"ok": true, "data": ...}；可预期失败返回 {"ok": false, "error": "原因"}。
"""
import json
import sys
from pathlib import Path

from langchain.tools import tool

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from common.labconfig import load_config  # noqa: E402
from common.qweather import QWeatherClient, WeatherError  # noqa: E402

_client: QWeatherClient | None = None


def get_client() -> QWeatherClient:
    global _client
    if _client is None:
        cfg = load_config()
        w = cfg.require_weather()
        _client = QWeatherClient(w.api_key, w.api_host, timeout=w.timeout, trust_env=w.trust_env)
    return _client


def _ok(data: object) -> str:
    return json.dumps({"ok": True, "data": data}, ensure_ascii=False)


def _fail(exc: WeatherError) -> str:
    return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)


@tool
def get_weather_now(city: str) -> str:
    """查询指定城市【当前真实天气实况】（和风天气 API）。

    用于询问某城市现在/此刻的天气、气温、体感、湿度、风况。city 填中文城市名。
    返回 JSON 字符串：ok=true 时 data 含 city/condition/temp_c/feels_like_c/humidity_pct/
    wind_dir/wind_scale/wind_speed_kmh/precip_mm/observed_at/source；失败时 ok=false+error。
    """
    try:
        return _ok(get_client().weather_now(city))
    except WeatherError as exc:
        return _fail(exc)


@tool
def get_air_quality(city: str) -> str:
    """查询指定城市【当前真实空气质量】（和风天气 API），用于判断是否适合户外运动。

    city 填中文城市名。返回 JSON 字符串：ok=true 时 data 含 city/aqi/category/
    primary_pollutant/index_code/index_name/source；失败时 ok=false+error。
    """
    try:
        return _ok(get_client().air_quality(city))
    except WeatherError as exc:
        return _fail(exc)


WEATHER_TOOLS = [get_weather_now, get_air_quality]
