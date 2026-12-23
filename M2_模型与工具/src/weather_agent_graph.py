"""M2 手写 Graph API 天气 Agent：真实云端 LLM（qwen4-max）+ 真实和风天气工具。

在 Quickstart 计算器 Agent 的基础上做了三处生产化加固：
  1. 工具换成真实和风天气查询（weather_tools.py），系统提示词换成天气助手规则；
  2. tool_node 防御：未知工具、参数校验失败、工具执行异常都转成错误 ToolMessage，不让图崩溃；
  3. 显式最大模型调用轮数 max_llm_calls：超限走 limit_notice 给出可解释结束，不无限循环。

图依然是手写的：
    START → llm_call ──有 tool_calls 且未超限──→ tool_node ──→ llm_call
              │
              ├──没有 tool_calls──→ END（模型给出最终回答）
              └──有 tool_calls 但已达 max_llm_calls──→ limit_notice → END

运行（真实调用一次模型 + 工具）：
    cmd /c "run.cmd M2 weather_agent_graph.py"
"""
import json
import operator
import sys
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

from langchain.chat_models import init_chat_model
from langchain.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph

# 把根目录加入 import 路径，才能 import common/ 公共模块；工具模块同目录
PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from common.labconfig import load_config  # noqa: E402
from prompts import WEATHER_SYSTEM_PROMPT  # noqa: E402
from weather_tools import WEATHER_TOOLS  # noqa: E402

DEFAULT_MAX_LLM_CALLS = 6


class AgentState(TypedDict, total=False):
    """图共享状态：messages 追加，llm_calls 计数，max_llm_calls 是业务预算。"""

    messages: Annotated[list[AnyMessage], operator.add]
    llm_calls: int
    max_llm_calls: int


def build_chat_model():
    """按根目录 config.toml 创建云端 OpenAI 兼容模型（qwen4-max）。"""
    cfg = load_config()
    return init_chat_model(
        cfg.llm.model,
        model_provider="openai",
        base_url=cfg.llm.base_url,
        api_key=cfg.llm.api_key,
        timeout=cfg.llm.timeout,
        temperature=0,
    )


def _error_json(message: str, **extra: Any) -> str:
    return json.dumps({"ok": False, "error": message, **extra}, ensure_ascii=False)


