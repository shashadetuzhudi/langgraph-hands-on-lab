"""实验11：用「显式条件边」重写 exp10 的成绩检查图（不用 Command）。

和 exp10 的业务完全一样：检查成绩 score 是否有效（0~100）；缺失时 retry 补查，最多 max_attempts 次；
并保留 RemainingSteps 主动收尾与 recursion_limit 硬兜底两个保护。

与 exp10 的唯一区别是「路由写在哪」：
  - exp10：节点返回 Command(update=..., goto=...)，控制流藏在节点代码里；
  - exp11：节点只返回普通的部分更新 dict；去向全部在 builder.add_conditional_edges(...)
           里显式声明，由独立的纯路由函数 route_after_check(state) 返回下一个节点名。

图（所有边都在拼图处看得见）：
    START → check ──条件边 route_after_check──┬─ "judge"  → judge   → END
              ▲                              ├─ "retry"  → retry → check（普通回边）
              │                              ├─ "wrap"   → wrap    → END
              └──────────────────────────────┴─ "explain"→ explain → END

运行：在项目根目录执行  cmd /c "run.cmd M3 exp11_explicit_edges.py"
"""
import sys
from typing import Literal, TypedDict

from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.managed import RemainingSteps


class State(TypedDict, total=False):
    score: int | None          # 成绩；None 表示数据缺失
    attempts: int              # 已补查次数（由 retry 节点负责 +1）
    max_attempts: int          # 最多允许补查几次（显式业务上限）
    recover: bool              # 仅用于模拟：补查能否拿到数据（True=拿到 88 分，False=仍缺失）
    use_guard: bool            # True/默认：使用 RemainingSteps 主动保护；False：用于对比硬报错
    note: str                  # 最近一次过程说明（覆盖更新）
    result: str                # 最终判定或说明
    remaining_steps: RemainingSteps  # LangGraph 托管只读值：离 recursion_limit 还剩几步


# ============================================================================
# 节点：只返回普通的部分更新 dict，不负责跳转（对比 exp10 的 Command）
# ============================================================================

def check(state: State) -> dict:
    """检查节点：只记录本次看到的数据情况，不改 score / attempts。"""
    score = state.get("score")
    if isinstance(score, int) and 0 <= score <= 100:
        return {"note": f"检查：数据齐全（score={score}）"}
    return {"note": f"检查：数据缺失（attempts={state.get('attempts', 0)}）"}


def retry(state: State) -> dict:
    """补查节点：真正做补查时才 attempts+1；recover=True 模拟拿到 88 分，否则仍为 None。"""
    attempt = state.get("attempts", 0) + 1
    score = 88 if state.get("recover") else None
    return {"attempts": attempt, "score": score, "note": f"第 {attempt} 次补查完成（score={score}）"}


def judge(state: State) -> dict:
    """数据齐全后的判定节点（简单示例：>=60 及格）。"""
    score = state["score"]
    return {"result": f"{score} 分：{'及格' if score >= 60 else '不及格'}", "note": f"数据有效（score={score}）→ judge"}


def explain(state: State) -> dict:
    """补查次数用完后的说明节点。"""
    return {"result": f"成绩数据缺失：已补查 {state.get('attempts', 0)} 次仍未成功，停止。",
            "note": f"补查次数用完（attempts={state.get('attempts', 0)}）→ explain"}


def wrap(state: State) -> dict:
    """RemainingSteps 主动收尾节点：在框架抛错之前结束。"""
    return {"result": f"检测到 remaining_steps={state.get('remaining_steps')}，即将到达框架递归上限，"
                      f"主动停止；已补查 {state.get('attempts', 0)} 次成绩。",
            "note": f"接近框架递归上限（remaining_steps={state.get('remaining_steps')}）→ wrap"}


# ============================================================================
# 纯路由函数：只读 State、返回下一个节点名字符串；不改 State
# ============================================================================

