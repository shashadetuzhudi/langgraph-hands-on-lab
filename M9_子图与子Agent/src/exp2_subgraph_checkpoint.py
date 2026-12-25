"""M9 实验 2：子图作为节点时的 Checkpointer / namespace 行为实测。

验证（本机 langgraph 1.3.6）：
1) 父图带 InMemorySaver，子图单独编译时也带自己的 InMemorySaver；
   当子图作为父节点在父线程里运行时，父 saver 的线程 storage 中出现父 namespace '' 和子任务 namespace 'analyze_air:<task-uuid>'；
   子图自己的 saver 在这次嵌套运行中没有写入（嵌套运行使用父图的 checkpointer/config 控制）。
2) 单独用子图自己的 saver 调 child.invoke(...) 时，才会写入子图自己的 storage 线程。
3) 不同父 thread 的父/子状态相互隔离。
运行：cmd /c "run.cmd M9 exp2_subgraph_checkpoint.py"
"""
import sys

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from m9_common import build_air_subgraph, lookup_weather
from exp1_subgraph_as_node import ParentState, collect_weather, finalize


def build_parent(child):
    builder = StateGraph(ParentState)
    builder.add_node("collect_weather", collect_weather)
    builder.add_node("analyze_air", child)
    builder.add_node("finalize", finalize)
    builder.add_edge(START, "collect_weather")
    builder.add_edge("collect_weather", "analyze_air")
    builder.add_edge("analyze_air", "finalize")
    builder.add_edge("finalize", END)
    return builder


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    child_saver = InMemorySaver()
    child = build_air_subgraph(checkpointer=child_saver)
    parent_saver = InMemorySaver()
    parent = build_parent(child).compile(checkpointer=parent_saver)

    print("=" * 84)
    print("【1) 父图带 saver、子图也带自己的 saver：父线程 t1 运行上海】")
    cfg1 = {"configurable": {"thread_id": "parent-t1"}}
    r1 = parent.invoke({"city": "上海"}, cfg1)
    print("父最终 State:", r1)
    parent_ns_1 = list(parent_saver.storage["parent-t1"].keys())
    child_keys_before = list(child_saver.storage.keys())
    print("parent_saver storage['parent-t1'] namespaces:", parent_ns_1)
    print("child_saver storage keys (嵌套运行后):", child_keys_before)

    print("\n" + "=" * 84)
    print("【2) 另一个父线程 t2 运行北京：父子状态隔离】")
    cfg2 = {"configurable": {"thread_id": "parent-t2"}}
    r2 = parent.invoke({"city": "北京"}, cfg2)
    print("父最终 State:", r2)
    print("t1 仍为:", parent.get_state(cfg1).values.get("city"), parent.get_state(cfg1).values.get("air_data", {}).get("aqi"))
    print("t2 为:", parent.get_state(cfg2).values.get("city"), parent.get_state(cfg2).values.get("air_data", {}).get("aqi"))
    parent_ns_2 = list(parent_saver.storage["parent-t2"].keys())
    print("parent_saver storage['parent-t2'] namespaces:", parent_ns_2)

    print("\n" + "=" * 84)
    print("【3) 子图独立运行（自己的 saver）】")
    standalone_cfg = {"configurable": {"thread_id": "child-standalone"}}
    r_child = child.invoke({"city": "昆明"}, standalone_cfg)
    print("子图独立结果:", r_child)
    print("child_saver storage keys (独立运行后):", list(child_saver.storage.keys()))
    print("parent_saver storage keys:", list(parent_saver.storage.keys()))
    print("child_saver 的 child-standalone State:", child.get_state(standalone_cfg).values)

    child_ns_1 = [k for k in parent_ns_1 if isinstance(k, str) and k.startswith("analyze_air:")]
    child_ns_2 = [k for k in parent_ns_2 if isinstance(k, str) and k.startswith("analyze_air:")]
    ok = (
        "" in parent_ns_1 and len(child_ns_1) == 1
        and "" in parent_ns_2 and len(child_ns_2) == 1
        and len(child_keys_before) == 0
        and "child-standalone" in child_saver.storage
        and "parent-t1" in parent_saver.storage and "parent-t2" in parent_saver.storage
        and parent.get_state(cfg1).values.get("city") == "上海"
        and parent.get_state(cfg2).values.get("city") == "北京"
        and r1.get("verdict") == "acceptable" and r2.get("verdict") == "acceptable"
    )
    print("\n检查：父 saver 保存子图 namespace、子图自己的 saver 在嵌套时未写、独立运行写自己的 saver、不同父线程隔离 =", "✅" if ok else "❌")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
