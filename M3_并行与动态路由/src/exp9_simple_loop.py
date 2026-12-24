"""M3 极简循环控制示例（exp4 的简化版）：显式上限 + RemainingSteps 主动收尾 + recursion_limit 硬兜底。

业务：一个总是不稳定（这里用 succeed_on 模拟第几次才成功；0 表示永远失败）的 work 节点，
每次失败就沿条件边回自己再来一次，直到：
  1. 成功 → done → END
  2. 显式业务上限 max_attempts 到了 → stop → END（返回可解释的业务失败）
  3. RemainingSteps 快撞框架递归上限（<=2）→ wrap → END（主动优雅收尾，不等框架抛错）

图（同一个工作节点 + 4 个出口）：
    START → work ──条件边 route──┬─ 成功 ─────────────→ done  → END
               ▲                 ├─ remaining_steps<=2 → wrap  → END
               │                 ├─ attempts>=max_attempts → stop → END
               └─────────────────┴─ 否则回 work（条件自环）

运行：在项目根目录执行  cmd /c "run.cmd M3 exp9_simple_loop.py"
"""
import sys
from typing import Literal, TypedDict

from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.managed import RemainingSteps


class State(TypedDict, total=False):
    attempts: int                  # 已尝试次数
    max_attempts: int              # 显式业务上限
    succeed_on: int                # 第几次尝试会成功；0 表示永远失败
    status: str                    # 最终状态：success / stopped_max_attempts / stopped_remaining_steps
    message: str                   # 每次尝试的过程说明；最后被终端节点的总结覆盖
    remaining_steps: RemainingSteps  # 托管只读值：离 recursion_limit 还剩几步（节点不需要返回它）


def work(state: State) -> dict:
    """失败重试点：attempts+1，并把本次结果与 remaining_steps 写进 message 供观察。"""
    attempt = state.get("attempts", 0) + 1
    target = state.get("succeed_on", 0)
    success = target > 0 and attempt >= target
    remaining = state.get("remaining_steps")
    return {
        "attempts": attempt,
        "message": f"第 {attempt} 次尝试：{'成功' if success else '失败'}（remaining_steps={remaining}）",
    }


def route(state: State) -> Literal["work", "done", "stop", "wrap"]:
    """条件边路由函数：成功优先，其次看框架剩余步数保底，最后看显式业务上限。"""
    attempts = state.get("attempts", 0)
    target = state.get("succeed_on", 0)
    if target > 0 and attempts >= target:
        return "done"
    if state.get("remaining_steps", 10**9) <= 2:
        return "wrap"
    if attempts >= state.get("max_attempts", 3):
        return "stop"
    return "work"


def route_no_guard(state: State) -> Literal["work", "done", "stop"]:
    """不带 RemainingSteps 保护的版本：只靠显式上限；上限太大时会被 recursion_limit 硬拦截。"""
    attempts = state.get("attempts", 0)
    target = state.get("succeed_on", 0)
    if target > 0 and attempts >= target:
        return "done"
    if attempts >= state.get("max_attempts", 3):
        return "stop"
    return "work"


def done(state: State) -> dict:
    return {"status": "success", "message": f"第 {state['attempts']} 次尝试成功，停止重试。"}


def stop(state: State) -> dict:
    return {
        "status": "stopped_max_attempts",
        "message": f"已尝试 {state['attempts']} 次仍失败，达到显式上限 max_attempts={state.get('max_attempts', 3)}，停止重试。",
    }


def wrap(state: State) -> dict:
    return {
        "status": "stopped_remaining_steps",
        "message": f"检测到 remaining_steps={state.get('remaining_steps')}，即将到达框架递归上限，主动收尾停止；已尝试 {state['attempts']} 次。",
    }


def build_graph(guard: bool = True):
    """guard=True 使用 RemainingSteps 主动保护；guard=False 用于演示硬上限 GraphRecursionError。"""
    builder = StateGraph(State)
    builder.add_node("work", work)
    builder.add_node("done", done)
    builder.add_node("stop", stop)
    builder.add_node("wrap", wrap)
    builder.add_edge(START, "work")
    builder.add_conditional_edges("work", route if guard else route_no_guard,
                                  ["work", "done", "stop", "wrap"])
    builder.add_edge("done", END)
    builder.add_edge("stop", END)
    builder.add_edge("wrap", END)
    return builder.compile()


graph = build_graph(guard=True)
graph_no_guard = build_graph(guard=False)


def show_stream(g, initial, config=None):
    """打印每次节点执行的部分更新（教学观察用）。"""
    for step, chunk in enumerate(g.stream(initial, config, stream_mode="updates"), start=1):
        for node_name, partial_update in chunk.items():
            print(f"  [{step}] {node_name} -> {partial_update}")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    print("=" * 78)
    print("1) 显式业务上限：max_attempts=3，永远失败（succeed_on=0）")
    init1 = {"attempts": 0, "max_attempts": 3, "succeed_on": 0}
    show_stream(graph, init1)
    r1 = graph.invoke(init1)
    print("最终:", r1["status"], "|", r1["message"], "\n")

    print("=" * 78)
    print("2) 可成功：succeed_on=2，max_attempts=5 → 第 2 次成功后立即停止")
    init2 = {"attempts": 0, "max_attempts": 5, "succeed_on": 2}
    r2 = graph.invoke(init2)
    print("最终:", r2["status"], "| attempts =", r2["attempts"], "|", r2["message"], "\n")

    print("=" * 78)
    print("3) RemainingSteps 主动收尾：max_attempts=1000，recursion_limit=8（远未到业务上限就快撞框架上限）")
    init3 = {"attempts": 0, "max_attempts": 1000, "succeed_on": 0}
    config3 = {"recursion_limit": 8}
    show_stream(graph, init3, config3)
    r3 = graph.invoke(init3, config3)
    print("最终:", r3["status"], "| attempts =", r3["attempts"], "|", r3["message"], "\n")

    print("=" * 78)
    print("4) 不设 RemainingSteps 保护：max_attempts=1000，recursion_limit=8 → 框架硬上限抛错")
    try:
        graph_no_guard.invoke(init3, config3)
        print("意外没有报错")
    except GraphRecursionError as exc:
        print("捕获:", type(exc).__module__ + "." + type(exc).__name__)
        print("消息:", str(exc).splitlines()[0])
