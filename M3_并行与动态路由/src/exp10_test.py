"""实验10：成绩检查图 = exp8（Command 小路由）+ exp9（循环保护）。

业务：检查成绩 score 是否有效（0~100）；数据缺失时用 retry 补查，最多补查 max_attempts 次。

在 exp8 基础上加入 exp9 的两层保护：
  1. RemainingSteps 主动收尾：check 发现离框架递归上限很近（remaining_steps<=3）时，
     返回 Command(... goto="wrap")，在框架抛错之前优雅结束；
     （这里每轮循环有 check→retry 两个节点，比 exp9 的单节点自环更耗步数，所以阈值放宽到 3）
  2. recursion_limit 硬兜底：把 use_guard 设为 False 时关闭主动保护，步数用完会抛
     langgraph.errors.GraphRecursionError，由调用方 try/except 捕获。

图：
    START → check ──Command(goto=...)──┬─ 数据有效 ──────────────→ judge   → END
              ▲                        ├─ remaining_steps<=2 ────→ wrap    → END
              │                        ├─ 缺失且 attempts<max ───→ retry → check（普通回边）
              └────────────────────────┤
                                       └─ 补查次数用完 ──────────→ explain → END

运行：在项目根目录执行  cmd /c "run.cmd M3 exp10_test.py"
"""
import sys
from typing import Literal, TypedDict

from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.managed import RemainingSteps
from langgraph.types import Command


class State(TypedDict, total=False):
    score: int | None          # 成绩；None 表示数据缺失
    attempts: int              # 已补查次数
    max_attempts: int          # 最多允许补查几次（显式业务上限）
    recover: bool              # 仅用于模拟：补查能否拿到数据（True=拿到 88 分，False=仍缺失）
    use_guard: bool            # True/默认：使用 RemainingSteps 主动保护；False：用于对比硬报错
    note: str                  # 最近一次路由说明（覆盖更新）
    result: str                # 最终判定或说明
    remaining_steps: RemainingSteps  # LangGraph 托管只读值：离 recursion_limit 还剩几步


def check(state: State) -> Command[Literal["judge", "retry", "explain", "wrap"]]:
    """核心节点：返回 Command，一次完成“改 State + 指定下一个节点”。"""
    score = state.get("score")
    attempts = state.get("attempts", 0)
    max_attempts = state.get("max_attempts", 2)

    # 分支 1：数据有效（成功）→ 顺手更新 note，再 goto judge
    if isinstance(score, int) and 0 <= score <= 100:
        note = f"数据齐全：score={score} → judge"
        return Command(update={"note": note}, goto="judge")

    # 分支 2（exp9 新增）：框架剩余步数不多 → 主动收尾，不等 GraphRecursionError
    remaining = state.get("remaining_steps")
    if state.get("use_guard", True) and remaining is not None and remaining <= 3:
        note = f"接近框架递归上限（remaining_steps={remaining}）→ wrap"
        return Command(update={"note": note}, goto="wrap")

    # 分支 3：数据缺失但还有业务预算 → 同一个 Command 里 attempts+1，并 goto retry
    if attempts < max_attempts:
        note = f"数据缺失（attempts={attempts}）→ retry（第 {attempts + 1} 次补查）"
        return Command(
            update={"attempts": attempts + 1, "note": note},
            goto="retry",
        )

    # 分支 4：补查次数用完 → 更新说明并 goto explain
    note = f"补查次数用完（attempts={attempts}）→ explain"
    return Command(update={"note": note}, goto="explain")


def retry(state: State) -> dict:
    """补查节点（普通节点）：recover=True 模拟拿到 88 分，否则仍为 None。"""
    return {"score": 88 if state.get("recover") else None}


def judge(state: State) -> dict:
    """数据齐全后的判定节点（简单示例：>=60 及格）。"""
    score = state["score"]
    return {"result": f"{score} 分：{'及格' if score >= 60 else '不及格'}"}


def explain(state: State) -> dict:
    """补查次数用完后的说明节点。"""
    return {"result": f"成绩数据缺失：已补查 {state.get('attempts', 0)} 次仍未成功，停止。"}


def wrap(state: State) -> dict:
    """RemainingSteps 主动收尾节点（exp9 新增）：在框架抛错之前结束。"""
    return {
        "result": (
            f"检测到 remaining_steps={state.get('remaining_steps')}，即将到达框架递归上限，"
            f"主动停止；已补查 {state.get('attempts', 0)} 次成绩。"
        )
    }


# 拼图：只有 START→check、retry→check 回边，以及各终端节点 → END；
# check 的去向由 Command.goto 决定，不需要写条件边。
builder = StateGraph(State)
for name, fn in (("check", check), ("retry", retry), ("judge", judge), ("explain", explain), ("wrap", wrap)):
    builder.add_node(name, fn)
builder.add_edge(START, "check")
builder.add_edge("retry", "check")      # 普通回边：补查完回到 check 再判断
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

        # stream：看每个节点的部分更新，以及 check 每次怎么改状态/跳转
        print("执行轨迹（stream_mode='updates'）：")
        for step, chunk in enumerate(graph.stream(initial, stream_mode="updates"), start=1):
            for node_name, partial_update in chunk.items():
                print(f"  [{step}] {node_name} -> {partial_update}")

        # invoke：拿最终 State
        result = graph.invoke(initial)
        print("最终 attempts:", result.get("attempts"), "| result:", result.get("result"))
        print("最终 note（最近一次路由）:", result.get("note"))
        print()

    # D. 新增：显式业务上限很大，但框架 recursion_limit 很小 → RemainingSteps 主动收尾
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
    print("最终 note（最近一次路由）:", result_d.get("note"))
    print()

    # E. 新增：关闭 RemainingSteps 保护 → 只剩显式上限；步数用完被框架硬拦截
    print("=" * 78)
    print("E. 关闭 RemainingSteps 保护（use_guard=False），业务上限仍 1000，recursion_limit=8 → 硬上限抛错")
    initial_e = dict(initial_d, use_guard=False)
    try:
        graph.invoke(initial_e, config_d)
        print("意外没有报错")
    except GraphRecursionError as exc:
        print("捕获:", type(exc).__module__ + "." + type(exc).__name__)
        print("消息:", str(exc).splitlines()[0])
