"""M2 真实天气工具：用 LangChain @tool 包装 common.qweather.QWeatherClient。

三个只读工具（真实调用和风天气 API，不是模拟数据）：
  get_weather_now(city)              当前实况天气
  get_weather_forecast(city, days)   未来 3 天或 7 天逐日预报
  get_air_quality(city)              当前空气质量（AQI 等）

约定：
  - 工具统一返回 JSON 字符串：成功 {"ok": true, "data": ...}；可预期失败 {"ok": false, "error": ...}。
    这样模型能看懂失败原因并如实告诉用户，而不是让程序崩溃。
  - @tool 的函数名、参数注解、docstring 都会变成给模型看的工具 Schema/说明书，要写清楚。
  - 凭据只经 common.labconfig 读取，任何输出都不含 key。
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
    """懒加载并复用唯一的 QWeatherClient（进程内复用城市名缓存）。"""
    global _client
    if _client is None:
        cfg = load_config()
        w = cfg.require_weather()          # 缺少 [qweather] 时给出中文提示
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

    返回 JSON 字符串：成功时 {"ok": true, "data": {city, condition, temp_c, feels_like_c,
    humidity_pct, wind_dir, wind_scale, wind_speed_kmh, precip_mm, observed_at, source}}；
    失败时 {"ok": false, "error": "原因"}。
    """
    try:
        return _ok(get_client().weather_now(city))
    except WeatherError as exc:
        return _fail(exc)


@tool
def get_weather_forecast(city: str, days: int = 3) -> str:
    """查询指定城市【未来逐日天气预报】（和风天气 API）。

    适用于用户询问今天、明天、未来几天某城市的天气、气温范围、降水情况。
    city 填中文城市名，例如“北京”“上海”；days 只能是整数 3 或 7（默认 3 天）。

    返回 JSON 字符串：成功时 {"ok": true, "data": {city, days, forecast: [
    {date, day_condition, night_condition, temp_min_c, temp_max_c, precip_mm,
    wind_dir_day, wind_scale_day, source}, ...]}}；失败时 {"ok": false, "error": "原因"}。
    """
    try:
        return _ok(get_client().weather_forecast(city, days))
    except WeatherError as exc:
        return _fail(exc)


@tool
def get_air_quality(city: str) -> str:
    """查询指定城市【当前真实的空气质量】（和风天气 API），用于判断空气是否适合户外运动。

    city 填中文城市名，例如“北京”“上海”“成都”。

    返回 JSON 字符串：成功时 {"ok": true, "data": {city, aqi, category, primary_pollutant,
    index_code, index_name, source}}；失败时 {"ok": false, "error": "原因"}。
    """
    try:
        return _ok(get_client().air_quality(city))
    except WeatherError as exc:
        return _fail(exc)


# 注册给模型 / create_agent / 手写工具节点共用的工具清单
WEATHER_TOOLS = [get_weather_now, get_weather_forecast, get_air_quality]