def route_after_check(state: State) -> Literal["judge", "retry", "explain", "wrap"]:
    """check 执行完后调用，决定下一站。所有分支写在这一处，一目了然。"""
    score = state.get("score")
    attempts = state.get("attempts", 0)
    max_attempts = state.get("max_attempts", 2)

    # 1) 数据有效 → 判定节点
    if isinstance(score, int) and 0 <= score <= 100:
        return "judge"

    # 2) 框架剩余步数不多 → 主动收尾（每轮 check→retry 两步，阈值留 3 步余量）
    remaining = state.get("remaining_steps")
    if state.get("use_guard", True) and remaining is not None and remaining <= 3:
        return "wrap"

    # 3) 数据缺失但还有业务预算 → 补查
    if attempts < max_attempts:
        return "retry"

    # 4) 补查次数用完 → 说明节点
    return "explain"


# ============================================================================
# 拼图：所有边都显式声明；路由只由 add_conditional_edges 承担
# ============================================================================

builder = StateGraph(State)
for name, fn in (("check", check), ("retry", retry), ("judge", judge), ("explain", explain), ("wrap", wrap)):
    builder.add_node(name, fn)

builder.add_edge(START, "check")
builder.add_conditional_edges(
    "check",
    route_after_check,                       # 纯路由函数：返回下一个节点名
    ["judge", "retry", "explain", "wrap"],   # 显式列出所有可能的目的地
)
builder.add_edge("retry", "check")           # 普通回边：补查完回到 check 再判断
builder.add_edge("judge", END)
builder.add_edge("explain", END)
builder.add_edge("wrap", END)
graph = builder.compile()


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    cases = [
        ("A. 数据齐全（95 分）", {"score": 95, "attempts": 0, "max_attempts": 2, "recover": False}),
        ("B. 数据缺失，但补查能拿到（recover=True → 88 分）", {"score": None, "attempts": 0, "max_attempts": 2, "recover": True}),
        ("C. 数据缺失，补查到次数用完仍拿不到（recover=False）", {"score": None, "attempts": 0, "max_attempts": 2, "recover": False}),
    ]

    for title, initial in cases:
        print("=" * 78)
        print(title)
        print("初始:", initial)
        print("执行轨迹（stream_mode='updates'）：")
        for step, chunk in enumerate(graph.stream(initial, stream_mode="updates"), start=1):
            for node_name, partial_update in chunk.items():
                print(f"  [{step}] {node_name} -> {partial_update}")
        result = graph.invoke(initial)
        print("最终 attempts:", result.get("attempts"), "| result:", result.get("result"))
        print("最终 note（最近一次过程说明）:", result.get("note"))
        print()

    # D. 显式业务上限很大，但框架 recursion_limit 很小 → RemainingSteps 主动 wrap
    print("=" * 78)
    print("D. 业务上限很大（max_attempts=1000），但 recursion_limit=8 → RemainingSteps 主动 wrap")
    initial_d = {"score": None, "attempts": 0, "max_attempts": 1000, "recover": False}
    config_d = {"recursion_limit": 8}
    print("初始:", initial_d, "| config:", config_d)
    print("执行轨迹（stream_mode='updates'）：")
    for step, chunk in enumerate(graph.stream(initial_d, config_d, stream_mode="updates"), start=1):
        for node_name, partial_update in chunk.items():
            print(f"  [{step}] {node_name} -> {partial_update}")
    result_d = graph.invoke(initial_d, config_d)
    print("最终 attempts:", result_d.get("attempts"), "| result:", result_d.get("result"))
    print("最终 note（最近一次过程说明）:", result_d.get("note"))
    print()

    # E. 关闭 RemainingSteps 保护 → 只剩显式上限；步数用完被框架硬拦截
    print("=" * 78)
    print("E. 关闭 RemainingSteps 保护（use_guard=False），业务上限仍 1000，recursion_limit=8 → 硬上限抛错")
    initial_e = dict(initial_d, use_guard=False)
    try:
        graph.invoke(initial_e, config_d)
        print("意外没有报错")
    except GraphRecursionError as exc:
        print("捕获:", type(exc).__module__ + "." + type(exc).__name__)
        print("消息:", str(exc).splitlines()[0])
