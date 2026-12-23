"""M1 实验 1：节点返回的是“部分更新”，不是整个 State 的替代品。

做法：定义一个三字段的小 State，只放一个节点 bump_count。
节点只返回 {"count": ...}，不返回 topic 和 notes，观察最终结果里它们是否还在。

运行：在项目根目录执行  cmd /c "run.cmd M1 exp1_partial_update.py"
"""
import sys
from typing import TypedDict

from langgraph.graph import END, START, StateGraph


class TinyState(TypedDict):
    topic: str
    count: int
    notes: list[str]


def bump_count(state: TinyState) -> dict:
    """节点只关心 count；返回的 dict 里也只出现 count 一个键。"""
    print("  [节点 bump_count 收到完整 state] ", state)
    update = {"count": state["count"] + 1}
    print("  [节点 bump_count 返回部分更新]  ", update)
    return update


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    builder = StateGraph(TinyState)
    builder.add_node("bump_count", bump_count)
    builder.add_edge(START, "bump_count")
    builder.add_edge("bump_count", END)
    graph = builder.compile()

    initial = {"topic": "晨跑", "count": 1, "notes": ["初始记录"]}
    print("初始输入 initial:", initial)
    result = graph.invoke(initial)
    print("最终结果 result :", result)

    checks = {
        "count 被节点改成 2": result["count"] == 2,
        "没写的 topic 原样保留": result["topic"] == "晨跑",
        "没写的 notes 原样保留": result["notes"] == ["初始记录"],
    }
    print("\n检查：")
    for name, ok in checks.items():
        print(f"  {'✅' if ok else '❌'} {name}")

    print("\n结论：节点入参是完整 State，返回值只需写它要改的字段；")
    print("     框架把部分更新合并进旧 State，未提及的字段不会被清空。")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
