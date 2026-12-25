"""M9 离线公共：确定性空气质量子图（不调用 LLM/网络）。

子图：START → fetch_air → judge_air → END
AirState: city / air_data / verdict
"""
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

# 本地确定性假空气质量数据（仅离线实验用；真实阶段才接和风 API）
AIR_TABLE: dict[str, dict[str, Any]] = {
    "上海": {"aqi": 50, "category": "优", "primary_pollutant": "无", "source": "offline_fake_air"},
    "北京": {"aqi": 31, "category": "优", "primary_pollutant": "无", "source": "offline_fake_air"},
    "昆明": {"aqi": 42, "category": "优", "primary_pollutant": "无", "source": "offline_fake_air"},
    "石家庄": {"aqi": 118, "category": "轻度污染", "primary_pollutant": "PM2.5", "source": "offline_fake_air"},
}
WEATHER_TABLE: dict[str, str] = {
    "上海": "阵雨，8℃",
    "北京": "晴，20℃",
    "昆明": "晴，15℃",
    "石家庄": "霾，6℃",
}


def lookup_air(city: str) -> dict[str, Any] | None:
    item = AIR_TABLE.get(city)
    return dict(item) if item is not None else None


def lookup_weather(city: str) -> str:
    return WEATHER_TABLE.get(city, "无天气数据")


class AirState(TypedDict, total=False):
    city: str
    air_data: dict[str, Any] | None
    verdict: str


def fetch_air(state: AirState) -> dict:
    return {"air_data": lookup_air(state.get("city", ""))}


def judge_air(state: AirState) -> dict:
    data = state.get("air_data")
    if not data:
        return {"verdict": "unknown"}
    aqi = int(data.get("aqi", 999))
    if aqi <= 100:
        return {"verdict": "acceptable"}
    return {"verdict": "unhealthy"}


def build_air_subgraph(checkpointer=None):
    builder = StateGraph(AirState)
    builder.add_node("fetch_air", fetch_air)
    builder.add_node("judge_air", judge_air)
    builder.add_edge(START, "fetch_air")
    builder.add_edge("fetch_air", "judge_air")
    builder.add_edge("judge_air", END)
    return builder.compile(checkpointer=checkpointer)
