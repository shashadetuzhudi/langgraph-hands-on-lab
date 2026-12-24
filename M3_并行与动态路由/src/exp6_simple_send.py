"""M3 极简 Send 示例：传入三个人的（名字, 年龄），每个年龄 +1。

架构（和正式实验 weather_fanout 是同一套，只是业务缩到最小）：
    输入 people 列表
      → START 条件边 fan_out：为每个人返回一个 Send("grow_one", 该人)   【fan-out 动态分发】
      → grow_one 并行跑 3 个实例：各自的 payload 只有自己，年龄 +1，返回自己的一条结果
      → results 用 operator.add 追加汇总
      → finish 等 3 个 worker 全部完成后只运行一次                       【fan-in 汇总】
      → END

运行：在项目根目录执行  cmd /c "run.cmd M3 exp6_simple_send.py"
观察：先用 graph.stream(..., stream_mode="updates") 逐个打印每个 worker / finish 的部分更新，
      再用 graph.invoke(...) 拿最终 State（本示例是纯函数，跑两遍无副作用、结果相同）。
"""
import operator
import sys
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send


class Person(TypedDict):
    """单个 worker 的输入：一个人。"""
    name: str
    age: int


class State(TypedDict):
    """父图共享状态：输入 people；并行结果 results 用 reducer 追加汇总。"""
    people: list[Person]
    results: Annotated[list[Person], operator.add]


def fan_out(state: State) -> list[Send]:
    """条件边函数（不是节点）：给每个人发一个独立任务，payload 就是这个人的 dict。"""
    return [Send("grow_one", person) for person in state["people"]]


def grow_one(person: Person) -> dict:
    """worker：只拿到自己那一个人；返回要追加到父图 results 的部分更新。"""
    new_person = {"name": person["name"], "age": person["age"] + 1}
    return {"results": [new_person]}          # 用列表包一条，交给 operator.add 追加


def finish(state: State) -> dict:
    """fan-in：所有 worker 完成后只运行一次；此时 state['results'] 已合并好。"""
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
        {"name": "小红", "age": 20},
        {"name": "小刚", "age": 22},
    ]}
    print("输入:", initial["people"])

    # ① stream：每完成一个节点/一个并行 worker 实例，就产出一个 {节点名: 部分更新}
    print("\n== stream_mode='updates'：逐个看每个 worker 返回了什么 ==")
    for step, chunk in enumerate(graph.stream(initial, stream_mode="updates"), start=1):
        for node_name, partial_update in chunk.items():
            shown = partial_update if partial_update is not None else "（无新字段：finish 只作汇合收尾）"
            print(f"  [{step}] {node_name} -> {shown}")

    # ② invoke：只看最终 State（results 已被 operator.add 合并成 3 条）
    print("\n== invoke：最终 State ==")
    result = graph.invoke(initial)
    print(result)
    print("最终 results:", result["results"])
