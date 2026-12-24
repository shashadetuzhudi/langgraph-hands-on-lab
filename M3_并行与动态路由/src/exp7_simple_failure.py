"""M3 极简失败分支验证（exp2 的简化版）：并行里一个 worker 失败，不会写坏成功数据。

业务：三个人的年龄各 +1；其中「小刚」的年龄是 -1（非法），模拟一个失败分支。
架构与 exp6 相同，只多了一个 errors 通道：

    输入 people
      → START 条件边 fan_out：每人一个 Send("grow_one", person)
      → 3 个 grow_one 并行：
           成功 → {"results": [新年龄]}    只写 results
           失败 → {"errors": ["名字: 原因"]} 只写 errors，绝不写 results
      → results / errors 各自用 operator.add 追加汇总
      → finish 全部完成后只运行一次
      → END

关键：失败分支返回的 dict 里根本没有 "results" 键，所以主数据只留下成功结果；
      失败原因走独立的 errors 通道，不会覆盖或污染成功结果。

运行：在项目根目录执行  cmd /c "run.cmd M3 exp7_simple_failure.py"
"""
import operator
import sys
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send


class Person(TypedDict):
    name: str
    age: int


class State(TypedDict):
    people: list[Person]
    results: Annotated[list[Person], operator.add]   # 主数据：只放成功结果（追加）
    errors: Annotated[list[str], operator.add]       # 错误通道：只放失败原因（追加）


def fan_out(state: State) -> list[Send]:
    """条件边：每人一个并行任务，各自带自己的 payload。"""
    return [Send("grow_one", person) for person in state["people"]]


def grow_one(person: Person) -> dict:
    """worker：年龄合法才返回 results；非法则只返回 errors，不写坏主数据。"""
    name, age = person["name"], person["age"]
    try:
        if age < 0:
            raise ValueError("年龄不能为负数")
    except ValueError as exc:
        return {"errors": [f"{name}: {exc}"]}        # 失败分支：没有 "results" 键
    return {"results": [{"name": name, "age": age + 1}]}   # 成功分支：只有 "results" 键


def finish(state: State) -> dict:
    """fan-in：全部 worker 完成后只运行一次，此时 results/errors 都已合并。"""
    return {}


# 拼图：START --(fan_out 动态 Send)--> grow_one --> finish --> END
builder = StateGraph(State)
builder.add_node("grow_one", grow_one)
builder.add_node("finish", finish)
builder.add_conditional_edges(START, fan_out, ["grow_one"])
builder.add_edge("grow_one", "finish")
builder.add_edge("finish", END)
graph = builder.compile()


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    initial = {"people": [
        {"name": "小明", "age": 18},
        {"name": "小刚", "age": -1},     # 故意设计的失败分支
        {"name": "小红", "age": 20},
    ]}
    print("输入:", initial["people"])

    # ① stream：每个 worker 返回什么、走了哪个通道，一目了然
    print("\n== stream_mode='updates'：每个 worker 的部分更新 ==")
    for step, chunk in enumerate(graph.stream(initial, stream_mode="updates"), start=1):
        for node_name, partial_update in chunk.items():
            shown = partial_update if partial_update is not None else "（无新字段：finish 只作汇合收尾）"
            print(f"  [{step}] {node_name} -> {shown}")

    # ② invoke：最终 State
    result = graph.invoke(initial)
    print("\n== invoke：最终 State ==")
    print("results（主数据，仅成功）:", result["results"])
    print("errors （失败原因）     :", result["errors"])

    # 简单断言：成功数据完整、失败只进 errors、主数据没有失败者
    names = {p["name"] for p in result["results"]}
    ok = (
        result["results"] == [{"name": "小明", "age": 19}, {"name": "小红", "age": 21}]
        and len(result["errors"]) == 1
        and "小刚" in result["errors"][0] and "年龄不能为负数" in result["errors"][0]
        and "小刚" not in names
    )
    print("\n检查：失败只进 errors、主数据仍是完整的两条成功结果 →", "✅" if ok else "❌")
