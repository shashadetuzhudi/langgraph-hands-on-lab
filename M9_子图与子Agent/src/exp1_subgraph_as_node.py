"""M9 实验 1：子图作为父图的普通节点（共享 State 字段 + subgraphs=True 观察内部）。

父图：START → collect_weather → analyze_air(子图) → finalize → END
子图：START → fetch_air → judge_air → END
父/子共享 city/air_data/verdict；子图只拿到自己 State schema 声明的字段。
运行：cmd /c "run.cmd M9 exp1_subgraph_as_node.py"
"""
import sys
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from m9_common import build_air_subgraph, lookup_weather


class ParentState(TypedDict, total=False):
    city: str
    weather: str
    air_data: dict
    verdict: str
    final_answer: str


def collect_weather(state: ParentState) -> dict:
    return {"weather": lookup_weather(state.get("city", ""))}


def finalize(state: ParentState) -> dict:
    data = state.get("air_data") or {}
    return {"final_answer": f"{state['city']} 天气={state['weather']}；空气质量 AQI={data.get('aqi')} {data.get('category')}；结论={state.get('verdict')}"}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    child = build_air_subgraph()
    parent_builder = StateGraph(ParentState)
    parent_builder.add_node("collect_weather", collect_weather)
    parent_builder.add_node("analyze_air", child)       # 编译好的子图直接当父节点
    parent_builder.add_node("finalize", finalize)
    parent_builder.add_edge(START, "collect_weather")
    parent_builder.add_edge("collect_weather", "analyze_air")
    parent_builder.add_edge("analyze_air", "finalize")
    parent_builder.add_edge("finalize", END)
    parent = parent_builder.compile(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": "subgraph-node-demo"}}

    print("=" * 78)
    print("【1) invoke：子图作为节点，输出合并回父 State】")
    final = parent.invoke({"city": "上海"}, cfg)
    print("最终 State:", final)

    print("\n" + "=" * 78)
    print("【2) stream(..., stream_mode='updates', subgraphs=True)：看父子命名空间】")
    child_namespaces = []
    for item in parent.stream({"city": "石家庄"}, cfg, stream_mode="updates", subgraphs=True):
        if len(item) == 3:
            namespace, mode, chunk = item
        else:
            namespace, chunk = item
        ns_text = "/".join(namespace) if namespace else "<root>"
        print(f"  namespace={ns_text} chunk={chunk}")
        if namespace:
            child_namespaces.append(namespace)

    ok = (
        final.get("weather") == "阵雨，8℃"
        and final.get("air_data", {}).get("aqi") == 50
        and final.get("verdict") == "acceptable"
        and "AQI=50" in final.get("final_answer", "")
        and any("analyze_air" in ns[0] for ns in child_namespaces)
    )
    print("\n检查：子图字段合并回父图、最终结果正确、subgraphs=True 看到子图 namespace =", "✅" if ok else "❌")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
