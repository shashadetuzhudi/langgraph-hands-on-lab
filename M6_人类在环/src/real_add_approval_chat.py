"""单文件最小示例：真实 LLM chat + 唯一工具 add + 工具内 interrupt 权限审批。

- 工具：本地纯函数 add(a, b)，不联网、不写文件。
- 模型：根目录 config.toml 的真实 qwen4-max（OpenAI 兼容端点）。
- Agent：create_agent(model, tools=[add], system_prompt, checkpointer=InMemorySaver())。
- 审批：模型调用 add 时，工具内部 `raw = interrupt(payload)` 暂停；CLI 显示待审批的 a、b，
        读入 y（允许）或 n（拒绝），再 agent.invoke(Command(resume=...), 同一 cfg)。
        恢复时重新进入 add 函数，interrupt() 返回 resume 字典，继续执行加法或返回 denied。
- 恢复靠本进程 InMemorySaver；进程退出后暂停状态丢失（跨进程持久化见 exp2 的 SqliteSaver）。

运行：在项目根目录执行  cmd /c "run.cmd M6 real_add_approval_chat.py"
"""
import json
import sys
from pathlib import Path

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain.tools import tool
from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command, interrupt

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from common.labconfig import load_config  # noqa: E402

SYSTEM_PROMPT = """你是一个简洁的中文助手，只有一个工具 add(a, b) 用来做整数加法。
- 用户要求做加法/计算两数之和时，必须调用 add(a, b)，不要自己心算。
- add 需要用户授权：工具返回 {"status":"approved","result":...} 才可告诉用户计算结果；
  若返回 {"status":"denied",...}，必须如实说本次调用未获批准、没有计算结果，不能假装算过。
- 用户只是普通聊天/问概念时直接回答，不必调用工具。"""


@tool
def add(a: int, b: int) -> str:
    """计算整数 a + b。调用前会触发用户权限审批；返回 JSON 字符串：approved 含 result，denied 含 reason。"""
    payload = {"type": "add_permission_request", "tool": "add", "a": a, "b": b}
    raw = interrupt(payload)          # 第一次执行：在这里暂停；resume 时本函数从头重跑，这里返回 resume 值

    if not isinstance(raw, dict) or raw.get("choice") not in ("y", "n"):
        return json.dumps({"status": "denied", "reason": "invalid_resume"}, ensure_ascii=False)
    if raw.get("choice") == "y":
        return json.dumps({"status": "approved", "a": a, "b": b, "result": a + b}, ensure_ascii=False)
    return json.dumps({"status": "denied", "reason": "user_denied"}, ensure_ascii=False)


def build_agent():
    cfg = load_config()               # 本地 config.toml；不打印 key
    model = init_chat_model(
        cfg.llm.model,
        model_provider="openai",
        base_url=cfg.llm.base_url,
        api_key=cfg.llm.api_key,
        timeout=cfg.llm.timeout,
        temperature=0,
    )
    return create_agent(
        model=model,
        tools=[add],
        system_prompt=SYSTEM_PROMPT,
        checkpointer=InMemorySaver(),
    )


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    agent = build_agent()
    cfg = {"configurable": {"thread_id": "add-demo"}}
    print("== 单文件真实 LLM + add 工具权限审批 == 输入 /exit 退出")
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
            before = len(agent.get_state(cfg).values.get("messages", []))
            result = agent.invoke({"messages": [HumanMessage(content=text)]}, cfg)

            # 如果模型调用了 add 工具，图会停在工具里的 interrupt(payload)，这里显示待审批内容
            while result.get("__interrupt__"):
                payload = result["__interrupt__"][0].value
                print(f"\n[等待权限审批] 助手想调用工具 add(a={payload.get('a')}, b={payload.get('b')})")
                while True:
                    try:
                        choice = input("是否允许调用 add？[y=允许 / n=拒绝] > ").strip()
                    except (EOFError, KeyboardInterrupt):
                        choice = "n"
                    if choice in ("y", "Y"):
                        choice = "y"
                        break
                    if choice in ("n", "N", ""):
                        choice = "n"
                        break
                    print("请输入 y 或 n。")
                result = agent.invoke(Command(resume={"choice": choice}), cfg)

            # 把本轮新增的 ToolMessage 打出来，直接看到 add 的返回（approved/result 或 denied）
            for m in result.get("messages", [])[before:]:
                if isinstance(m, ToolMessage):
                    print("[add 工具返回]", m.content)
            print("助手>", result["messages"][-1].content)
        except Exception as exc:
            print(f"[本轮出错] {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
