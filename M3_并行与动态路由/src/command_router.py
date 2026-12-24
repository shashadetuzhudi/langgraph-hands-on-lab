"""M3 实验 3：用 Command 同时“更新 State + 跳转节点”做数据质量小路由。

场景：某城市的天气数据可能完整、缺失但可通过补查恢复、或补查多次仍缺失。

流程（纯函数、离线、无模型）：

    START → data_check ──返回 Command(update=..., goto=...)──┐
              ▲                                                │
              │                                                ├─ 数据完整 ─────────→ judge_node → END
              │                                                ├─ 缺失且 attempts<max → retry_fetch_node
              │                                                └─ 补查次数用完 ────→ explain_node → END
              └──────────────── 普通边回边 ────────────────────┘

与条件边的区别：
  - 条件边：节点只返回状态更新，下一站由 add_conditional_edges(...) 的独立路由函数决定；
  - Command：节点直接返回 Command(update=..., goto=...)，用一次返回同时改 State 和指定下一站。
    从 data_check 出发的路由**没有写在任何 add_edge / add_conditional_edges 里**；
    为了框架能校验/画出这些目标，返回值类型要标注 Command[Literal["judge_node", ...]]。
"""

import operator
from typing import Annotated, Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

# 补查时使用的模拟数据源：上海可补到；拉萨不在其中，补多少次都失败
RETRY_SOURCE: dict[str, dict[str, Any]] = {
    "北京": {"condition": "晴", "temp_c": 22, "aqi": 45, "wind_kmh": 9},
    "上海": {"condition": "多云", "temp_c": 20, "aqi": 55, "wind_kmh": 11},
}
REQUIRED_FIELDS = ("condition", "temp_c", "aqi", "wind_kmh")


class AuditState(TypedDict, total=False):
    city: str                                        # 要评估的城市
    weather: dict[str, Any] | None                   # 当前拿到的天气；None 表示缺失
    attempts: int                                    # 已执行的补查次数
    max_attempts: int                                # 最多补查几次
    route_note: str                                  # 最近一次路由说明（覆盖）
    route_history: Annotated[list[str], operator.add]  # 完整路由轨迹（追加）
    retry_log: Annotated[list[str], operator.add]    # 每次补查的记录（追加）
    verdict: str                                     # 最终判定
    summary: str                                     # 最终说明


def _weather_complete(weather: Any) -> bool:
    """数据完整性校验：必须是 dict，且关键字段都存在且不为 None。"""
    return isinstance(weather, dict) and all(
        weather.get(field) is not None for field in REQUIRED_FIELDS
    )


def data_check(state: AuditState) -> Command[Literal["judge_node", "retry_fetch_node", "explain_node"]]:
    """核心节点：一次返回同时完成“写 State”和“选下一站”。

    return Command(update={...}, goto="节点名")
      - update：要写入 State 的字段（走正常 reducer / 覆盖规则）
      - goto：下一站节点名（必须是已注册节点或 Send）
    它没有任何显式出边：data_check 之后去哪全由这里返回的 goto 决定。

    返回类型标注 Command[Literal[...]] 告诉 LangGraph 可能的目标，
    图渲染/校验才能画出三条虚线；不标注也能跑但画不出路由。
    """
    weather = state.get("weather")
    attempts = state.get("attempts", 0)
    max_attempts = state.get("max_attempts", 2)

    # 分支 1：数据齐全 → 判断节点（可以顺手把 route_note 一起更新）
    if _weather_complete(weather):
        note = f"数据齐全（attempts={attempts}）→ judge_node"
        return Command(
            update={"route_note": note, "route_history": [note]},
            goto="judge_node",
        )

    # 分支 2：数据缺失且还有补查预算 → 更新 attempts 并跳去补查节点
    if attempts < max_attempts:
        note = f"数据缺失（attempts={attempts}）→ retry_fetch_node（第 {attempts + 1} 次补查）"
        return Command(
            update={
                "route_note": note,
                "route_history": [note],
                "attempts": attempts + 1,      # 同时在 update 里递增补查计数
            },
            goto="retry_fetch_node",
        )

    # 分支 3：补查次数用完 → 去说明节点，给出可解释的结束语
    note = f"补查次数用完（attempts={attempts}）→ explain_node"
    return Command(
        update={"route_note": note, "route_history": [note]},
        goto="explain_node",
    )


def retry_fetch_node(state: AuditState) -> dict[str, Any]:
    """补查节点：根据 attempts 已经是第几次，去模拟数据源重查。"""
    city = state.get("city", "")
    attempt = state.get("attempts", 0)
    record = RETRY_SOURCE.get(city)
    if record is None:
        return {"weather": None, "retry_log": [f"第 {attempt} 次补查[{city}]：仍无数据"]}
    return {"weather": dict(record), "retry_log": [f"第 {attempt} 次补查[{city}]：取到数据"]}


def judge_node(state: AuditState) -> dict[str, Any]:
    """数据齐全后的判断节点（简单规则示例）。"""
    city = state.get("city", "")
    weather = state.get("weather") or {}
    reasons: list[str] = []
    if weather.get("aqi", 0) > 100:
        reasons.append(f"AQI {weather.get('aqi')} 超过 100")
    if weather.get("temp_c", 0) < 10:
        reasons.append(f"气温 {weather.get('temp_c')}℃ 低于 10℃")
    if weather.get("wind_kmh", 0) > 20:
        reasons.append(f"风速 {weather.get('wind_kmh')} km/h 高于 20 km/h")

    if reasons:
        verdict = "不适合户外跑步：" + "；".join(reasons)
    else:
        verdict = "适合户外跑步"
    summary = (
        f"城市 {city} 数据齐全：{weather.get('condition')}，{weather.get('temp_c')}℃，"
        f"AQI {weather.get('aqi')}，风速 {weather.get('wind_kmh')} km/h。判定：{verdict}。"
    )
    return {"verdict": verdict, "summary": summary}


def explain_node(state: AuditState) -> dict[str, Any]:
    """补查次数用完后的说明节点：明确告诉调用方为什么没有判定。"""
    city = state.get("city", "")
    attempts = state.get("attempts", 0)
    return {
        "verdict": "无法判断（数据缺失）",
        "summary": (
            f"城市 {city} 经过 {attempts} 次补查仍没有完整天气数据，无法评估是否适合户外跑步。"
            "已停止补查，避免继续空转消耗预算。"
        ),
    }


def build_command_router():
    """构建 Command 路由小图。注意 data_check 没有显式出边，去向由 Command.goto 决定。"""
    builder = StateGraph(AuditState)

    builder.add_node("data_check", data_check)
    builder.add_node("retry_fetch_node", retry_fetch_node)
    builder.add_node("judge_node", judge_node)
    builder.add_node("explain_node", explain_node)

    builder.add_edge(START, "data_check")
    builder.add_edge("retry_fetch_node", "data_check")   # 补查后回到检查节点（普通回边）
    builder.add_edge("judge_node", END)
    builder.add_edge("explain_node", END)

    return builder.compile()
