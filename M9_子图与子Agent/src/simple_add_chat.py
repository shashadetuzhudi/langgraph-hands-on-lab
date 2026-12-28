"""M9 极简手动 chat：真实 qwen4-max + 唯一工具 add(a,b)。

没有多余东西：没有父子 Agent、没有重试、没有审批、没有数据库/幂等/缓存/天气。
- 真实模型：本地 config.toml [llm]
- 唯一工具：add(a,b) 返回 JSON {"ok":true,"a":a,"b":b,"result":a+b}
- 交互：输入任意问题；模型需要算加法时必须调用 add；/exit 退出
- InMemorySaver 只用于同一对话记住上一轮消息，方便连续手动聊天

运行：
  cmd /c "run.cmd M9 simple_add_chat.py"          # 手动交互
  cmd /c "run.cmd M9 simple_add_chat.py --demo"   # 自动问一次 123+456
"""
import json
import sys
from pathlib import Path

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain.tools import tool
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from common.labconfig import load_config  # noqa: E402

SYSTEM_PROMPT = """你是一个简洁的中文加法助手，只有一个工具 add(a,b)。
用户要求计算整数加法时，必须调用 add(a,b)，不要自己心算；以工具返回的 result 为准，失败时如实说明。"""


@tool
def add(a: int, b: int) -> str:
    """计算两个整数 a + b，返回 JSON：ok/a/b/result。"""
    result = a + b
    print(f"\n  [工具调用] add(a={a}, b={b}) -> {result}")
    return json.dumps({"ok": True, "a": a, "b": b, "result": result}, ensure_ascii=False)


def build_agent():
    cfg = load_config()
    model = init_chat_model(
        cfg.llm.model, model_provider="openai", base_url=cfg.llm.base_url,
        api_key=cfg.llm.api_key, timeout=cfg.llm.timeout, temperature=0,
    )
    return create_agent(
        model=model,
        tools=[add],                    # 唯一工具
        system_prompt=SYSTEM_PROMPT,
        checkpointer=InMemorySaver(),   # 只用于多轮手动聊天记住消息
    )


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    agent = build_agent()
    cfg = {"configurable": {"thread_id": "simple-add-manual-chat"}}

    if "--demo" in sys.argv:
        q = "请用 add 工具计算 123 + 456。"
        print("你>", q)
        result = agent.invoke({"messages": [HumanMessage(content=q)]}, cfg)
        print("助手>", result["messages"][-1].content)
        return 0

    print("== 极简真实 add chat（唯一工具 add，无其他机制）==")
    print("直接输入问题开始聊天；/exit 或 quit 退出。")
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
        try:
            result = agent.invoke({"messages": [HumanMessage(content=text)]}, cfg)
            print("助手>", result["messages"][-1].content)
        except Exception as exc:
            print(f"[本轮出错] {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
