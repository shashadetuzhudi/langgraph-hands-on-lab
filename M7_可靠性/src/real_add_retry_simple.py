"""M7 极简第二版：真实 LLM chat + 唯一工具 add + 前两次模拟超时重试（无数据库/无缓存/无幂等）。

控制模拟故障的只有一个数字：FAIL_LEFT（初始 2）。
- ToolRetryMiddleware(max_retries=2, tools=["add"], retry_on=(TransientTimeout,)) 负责捕获异常并自动重试（总尝试最多3次）。
- 每次 add 被调用：若 FAIL_LEFT > 0 → 减 1 并 raise TransientTimeout（未计算）；
  两次后 FAIL_LEFT=0 → 第三次真正 result=a+b 返回 JSON；之后新的 add 调用直接计算成功。
- 没有 SQLite、没有缓存、没有幂等账本、没有 checkpointer；重启脚本 FAIL_LEFT 又回到 2。
- 真实模型：根目录 config.toml [llm]；不调用天气/邮件/网络工具。

运行：
  cmd /c "run.cmd M7 real_add_retry_simple.py --demo"   # 自动一次真实请求
  cmd /c "run.cmd M7 real_add_retry_simple.py"          # 交互聊天，/exit 退出
"""
import json
import sys
from pathlib import Path

from langchain.agents import create_agent
from langchain.agents.middleware import ToolRetryMiddleware
from langchain.chat_models import init_chat_model
from langchain.tools import tool
from langchain_core.messages import HumanMessage

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from common.labconfig import load_config  # noqa: E402

SYSTEM_PROMPT = """你是一个简洁的中文加法助手，只有一个工具 add(a,b)。
用户要求计算整数加法时，必须调用 add(a,b)，不要自己心算；以工具返回的 result 为准，失败时如实说明。"""

FAIL_LEFT = 2          # ← 唯一的故障控制数字：前两次 add 调用模拟暂时超时，之后成功


class TransientTimeout(TimeoutError):
    """模拟可重试的暂时超时。"""


@tool
def add(a: int, b: int) -> str:
    """计算整数 a + b。前两次调用会模拟暂时超时（由外层自动重试）；返回 JSON：ok/a/b/result。"""
    global FAIL_LEFT
    if FAIL_LEFT > 0:
        FAIL_LEFT -= 1
        print(f"[add] 模拟暂时超时（FAIL_LEFT 剩余: {FAIL_LEFT}）")
        raise TransientTimeout("模拟 add 服务暂时超时")
    result = a + b
    print(f"[add] 成功: {a} + {b} = {result}")
    return json.dumps({"ok": True, "a": a, "b": b, "result": result}, ensure_ascii=False)


def build_agent():
    cfg = load_config()
    model = init_chat_model(
        cfg.llm.model, model_provider="openai", base_url=cfg.llm.base_url,
        api_key=cfg.llm.api_key, timeout=cfg.llm.timeout, temperature=0,
    )
    retry = ToolRetryMiddleware(
        max_retries=2,                 # 初次之外最多再重试 2 次 = 总尝试最多 3 次
        tools=["add"],                 # 只包 add
        retry_on=(TransientTimeout,),  # 只重试暂时超时
        on_failure="error",
        initial_delay=0.01, backoff_factor=1.0, max_delay=0.02, jitter=False,
    )
    return create_agent(model=model, tools=[add], system_prompt=SYSTEM_PROMPT, middleware=[retry])


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    agent = build_agent()
    question = "请用 add 工具计算 123 + 456。"

    if "--demo" in sys.argv:
        print("用户>", question)
        result = agent.invoke({"messages": [HumanMessage(content=question)]})
        print("助手>", result["messages"][-1].content)
        return 0

    print("== M7 极简真实 add retry chat == 输入 /exit 退出")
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
            result = agent.invoke({"messages": [HumanMessage(content=text)]})
            print("助手>", result["messages"][-1].content)
        except Exception as exc:
            print(f"[本轮出错] {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
