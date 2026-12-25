"""M8 pytest 用的小型离线天气/建议规则：正常、缺失、户外/室内/降级分支。"""
from typing import Any

WEATHER_TABLE: dict[str, dict[str, Any]] = {
    "上海": {"condition": "阵雨", "temp_c": 8, "humidity_pct": 95},
    "北京": {"condition": "晴", "temp_c": 20, "humidity_pct": 40},
}


def fetch_weather(city: str) -> dict[str, Any] | None:
    """纯函数假天气查询：正常返回 dict；缺失城市/无数据返回 None。"""
    item = WEATHER_TABLE.get(city)
    return dict(item) if item is not None else None


def advice_route(weather: dict[str, Any] | None) -> str:
    """路由：None → fallback；阵雨/低温/高湿 → indoor；否则 outdoor。"""
    if weather is None:
        return "fallback"
    condition = str(weather.get("condition", ""))
    temp = float(weather.get("temp_c", 0))
    humidity = float(weather.get("humidity_pct", 0))
    if any(x in condition for x in ("阵雨", "雨", "雪")) or temp < 10 or humidity >= 90:
        return "indoor"
    return "outdoor"
