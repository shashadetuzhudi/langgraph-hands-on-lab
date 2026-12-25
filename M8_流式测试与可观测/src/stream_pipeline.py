"""M8 确定性流式/可观测核心图：自定义进度事件 + 节点更新 + State 快照。

图：START → retrieving → judging → awaiting_approval → sent → END
节点内用 get_stream_writer() 发自定义事件（stream_mode="custom" 可收到）；
stream_mode="updates" 收到每个节点的部分 State 更新；"values" 收到每步完整 State 快照。
全部本地纯函数、无 LLM/网络/key，用于先稳定观察流式结构。
"""
from typing import Any, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph


class StreamState(TypedDict, total=False):
    city: str
    weather: str
    verdict: str
    status: str
    result: str


def retrieving(state: StreamState) -> dict:
    writer = get_stream_writer()
    writer({"stage": "retrieving", "progress": 0.1, "message": f"开始获取 {state['city']} 天气"})
    weather = f"{state['city']}：阵雨，8℃，湿度 95%（离线演示数据）"
    writer({"stage": "retrieving", "progress": 0.35, "message": "天气数据已取得", "weather": weather})
    return {"weather": weather}


def judging(state: StreamState) -> dict:
    writer = get_stream_writer()
    writer({"stage": "judging", "progress": 0.55, "message": "根据天气判断是否适合户外跑步"})
    verdict = "不适合户外跑步：阵雨、8℃湿冷（建议室内运动）"
    writer({"stage": "judging", "progress": 0.7, "message": verdict, "verdict": verdict})
    return {"verdict": verdict}


def awaiting_approval(state: StreamState) -> dict:
    writer = get_stream_writer()
    writer({"stage": "awaiting_approval", "progress": 0.8, "message": "等待用户确认（本离线演示不真正阻塞）"})
    return {"status": "awaiting_approval"}


def sent(state: StreamState) -> dict:
    writer = get_stream_writer()
    writer({"stage": "sent", "progress": 1.0, "message": "晨报邮件已发送（模拟）"})
    return {"status": "sent", "result": f"{state['city']} 晨报已发送（模拟）"}


def build_stream_graph():
    builder = StateGraph(StreamState)
    builder.add_node("retrieving", retrieving)
    builder.add_node("judging", judging)
    builder.add_node("awaiting_approval", awaiting_approval)
    builder.add_node("sent", sent)
    builder.add_edge(START, "retrieving")
    builder.add_edge("retrieving", "judging")
    builder.add_edge("judging", "awaiting_approval")
    builder.add_edge("awaiting_approval", "sent")
    builder.add_edge("sent", END)
    return builder.compile()
