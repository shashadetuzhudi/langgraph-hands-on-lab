"""M4 实验 2-B（SQLite 恢复进程）：全新 Python 进程打开同一数据库，继续同一 thread 的对话。

对照：新进程里新建 InMemorySaver 是空记忆，同样输入无法恢复上一进程的 State。

前置：先运行 exp2_sqlite_write.py 生成 output/m4_chat.sqlite。
运行：在项目根目录执行  cmd /c "run.cmd M4 exp2_sqlite_resume.py"
"""
import os
import sys
from pathlib import Path

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver

from memory_graph import build_chat_graph, summarize_messages

CHAPTER_DIR = Path(__file__).resolve().parents[1]
OUT_DIR = CHAPTER_DIR / "output"
DB_PATH = OUT_DIR / "m4_chat.sqlite"
THREAD_A = {"configurable": {"thread_id": "sqlite-user-a"}}
THREAD_B = {"configurable": {"thread_id": "sqlite-user-b"}}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if not DB_PATH.exists():
        print("找不到数据库文件，请先运行 exp2_sqlite_write.py")
        return 1

    print(f"[进程 B pid={os.getpid()}] 打开已有 SQLite: M4_持久化/output/m4_chat.sqlite")
    with SqliteSaver.from_conn_string(str(DB_PATH)) as saver:
        graph = build_chat_graph(saver)

        # 1) invoke 之前先看恢复出来的 State（进程 A 写下的）
        snap = graph.get_state(THREAD_A)
        print("\n恢复后、未调用时的 get_state(THREAD_A):")
        print("  turns:", snap.values.get("turns"))
        print("  messages:", summarize_messages(snap.values.get("messages", [])))

        # 2) 同 thread 继续第二轮：只传新 HumanMessage，框架自动带上前一轮历史
        r2 = graph.invoke({"messages": [HumanMessage(content="我叫什么？")]}, THREAD_A)
        print("\n新进程里继续 THREAD_A 第 2 轮: turns =", r2["turns"])
        print("  messages:", summarize_messages(r2["messages"]))
        remembered = r2["turns"] == 2 and len(r2["messages"]) == 4 and "我叫小明" in r2["messages"][-1].content

        # 3) 同一个 SQLite 文件里的另一个 thread 互不干扰
        r_b = graph.invoke({"messages": [HumanMessage(content="你好，另一个人")]}, THREAD_B)
        print("\n同一个数据库里换 THREAD_B: turns =", r_b["turns"])
        print("  messages:", summarize_messages(r_b["messages"]))
        isolated = r_b["turns"] == 1 and len(r_b["messages"]) == 2 and not any("小明" in str(m.content) for m in r_b["messages"])

    print("\n== 对照：新进程里新建 InMemorySaver（不是同一个内存对象）==")
    mem_saver = InMemorySaver()
    mem_graph = build_chat_graph(mem_saver)
    mem_snap = mem_graph.get_state(THREAD_A)
    print("fresh InMemorySaver get_state(THREAD_A).values:", mem_snap.values)
    r_mem = mem_graph.invoke({"messages": [HumanMessage(content="我叫什么？")]}, THREAD_A)
    print("fresh InMemorySaver 同 thread 调一次: turns =", r_mem["turns"], "| messages =", summarize_messages(r_mem["messages"]))
    memory_lost = r_mem["turns"] == 1 and len(r_mem["messages"]) == 2 and not any("小明" in str(m.content) for m in r_mem["messages"])

    print("\n检查：SQLite 跨进程记得上一轮 =", "✅" if remembered else "❌",
          "| 同库不同 thread 隔离 =", "✅" if isolated else "❌",
          "| 新进程 InMemorySaver 丢失旧状态 =", "✅" if memory_lost else "❌")
    return 0 if (remembered and isolated and memory_lost) else 1


if __name__ == "__main__":
    raise SystemExit(main())
