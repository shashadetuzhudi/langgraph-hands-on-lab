"""M4 真实 LLM 演示用的小工具：构造云端模型 + 打印消息轨迹（不含任何凭据）。"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from langchain.chat_models import init_chat_model  # noqa: E402

from common.labconfig import load_config  # noqa: E402


def build_chat_model():
    """按根目录 config.toml 的 [llm] 构造真实云端模型（OpenAI 兼容端点）。"""
    cfg = load_config()
    return init_chat_model(
        cfg.llm.model,
        model_provider="openai",
        base_url=cfg.llm.base_url,
        api_key=cfg.llm.api_key,
        timeout=cfg.llm.timeout,
        temperature=0,
    )


def trace_message(message) -> str:
    """把一条 LangChain 消息压成一行便于观察链路（工具调用/ToolMessage/文本）。"""
    kind = type(message).__name__
    calls = getattr(message, "tool_calls", None) or []
    if calls:
        shown = [{"name": c.get("name"), "args": c.get("args"), "id": c.get("id")} for c in calls]
        return f"{kind} 提议工具调用: {shown}"
    if kind == "ToolMessage":
        text = str(message.content).replace("\n", " ")
        return f"{kind} tool_call_id={message.tool_call_id} status={message.status} 内容: {text[:320]}"
    text = str(getattr(message, "content", "")).replace("\n", " ")
    return f"{kind}: {text[:600]}"
