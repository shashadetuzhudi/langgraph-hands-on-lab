"""M8 真实 token 流：真实 qwen4-max 通过 create_agent.stream(stream_mode="messages") 输出模型 token chunk。

运行：cmd /c "run.cmd M8 exp2_messages_stream_real.py"
需要本地 config.toml [llm]；不接工具/邮件，不打印凭据。
"""
import sys
from pathlib import Path

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain_core.messages import HumanMessage

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from common.labconfig import load_config  # noqa: E402


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    cfg = load_config()
    model = init_chat_model(
        cfg.llm.model, model_provider="openai", base_url=cfg.llm.base_url,
        api_key=cfg.llm.api_key, timeout=cfg.llm.timeout, temperature=0,
    )
    agent = create_agent(model=model, tools=[], system_prompt="你是简洁的中文助手，回答不超过三句话。")
    q = "用三句话介绍上海天气的主要特点。"
    print("用户>", q)
    print("助手(token 流)> ", end="", flush=True)
    chunks = 0
    meta_sample = None
    for chunk, meta in agent.stream({"messages": [HumanMessage(content=q)]}, stream_mode="messages"):
        if meta_sample is None:
            meta_sample = meta
        text = getattr(chunk, "content", "")
        if text:
            print(text, end="", flush=True)
            chunks += 1
    print(f"\n\n收到 token chunks: {chunks} | metadata keys: {sorted(meta_sample.keys()) if meta_sample else None}")
    return 0 if chunks > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
