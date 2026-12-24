"""M3 实验 4：显式循环上限 + RemainingSteps 主动收尾 + recursion_limit 硬兜底。

业务场景：一个总是不稳定（这里故意做成始终失败或第 N 次才成功）的采集节点，
每次失败后根据条件边决定：成功就收尾 / 还没到上限就再来一次 / 到上限就返回可解释的失败说明。

三层控制：
  1. 业务显式上限（max_attempts）：由自己写的计数器控制；到上限走 stop_max_attempts 节点，
     返回 status="stopped_explicit_cap" 和人类可读 summary —— 不抛异常、不空转烧预算。
  2. RemainingSteps 主动收尾：LangGraph 的托管值，节点可读取“离 recursion_limit 还剩几步”。
     路由在剩余步数 <= 2 时主动转去 wrap_up_remaining，优雅结束，不让框架抛错。
  3. recursion_limit 硬兜底：当显式上限很大且没有主动收尾时，运行时在超出步数后抛
     langgraph.errors.GraphRecursionError；这是最后防线，不是业务错误处理。

全部纯函数、离线、无模型。
"""

import operator
from typing import Annotated, Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.managed import RemainingSteps


class LoopState(TypedDict, total=False):
    attempts: int                                      # 已经尝试了几次
    max_attempts: int                                  # 显式业务上限
    succeed_on_attempt: int                            # 第几次尝试会成功；0 表示永远失败
    success: bool                                      # 最近一次尝试是否成功
    status: str                                        # success / stopped_explicit_cap / stopped_remaining_steps
    summary: str                                       # 可解释的结果说明
    log: Annotated[list[str], operator.add]            # 每次尝试的记录（追加）
    remaining_steps: RemainingSteps                    # 托管只读值：离 recursion_limit 还剩多少步（不需/不能由用户写入）


def flaky_work(state: LoopState) -> dict[str, Any]:
    """不稳定的工作节点：attempts+1；达到 succeed_on_attempt 才算成功。

    读取 state["remaining_steps"] 只是观察；写入 State 的只有 attempts/success/log。
    """
    attempt = state.get("attempts", 0) + 1
    target = state.get("succeed_on_attempt", 0)
    success = target > 0 and attempt >= target
    remaining = state.get("remaining_steps")
    log_line = f"第 {attempt} 次尝试：{'成功' if success else '失败'}（remaining_steps={remaining}）"
    return {"attempts": attempt, "success": success, "log": [log_line]}


def route_after_work(
    state: LoopState,
) -> Literal["work", "report_success", "stop_max_attempts", "wrap_up_remaining"]:
    """主动版路由：成功优先；否则快撞框架上限就主动收尾；再否则看显式业务上限。"""
    if state.get("success"):
        return "report_success"
    if state.get("remaining_steps", 10**9) <= 2:
        return "wrap_up_remaining"
    if state.get("attempts", 0) >= state.get("max_attempts", 3):
        return "stop_max_attempts"
    return "work"


def route_without_remaining_guard(
    state: LoopState,
) -> Literal["work", "report_success", "stop_max_attempts"]:
    """不加 RemainingSteps 保护的版本：只靠显式上限；上限过大时会被 recursion_limit 硬拦截。"""
    if state.get("success"):
        return "report_success"
    if state.get("attempts", 0) >= state.get("max_attempts", 3):
        return "stop_max_attempts"
    return "work"


def report_success(state: LoopState) -> dict[str, Any]:
    """成功收尾节点。"""
    attempts = state.get("attempts", 0)
    return {
        "status": "success",
        "summary": f"第 {attempts} 次尝试成功，停止重试。",
    }


def stop_max_attempts(state: LoopState) -> dict[str, Any]:
    """显式业务上限收尾节点：返回可解释的失败，而不是异常或无限重试。"""
    attempts = state.get("attempts", 0)
    max_attempts = state.get("max_attempts", 3)
    return {
        "status": "stopped_explicit_cap",
        "summary": (
            f"已尝试 {attempts} 次仍失败，达到显式业务上限 max_attempts={max_attempts}，停止重试。"
            "这是可解释的业务失败结果（非异常崩溃）；真实项目可在此返回降级数据或告警。"
        ),
    }


def wrap_up_remaining(state: LoopState) -> dict[str, Any]:
    """RemainingSteps 主动收尾节点：在框架抛 GraphRecursionError 之前优雅退出。"""
    attempts = state.get("attempts", 0)
    remaining = state.get("remaining_steps")
    return {
        "status": "stopped_remaining_steps",
        "summary": (
            f"检测到 remaining_steps={remaining}，即将达到框架递归上限，主动收尾停止重试；"
            f"已尝试 {attempts} 次。"
        ),
    }


def build_loop_graph(*, guard_with_remaining_steps: bool = True):
    """构建带循环的小图。

    guard_with_remaining_steps=True  : 使用 RemainingSteps 主动收尾版本（推荐）。
    guard_with_remaining_steps=False : 不设主动收尾，仅靠显式上限与 recursion_limit 兜底（用于演示硬报错）。
    """
    builder = StateGraph(LoopState)
    builder.add_node("work", flaky_work)
    builder.add_node("report_success", report_success)
    builder.add_node("stop_max_attempts", stop_max_attempts)
    builder.add_node("wrap_up_remaining", wrap_up_remaining)

    builder.add_edge(START, "work")
    route = route_after_work if guard_with_remaining_steps else route_without_remaining_guard
    builder.add_conditional_edges(
        "work",
        route,
        ["work", "report_success", "stop_max_attempts", "wrap_up_remaining"],
    )
    builder.add_edge("report_success", END)
    builder.add_edge("stop_max_attempts", END)
    builder.add_edge("wrap_up_remaining", END)
    return builder.compile()
