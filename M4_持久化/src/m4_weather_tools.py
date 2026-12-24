"""M4 真实天气工具：用 @tool 包装公共 QWeatherClient（真实和风天气只读 API）。

两个只读工具：
  get_weather_now(city)   当前实况天气
  get_air_quality(city)   当前空气质量
统一返回 JSON 字符串：成功 {"ok": true, "data": ...}；可预期失败 {"ok": false, "error": "原因"}。
凭据只经 common.labconfig 读取；不打印、不落盘。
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
    """懒加载并复用 QWeatherClient（进程内缓存城市名解析）。"""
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
    """查询指定城市【当前的真实天气实况】（和风天气 API）。

    适用于用户询问某城市现在/此刻的天气、气温、体感、湿度、风况。
    city 填中文城市名，例如“北京”“上海”“广州”。
    返回 JSON 字符串：ok=true 时 data 含 city/condition/temp_c/feels_like_c/humidity_pct/
    wind_dir/wind_scale/wind_speed_kmh/precip_mm/observed_at/source；失败时 ok=false + error。
    """
    try:
        return _ok(get_client().weather_now(city))
    except WeatherError as exc:
        return _fail(exc)


@tool
def get_air_quality(city: str) -> str:
    """查询指定城市【当前真实的空气质量】（和风天气 API），用于判断空气是否适合户外运动。

    city 填中文城市名，例如“北京”“上海”“成都”。
    返回 JSON 字符串：ok=true 时 data 含 city/aqi/category/primary_pollutant/index_code/
    index_name/source；失败时 ok=false + error。
    """
    try:
        return _ok(get_client().air_quality(city))
    except WeatherError as exc:
        return _fail(exc)


WEATHER_TOOLS = [get_weather_now, get_air_quality]
