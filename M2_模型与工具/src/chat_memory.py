"""额外需求：带上下文记忆的持续对话 chat（相对简单的实现）。

原理（一句话）：
    把每一次对话产生的完整消息历史保存在进程内存 self.messages 里；
    下一轮把「旧历史 + 新用户消息」一起交给同一个手写天气 Agent，模型就能引用上文
    （比如第一轮查了上海，第二轮只问“那空气质量呢？”，它知道仍是在问上海）。

特点与边界：
    - 使用真实云端 LLM（qwen4-max）+ 真实和风天气工具；
    - 记忆只存在当前进程内存中：退出程序即清空；输入 /clear 也可手动清空；
    - 没有做摘要/裁剪，长对话会累积全部历史（费 token）；跨进程持久化是后面 M4 checkpointer 的内容。

交互运行：在项目根目录执行  cmd /c "run.cmd M2 chat_memory.py"
自动演示：  cmd /c "run.cmd M2 chat_memory.py --demo"   （两轮：先问上海天气，再问“那空气质量呢？”）
交互命令：  /history 查看记忆条数 ｜ /clear 清空记忆 ｜ /exit 退出
"""
import argparse
import sys

from langchain.messages import HumanMessage

from prompts import CHAT_SYSTEM_PROMPT
from weather_agent_graph import build_weather_agent


class MemoryChat:
    """极简多轮对话 Agent：显式维护消息历史。"""

    def __init__(self, agent=None):
        # 不传 agent 时使用手写天气 Agent（带工具防御与轮数上限）+ 多轮记忆提示词
        self.agent = agent if agent is not None else build_weather_agent(system_prompt=CHAT_SYSTEM_PROMPT)
        self.messages: list = []      # 上下文记忆：完整消息序列（Human / AI / Tool）

    def ask(self, user_text: str) -> str:
        """发送一轮用户消息，返回助手最终回答；内部自动把新历史保存下来。"""
        user_text = user_text.strip()
        if not user_text:
            raise ValueError("用户消息不能为空")
        # 关键：把历史消息 + 本轮新消息一起送进图
        incoming = [*self.messages, HumanMessage(content=user_text)]
        result = self.agent.invoke({"messages": incoming})
        # 图返回的 messages 已包含：旧历史 + 新 Human + 本轮所有 AI/Tool 消息
        self.messages = list(result["messages"])
        return str(self.messages[-1].content)

    def clear(self) -> None:
        """清空上下文记忆，下一轮从全新对话开始。"""
        self.messages.clear()


def _print_history_summary(chat: MemoryChat) -> None:
    calls = []
    for message in chat.messages:
        for call in getattr(message, "tool_calls", None) or []:
            calls.append((call["name"], call["args"]))
    counts = {}
    for message in chat.messages:
        counts[type(message).__name__] = counts.get(type(message).__name__, 0) + 1
    print(f"记忆中共 {len(chat.messages)} 条消息: {counts}")
    print(f"本对话触发过的工具调用: {calls}")


def run_demo() -> int:
    """自动跑两轮，验证第二轮在省略城市名时仍记得第一轮的上海。"""
    chat = MemoryChat()
    turns = ["请查一下上海现在的天气。", "那空气质量怎么样？"]
    print("== 自动演示：带上下文记忆的持续对话 ==")
    for index, text in enumerate(turns, start=1):
        print(f"\n----- 第 {index} 轮 -----")
        print("用户:", text)
        reply = chat.ask(text)
        print("助手:", reply)
        print(f"（本轮结束后记忆中有 {len(chat.messages)} 条消息）")
    print("\n== 会话结束后检查记忆 ==")
    _print_history_summary(chat)
    return 0


def interactive() -> int:
    """命令行交互模式：持续输入提问，直到 /exit 或 EOF。"""
    chat = MemoryChat()
    print("== 天气助手（带上下文记忆）已启动 ==")
    print("直接用中文提问；命令：/history 查看记忆 ｜ /clear 清空记忆 ｜ /exit 退出")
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
        if text == "/clear":
            chat.clear()
            print("（上下文记忆已清空）")
            continue
        if text == "/history":
            _print_history_summary(chat)
            continue
        try:
            print("助手:", chat.ask(text))
        except Exception as exc:  # 单轮失败不退出，保留之前成功的记忆，方便重试
            print(f"[本轮出错] {type(exc).__name__}: {exc}")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="带上下文记忆的天气对话 Agent")
    parser.add_argument("--demo", action="store_true", help="非交互自动演示两轮对话")
    args = parser.parse_args()
    return run_demo() if args.demo else interactive()


if __name__ == "__main__":
    raise SystemExit(main())
