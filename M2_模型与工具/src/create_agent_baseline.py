"""M2 高层基线：用 LangChain 的 create_agent 自动管理「模型 ↔ 工具」循环。

对比手写 weather_agent_graph.py：
  - create_agent 一行就搭好循环图，自动处理 bind_tools、执行工具、回灌 ToolMessage、再问模型；
  - 不需要自己写 State / 节点 / 路由 / 编译；但工具防御、轮数预算、结构化判断等仍需自己设计。
本文件用同样的真实 qwen4-max + 真实和风天气工具跑一次作为对照（无跨调用记忆）。

运行：在项目根目录执行  cmd /c "run.cmd M2 create_agent_baseline.py"
"""
import json
import sys

from langchain.agents import create_agent
from langchain.messages import HumanMessage

from prompts import WEATHER_SYSTEM_PROMPT
from weather_agent_graph import build_chat_model, final_answer
from weather_tools import WEATHER_TOOLS


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    model = build_chat_model()
    agent = create_agent(
        model=model,
        tools=WEATHER_TOOLS,
        system_prompt=WEATHER_SYSTEM_PROMPT,
    )

    question = "请查询上海现在的天气和空气质量，然后判断现在适不适合户外跑步，并给出简短建议。"
    print("用户:", question)
    result = agent.invoke({"messages": [HumanMessage(content=question)]})

    print("\n== create_agent 返回的消息轨迹 ==")
    for index, message in enumerate(result["messages"]):
        kind = type(message).__name__
        if getattr(message, "tool_calls", None):
            calls = [{"name": c["name"], "args": c["args"], "id": c["id"]} for c in message.tool_calls]
            print(f"[{index}] {kind} 提议调用: {json.dumps(calls, ensure_ascii=False)}")
        elif kind == "ToolMessage":
            text = str(message.content).replace("\n", " ")
            print(f"[{index}] {kind} tool_call_id={message.tool_call_id} 内容: {text[:500]}")
        else:
            print(f"[{index}] {kind}: {str(message.content)[:800]}")

    print("\n最终回答:", final_answer(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
