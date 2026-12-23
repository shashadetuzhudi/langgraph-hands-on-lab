"""M1 实验 3：默认覆盖 vs reducer(operator.add) vs 并行写同一字段的冲突。

三组对照，全部使用同一个字段名 log: list[str]：
  1) 顺序两个节点，无 reducer      → 后写的列表直接覆盖前面的
  2) 顺序两个节点，operator.add    → 追加合并，初始值与两次写入都在
  3) 并行两个节点（同一 super-step）：
       无 reducer   → 两个节点同时写同一个通道，框架无法决定保留谁 → 报错
       operator.add → 两次更新都被 reducer 合并，不冲突（顺序不保证）

运行：在项目根目录执行  cmd /c "run.cmd M1 exp3_reducer_lab.py"
"""
import operator
import sys
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


class OverwriteState(TypedDict):
    """log 没有 reducer：默认用节点返回的新值覆盖旧值。"""
    log: list[str]


class AddState(TypedDict):
    """log 带 operator.add reducer：节点返回的新列表会追加到旧列表后面。"""
    log: Annotated[list[str], operator.add]


def make_logger(label: str):
    """生成一个只写 log 一个字段的节点函数：返回 {"log": [label]}。"""
    def node(state):
        return {"log": [label]}
    return node


def build_sequential(schema):
    builder = StateGraph(schema)
    builder.add_node("first", make_logger("A"))
    builder.add_node("second", make_logger("B"))
    builder.add_edge(START, "first")
    builder.add_edge("first", "second")
    builder.add_edge("second", END)
    return builder.compile()


def build_parallel(schema):
    builder = StateGraph(schema)
    builder.add_node("left", make_logger("left"))
    builder.add_node("right", make_logger("right"))
    # START 同时连两个节点：它们在同一个 super-step 里并行执行
    builder.add_edge(START, "left")
    builder.add_edge(START, "right")
    builder.add_edge("left", END)
    builder.add_edge("right", END)
    return builder.compile()


def main() -> int:
    initial = {"log": ["初始"]}
    all_ok = True

    print("=" * 72)
    print("1) 顺序：first 写 ['A']，second 写 ['B']；无 reducer（默认覆盖）")
    r1 = build_sequential(OverwriteState).invoke({"log": ["初始"]})
    print("   最终 log =", r1["log"])
    ok1 = r1["log"] == ["B"]
    print("   预期 ['B']（初始值和 A 都被覆盖掉了）:", "✅" if ok1 else "❌")
    all_ok &= ok1

    print("=" * 72)
    print("2) 顺序：first 写 ['A']，second 写 ['B']；log 带 operator.add")
    r2 = build_sequential(AddState).invoke({"log": ["初始"]})
    print("   最终 log =", r2["log"])
    ok2 = r2["log"] == ["初始", "A", "B"]
    print("   预期 ['初始', 'A', 'B']（三次都在，按发生顺序追加）:", "✅" if ok2 else "❌")
    all_ok &= ok2

    print("=" * 72)
    print("3a) 并行：left 和 right 同一 super-step 各写 ['left'] / ['right']；无 reducer")
    try:
        r3 = build_parallel(OverwriteState).invoke({"log": ["初始"]})
        print("   意外地没有报错，最终 log =", r3["log"])
        ok3a = False
    except Exception as exc:  # noqa: BLE001 —— 这里故意捕获，打印框架真实的异常类型
        err_type = f"{type(exc).__module__}.{type(exc).__name__}"
        print("   触发异常:", err_type)
        msg = " ".join(str(exc).split())
        print("   异常信息（节选）:", msg[:220] + ("…" if len(msg) > 220 else ""))
        ok3a = "InvalidUpdateError" in type(exc).__name__
        print("   预期：框架拒绝“两个并行节点同时覆盖同一个无 reducer 字段”:", "✅" if ok3a else "❌")
    all_ok &= ok3a

    print("=" * 72)
    print("3b) 并行：同样两个节点，但 log 带 operator.add")
    try:
        r4 = build_parallel(AddState).invoke({"log": ["初始"]})
        print("   最终 log =", r4["log"])
        ok3b = sorted(r4["log"]) == sorted(["初始", "left", "right"]) and len(r4["log"]) == 3
        print("   预期：初始、left、right 三者都在（并行顺序不保证，这里按内容核对）:", "✅" if ok3b else "❌")
    except Exception as exc:  # noqa: BLE001
        print("   意外失败:", type(exc).__name__, str(exc)[:200])
        ok3b = False
    all_ok &= ok3b

    print("=" * 72)
    print("结论：")
    print("  • 无 reducer 的字段：新值覆盖旧值（顺序节点）；并行同时写同一字段 → 冲突报错。")
    print("  • 带 operator.add 的字段：每次写入追加合并；并行写也能合并（但顺序不作保证）。")
    print("  • 想让多个节点共同累积同一字段，就给它配 reducer；想“最后一次说了算”就不配。")
    print("总检查:", "✅ 全部符合预期" if all_ok else "❌ 有不符合预期的项")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
