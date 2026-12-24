"""M4 真实接入版本 1：真实云端 LLM + Checkpointer 的多轮会话（不接入任何工具）。

核心学什么：
  - 图只有一个 chat 节点：System + 当前 messages → 真实云端 qwen4-max → AIMessage；
  - compile(checkpointer=SqliteSaver) 后，每轮只传新的 HumanMessage；
  - 框架按 thread_id 自动保存/恢复历史 messages，模型因此能在第 2 轮回答第 1 轮告诉它的信息。

运行：
  自动两轮演示（会重置 output/real_basic_chat.sqlite 后运行真实模型）：
      cmd /c "run.cmd M4 real_basic_chat.py --demo"
  交互式持续对话（SQLite 持久化，重启进程同 thread 仍能继续）：
      cmd /c "run.cmd M4 real_basic_chat.py"
      cmd /c "run.cmd M4 real_basic_chat.py --thread other-user"    # 另一个 thread 互不串
"""
import argparse
import sys
from pathlib import Path
from typing import Annotated, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from llm_common import build_chat_model, trace_message

CHAPTER_DIR = Path(__file__).resolve().parents[1]
OUT_DIR = CHAPTER_DIR / "output"
DB_PATH = OUT_DIR / "real_basic_chat.sqlite"

BASIC_SYSTEM_PROMPT = """你是一个简洁、友好的中文聊天助手。
请利用对话历史理解上下文和指代（例如用户之前告诉你的名字、喜好、城市等），用中文简洁回答。"""


class BasicState(TypedDict, total=False):
    messages: Annotated[list, add_messages]     # 唯一状态：完整消息历史


def build_basic_graph(model, checkpointer=None):
    """单节点聊天图：chat 节点只调真实模型，不接工具。"""
    def chat(state: BasicState) -> dict:
        response = model.invoke([SystemMessage(content=BASIC_SYSTEM_PROMPT), *state["messages"]])
        return {"messages": [response]}

    builder = StateGraph(BasicState)
    builder.add_node("chat", chat)
    builder.add_edge(START, "chat")
    builder.add_edge("chat", END)
    return builder.compile(checkpointer=checkpointer)


def reset_db() -> None:
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(DB_PATH) + suffix)
        if p.exists():
            p.unlink()


def run_demo() -> int:
    """自动两轮：第 1 轮告知信息，第 2 轮检查模型是否通过 checkpointer 记得。"""
    reset_db()
    print(f"SQLite: M4_持久化/output/{DB_PATH.name}（演示前已重置）")
    with SqliteSaver.from_conn_string(str(DB_PATH)) as saver:
        graph = build_basic_graph(build_chat_model(), checkpointer=saver)
        cfg = {"configurable": {"thread_id": "basic-demo"}}

        q1 = "请记住：我叫小明，我最喜欢的颜色是蓝色。请只回复：好的，我记住了。"
        r1 = graph.invoke({"messages": [HumanMessage(content=q1)]}, cfg)
        print("\n[第 1 轮] 用户:", q1)
        print("  messages:", len(r1["messages"]), "条")
        for m in r1["messages"]:
            print("   ", trace_message(m))

        q2 = "我叫什么名字？我最喜欢什么颜色？请用一句简短的中文回答。"
        r2 = graph.invoke({"messages": [HumanMessage(content=q2)]}, cfg)
        print("\n[第 2 轮] 用户:", q2, "（只传了新 HumanMessage）")
        print("  messages:", len(r2["messages"]), "条")
        for m in r2["messages"]:
            print("   ", trace_message(m))

        snap = graph.get_state(cfg)
        print("\nget_state(basic-demo): messages =", len(snap.values.get("messages", [])),
              "| next =", snap.next, "| step =", snap.metadata.get("step"))

    answer = str(r2["messages"][-1].content)
    ok = len(r2["messages"]) == 4 and "小明" in answer and "蓝" in answer
    print("\n检查：真实模型借助 checkpointer 记得第 1 轮的姓名与颜色 =", "✅" if ok else "❌")
    print("最终回答:", answer)
    return 0 if ok else 1


def interactive(thread_id: str) -> int:
    print("== 真实 LLM 基础会话（SQLite checkpointer）==")
    print("数据库: M4_持久化/output/" + DB_PATH.name, "| thread_id:", thread_id)
    print("命令：/history 查看记忆 ｜ /exit 退出（重启后同 thread 仍可继续对话）")
    with SqliteSaver.from_conn_string(str(DB_PATH)) as saver:
        graph = build_basic_graph(build_chat_model(), checkpointer=saver)
        cfg = {"configurable": {"thread_id": thread_id}}
        while True:
            try:
                text = input("\n你> ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\n再见。")
                return 0
            if not text:
                continue
            if text.lower() in ("/exit", "/quit", "exit", "quit", "退出"):
                print("再见。")
                return 0
            if text == "/history":
                snap = graph.get_state(cfg)
                print("当前记忆消息数:", len(snap.values.get("messages", [])))
                for m in snap.values.get("messages", []):
                    print("   ", trace_message(m))
                continue
            try:
                result = graph.invoke({"messages": [HumanMessage(content=text)]}, cfg)
                print("助手>", result["messages"][-1].content)
            except Exception as exc:  # 单轮失败不退出程序
                print(f"[本轮出错] {type(exc).__name__}: {exc}")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="M4 真实 LLM 基础多轮会话（无工具）")
    parser.add_argument("--demo", action="store_true", help="重置演示 DB 并自动运行两轮")
    parser.add_argument("--thread", default="basic-user", help="交互模式的 thread_id")
    args = parser.parse_args()
    return run_demo() if args.demo else interactive(args.thread)


if __name__ == "__main__":
    raise SystemExit(main())