def build_weather_agent(model: Any = None, tools: list | None = None,
                        max_llm_calls: int = DEFAULT_MAX_LLM_CALLS,
                        system_prompt: str = WEATHER_SYSTEM_PROMPT):
    """构建并编译手写天气 Agent。

    model/tools 可注入：默认用真实 qwen4-max 与真实天气工具；
    离线测试可注入 FakeModel 与本地假工具，不需要网络。
    """
    model = model if model is not None else build_chat_model()
    tools = list(tools) if tools is not None else list(WEATHER_TOOLS)
    tools_by_name = {t.name: t for t in tools}
    model_with_tools = model.bind_tools(tools)   # 给模型看的工具清单（只提议，不执行）

    def llm_call(state: AgentState) -> dict[str, Any]:
        """模型节点：问一次模型；返回一条 AIMessage（可能带 tool_calls）并给 llm_calls+1。"""
        calls = state.get("llm_calls", 0) + 1
        prompt_messages = [SystemMessage(content=system_prompt), *state["messages"]]
        response = model_with_tools.invoke(prompt_messages)
        return {
            "messages": [response],
            "llm_calls": calls,
            "max_llm_calls": state.get("max_llm_calls", max_llm_calls),
        }

    def tool_node(state: AgentState) -> dict[str, Any]:
        """工具节点：真正执行模型提议的每个 tool_call；任何可预期错误都变成错误消息回灌。"""
        last_message = state["messages"][-1]
        tool_messages: list[ToolMessage] = []

        for call in getattr(last_message, "tool_calls", None) or []:
            name = call.get("name", "")
            args = call.get("args") or {}
            call_id = call.get("id", "")
            tool = tools_by_name.get(name)

            # 防御 1：模型编造了不存在的工具名 → 返回错误 ToolMessage，不 KeyError
            if tool is None:
                tool_messages.append(ToolMessage(
                    content=_error_json(f"未知工具：{name}", allowed_tools=sorted(tools_by_name)),
                    tool_call_id=call_id, name=name or "unknown_tool", status="error",
                ))
                continue

            try:
                # 防御 2：按工具参数的 Pydantic schema 校验模型填的参数（缺参/类型错等在这里拦截）
                schema = getattr(tool, "args_schema", None)
                if schema is not None and hasattr(schema, "model_validate"):
                    schema.model_validate(args)

                # 真正执行工具（Host 执行，不是模型执行）；返回统一转成字符串
                observation = tool.invoke(args)
                content = observation if isinstance(observation, str) else json.dumps(observation, ensure_ascii=False, default=str)
                tool_messages.append(ToolMessage(content=content, tool_call_id=call_id, name=name))
            except Exception as exc:  # noqa: BLE001 —— 工具节点不能因为单个调用失败而崩掉整张图
                kind = "参数校验失败" if type(exc).__name__ == "ValidationError" else "工具执行失败"
                tool_messages.append(ToolMessage(
                    content=_error_json(f"{kind}：{exc}"),
                    tool_call_id=call_id, name=name, status="error",
                ))

        return {"messages": tool_messages}

    def should_continue(state: AgentState) -> Literal["tool_node", "limit_notice", END]:
        """路由：无 tool_calls → 结束；有且预算用完 → 超限提示；否则去执行工具。"""
        last_message = state["messages"][-1]
        if not getattr(last_message, "tool_calls", None):
            return END
        if state.get("llm_calls", 0) >= state.get("max_llm_calls", max_llm_calls):
            return "limit_notice"
        return "tool_node"

    def limit_notice(state: AgentState) -> dict[str, Any]:
        """达到模型调用预算后的可解释收尾：追加一条说明，不再调用模型或工具。"""
        limit = state.get("max_llm_calls", max_llm_calls)
        notice = AIMessage(content=(
            f"已达到最大模型调用轮数 max_llm_calls={limit}，已停止继续调用工具。"
            "请把问题拆小一些或补充明确信息后重试。"
        ))
        return {"messages": [notice]}

    builder = StateGraph(AgentState)
    builder.add_node("llm_call", llm_call)
    builder.add_node("tool_node", tool_node)
    builder.add_node("limit_notice", limit_notice)
    builder.add_edge(START, "llm_call")
    builder.add_conditional_edges("llm_call", should_continue, ["tool_node", "limit_notice", END])
    builder.add_edge("tool_node", "llm_call")
    builder.add_edge("limit_notice", END)
    return builder.compile()


def final_answer(result: dict[str, Any]) -> str:
    """取最终回答文本（最后一条消息的 content）。"""
    return str(result["messages"][-1].content)


def _demo() -> int:
    """真实调用演示：同一轮里查询上海实况 + 空气质量，让模型给出建议。"""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    model = build_chat_model()
    print("模型配置（已脱敏）:\n" + load_config().llm.describe())
    agent = build_weather_agent(model=model)
    question = "请查询上海现在的天气和空气质量，然后判断现在适不适合户外跑步，并给出简短建议。"
    print("\n用户:", question)
    result = agent.invoke({"messages": [HumanMessage(content=question)]})

    print("\n== 消息轨迹 ==")
    for index, message in enumerate(result["messages"]):
        kind = type(message).__name__
        if getattr(message, "tool_calls", None):
            calls = [{"name": c["name"], "args": c["args"], "id": c["id"]} for c in message.tool_calls]
            print(f"[{index}] {kind} 提议调用: {json.dumps(calls, ensure_ascii=False)}")
        elif kind == "ToolMessage":
            text = str(message.content).replace("\n", " ")
            print(f"[{index}] {kind} tool_call_id={message.tool_call_id} status={message.status} 内容: {text[:500]}")
        else:
            print(f"[{index}] {kind}: {str(message.content)[:800]}")

    print("\nllm_calls =", result.get("llm_calls"))
    print("最终回答:", final_answer(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(_demo())
