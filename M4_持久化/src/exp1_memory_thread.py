"""M4 实验 1：InMemorySaver —— 同 thread_id 自动多轮记忆；不同 thread_id 隔离。

之前 M2 的 MemoryChat 需要我们手动维护 self.messages 并把全量历史每轮重新传进去；
现在给图挂上 InMemorySaver 后，每次 invoke 只传「本轮新消息」，框架自动按 thread_id
恢复上次的 State（messages/turns 等），运行完再保存新快照。

运行：在项目根目录执行  cmd /c "run.cmd M4 exp1_memory_thread.py"
"""
import sys

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from memory_graph import build_chat_graph, summarize_messages

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def show_state(graph, cfg: dict, title: str) -> None:
    """打印 get_state(config) 看到的最新快照。"""
    snap = graph.get_state(cfg)
    print(f"\n[{title}] get_state(cfg):")
    print("  turns:", snap.values.get("turns"))
    print("  messages:", summarize_messages(snap.values.get("messages", [])))
    print("  next（下一步待执行节点）:", snap.next)
    print("  metadata(step/source):", snap.metadata.get("step"), snap.metadata.get("source"))
    print("  checkpoint_id:", snap.config.get("configurable", {}).get("checkpoint_id"))


def main() -> int:
    saver = InMemorySaver()
    graph = build_chat_graph(saver)
    cfg_a = {"configurable": {"thread_id": "user-a"}}
    cfg_b = {"configurable": {"thread_id": "user-b"}}

    print("== 同一个 thread_id = user-a，连续两轮，每轮只传新 HumanMessage ==")
    r1 = graph.invoke({"messages": [HumanMessage(content="你好，我叫小明")]}, cfg_a)
    print("\n第 1 轮返回: turns =", r1["turns"])
    print("  messages:", summarize_messages(r1["messages"]))

    r2 = graph.invoke({"messages": [HumanMessage(content="我叫什么？")]}, cfg_a)
    print("\n第 2 轮返回: turns =", r2["turns"])
    print("  messages:", summarize_messages(r2["messages"]))
    print("  第 2 轮回复是否引用第 1 轮:", "我叫小明" in r2["messages"][-1].content)

    show_state(graph, cfg_a, "user-a 两轮后")

    print("\n== 换一个 thread_id = user-b ==")
    r_b = graph.invoke({"messages": [HumanMessage(content="你好呀")]}, cfg_b)
    print("user-b 第 1 轮 turns =", r_b["turns"])
    print("  messages:", summarize_messages(r_b["messages"]))
    print("  user-b 是否看到 user-a 的历史:", any("小明" in str(m.content) for m in r_b["messages"]))
    show_state(graph, cfg_b, "user-b 一轮后")

    ok_memory = r2["turns"] == 2 and len(r2["messages"]) == 4 and "我叫小明" in r2["messages"][-1].content
    ok_isolated = r_b["turns"] == 1 and len(r_b["messages"]) == 2 and not any("小明" in str(m.content) for m in r_b["messages"])
    print("\n检查：同 thread 自动记得上一轮 =", "✅" if ok_memory else "❌",
          "| 不同 thread 完全隔离 =", "✅" if ok_isolated else "❌")
    print("说明：InMemorySaver 只存在于当前 Python 进程内存里；进程退出/换新 saver 即丢失。")
    return 0 if (ok_memory and ok_isolated) else 1


if __name__ == "__main__":
    raise SystemExit(main())
