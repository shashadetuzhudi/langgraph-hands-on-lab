"""M4 实验 2-A（SQLite 写入进程）：写入第一轮后进程退出，状态落盘到 SQLite 文件。

接下来用另一个全新 Python 进程运行 exp2_sqlite_resume.py，证明能恢复本进程写下的 State。

运行：在项目根目录执行  cmd /c "run.cmd M4 exp2_sqlite_write.py"
"""
import os
import sys
from pathlib import Path

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver

from memory_graph import build_chat_graph, summarize_messages

CHAPTER_DIR = Path(__file__).resolve().parents[1]
OUT_DIR = CHAPTER_DIR / "output"
DB_PATH = OUT_DIR / "m4_chat.sqlite"
THREAD_A = {"configurable": {"thread_id": "sqlite-user-a"}}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 每次演示从干净的数据库开始（删掉上次实验生成的 sqlite/wal/shm）
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(DB_PATH) + suffix)
        if p.exists():
            p.unlink()

    print(f"[进程 A pid={os.getpid()}] 写入 SQLite:", "M4_持久化/output/m4_chat.sqlite")
    with SqliteSaver.from_conn_string(str(DB_PATH)) as saver:
        graph = build_chat_graph(saver)
        result = graph.invoke({"messages": [HumanMessage(content="你好，我叫小明。请记住我。")]}, THREAD_A)
        print("第 1 轮 turns:", result["turns"])
        print("messages:", summarize_messages(result["messages"]))
        snap = graph.get_state(THREAD_A)
        print("已保存 checkpoint_id:", snap.config.get("configurable", {}).get("checkpoint_id"))

    print("进程 A 结束；SQLite 文件保存于 M4_持久化/output/m4_chat.sqlite")
    print("下一步：新开一个 Python 进程运行 exp2_sqlite_resume.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
