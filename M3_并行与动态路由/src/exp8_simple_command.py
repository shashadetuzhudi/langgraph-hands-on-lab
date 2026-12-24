"""M3 极简 Command 示例（exp3 的简化版）：一个节点返回 Command，同时“更新 State + 跳转”。

业务：检查一个学生成绩 score 是否可用（0~100 的整数）。
    数据齐全       → Command(update={"note": ...}, goto="judge")     直接判定
    数据缺失且还有补查次数 → Command(update={"attempts": +1, "note": ...}, goto="retry")  补查
    补查次数用完   → Command(update={"note": ...}, goto="explain")   给出说明并停止

架构：
    START → check ──Command(goto=...)──┬─→ judge   → END
              ▲                        ├─→ retry → check（普通回边，形成有限循环）
              └────────────────────────┘
                                       └─→ explain → END

关键：check 没有任何 add_edge / add_conditional_edges 出边；去向全由它返回的
      Command(update=..., goto=...) 决定。返回值类型标注 Command[Literal[...]]
      告诉 LangGraph 可能的目标节点（图渲染/校验用）。

运行：在项目根目录执行  cmd /c "run.cmd M3 exp8_simple_command.py"
"""
import sys
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command


class State(TypedDict, total=False):
    score: int | None          # 成绩；None 表示数据缺失
    attempts: int              # 已补查次数
    max_attempts: int          # 最多允许补查几次
    recover: bool              # 仅用于模拟：补查能否拿到数据（True=拿到 88 分，False=仍缺失）
    note: str                  # 最近一次路由说明（覆盖更新）
    result: str                # 最终判定或说明


def check(state: State) -> Command[Literal["judge", "retry", "explain"]]:
    """核心节点：返回 Command，一次完成“改 State + 指定下一个节点”。"""
    score = state.get("score")
    attempts = state.get("attempts", 0)
    max_attempts = state.get("max_attempts", 2)

    # 分支 1：数据有效 → 顺手更新 note，再 goto judge
    if isinstance(score, int) and 0 <= score <= 100:
        note = f"数据齐全：score={score} → judge"
        return Command(update={"note": note}, goto="judge")

    # 分支 2：数据缺失但还有预算 → 同一个 Command 里把 attempts+1，并 goto retry
    if attempts < max_attempts:
        note = f"数据缺失（attempts={attempts}）→ retry（第 {attempts + 1} 次补查）"
        return Command(
            update={"attempts": attempts + 1, "note": note},
            goto="retry",
        )

    # 分支 3：补查次数用完 → 更新说明并 goto explain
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


# 拼图：只有 START→check、retry→check 回边，以及三个终端节点 → END；
# check 的三条去向完全由 Command.goto 决定，不需要写条件边。
builder = StateGraph(State)
for name, fn in (("check", check), ("retry", retry), ("judge", judge), ("explain", explain)):
    builder.add_node(name, fn)
builder.add_edge(START, "check")
builder.add_edge("retry", "check")      # 普通回边：补查完回到 check 再判断
builder.add_edge("judge", END)
builder.add_edge("explain", END)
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
