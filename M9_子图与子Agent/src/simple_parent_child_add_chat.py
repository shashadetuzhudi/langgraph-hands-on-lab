"""M9 极简父子 Agent 手动 chat：真实父 qwen4-max → 委托子 qwen4-max → add(a,b)。

只保留父子调用链，没有重试/审批/数据库/幂等/天气/预算等复杂机制：
  父 Agent（真实 qwen4-max）
    tools: 仅 delegate_add(a,b)
        │  父模型决定调用该工具
        ▼
  delegate_add 工具（闭包持有 child_agent）
        │  child_agent.invoke("请用 add 工具计算 a + b")
        ▼
  子 Agent（真实 qwen4-max）
    tools: 仅 add(a,b)
        │  子模型决定调用 add(a,b)
        ▼
  add(a,b) 真实计算 a+b 并返回 JSON → 子 Agent 得到结果 → 返回父 → 父回答用户

运行：
  cmd /c "run.cmd M9 simple_parent_child_add_chat.py"          # 手动交互，/exit 退出
  cmd /c "run.cmd M9 simple_parent_child_add_chat.py --demo"   # 自动问一次 123+456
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

CHILD_PROMPT = """你是子 Agent，只有一个工具 add(a,b)。
用户要求计算整数加法时，必须调用 add(a,b)，不要自己心算；以工具返回的 result 为准，最后用简洁中文给出结果。"""

PARENT_PROMPT = """你是父 Agent，只有一个工具 delegate_add(a,b)。
用户要求计算整数加法时，必须调用 delegate_add(a,b) 把任务交给子 Agent，不要自己心算。
子 Agent 返回结果后，你只需把结果简洁地告诉用户。"""


def build_model():
    cfg = load_config()
    return init_chat_model(
        cfg.llm.model, model_provider="openai", base_url=cfg.llm.base_url,
        api_key=cfg.llm.api_key, timeout=cfg.llm.timeout, temperature=0,
    )


@tool
def add(a: int, b: int) -> str:
    """子 Agent 的工具：计算两个整数 a + b，返回 JSON：ok/a/b/result。"""
    result = a + b
    print(f"\n    [子 Agent 调工具] add(a={a}, b={b}) -> {result}")
    return json.dumps({"ok": True, "a": a, "b": b, "result": result}, ensure_ascii=False)


def build_parent_agent():
    # ① 子 Agent：真实 qwen4-max，仅 add 工具
    child_agent = create_agent(model=build_model(), tools=[add], system_prompt=CHILD_PROMPT)

    # ② 父 Agent 的唯一工具：闭包持有 child_agent；父模型只能调用它，不能直接调 add
    @tool
    def delegate_add(a: int, b: int) -> str:
        """把加法任务交给子 Agent：子 Agent 会调用 add(a,b) 计算并返回结果。"""
        print(f"\n  [父 Agent 调工具] delegate_add(a={a}, b={b}) -> 委托子 Agent")
        r = child_agent.invoke({"messages": [HumanMessage(content=f"请用 add 工具计算 {a} + {b}，只回答最终结果。")]})
        child_answer = r["messages"][-1].content
        print(f"  [子 Agent 返回给父] {child_answer}")
        return str(child_answer)

    # ③ 父 Agent：真实 qwen4-max，仅 delegate_add 工具
    parent_agent = create_agent(
        model=build_model(), tools=[delegate_add], system_prompt=PARENT_PROMPT, checkpointer=InMemorySaver(),
    )
    return parent_agent, child_agent


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parent, _child = build_parent_agent()   # _child 只是调试句柄；实际由 delegate_add 闭包调用同一对象
    cfg = {"configurable": {"thread_id": "simple-parent-child-add-chat"}}

    if "--demo" in sys.argv:
        q = "请计算 123 + 456。"
        print("你>", q)
        result = parent.invoke({"messages": [HumanMessage(content=q)]}, cfg)
        print("\n助手（父 Agent 最终回答）>", result["messages"][-1].content)
        return 0

    print("== 极简真实父子 Agent chat：父 delegate_add → 子 add ==")
    print("你只和父 Agent 对话；父调用 delegate_add，子 Agent 内部调用 add。输入 /exit 退出。")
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
            result = parent.invoke({"messages": [HumanMessage(content=text)]}, cfg)
            print("助手（父 Agent 最终回答）>", result["messages"][-1].content)
        except Exception as exc:
            print(f"[本轮出错] {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
