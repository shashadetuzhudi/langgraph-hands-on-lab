"""M0 冒烟实验 1：用所装版本发一次真实模型请求，并读回 usage。

对应路线图 M0「动手」第 3 条 + 过关标准「能在一个新进程里成功发一次模型请求并读到回复」。

运行（在项目根目录）：
    .\run.ps1 M0 smoke_chat.py

要点：
  - 模型地址 / key / 模型名只从根目录 config.toml 读，代码里没有任何凭据。
  - 打印配置时用 describe()，key 已脱敏。
  - 同一个脚本里演示两条入口：ChatOpenAI 直接构造 与 init_chat_model 统一入口。
"""
from __future__ import annotations

import sys
import time
import traceback
from pathlib import Path

# 让脚本无论从哪个目录启动都能 import 到根目录的 common/
PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from common.labconfig import ensure_utf8_console, load_config  # noqa: E402


def main() -> int:
    ensure_utf8_console()
    cfg = load_config()
    print("== 配置（key 已脱敏） ==")
    print(cfg.llm.describe())

    from langchain_core.messages import HumanMessage
    from langchain_openai import ChatOpenAI

    # ---------- 入口 1：直接构造 ChatOpenAI ----------
    llm = ChatOpenAI(
        model=cfg.llm.model,
        base_url=cfg.llm.base_url,
        api_key=cfg.llm.api_key,
        timeout=cfg.llm.timeout,
        temperature=0,
    )
    print("\n== 请求 1：ChatOpenAI.invoke ==")
    t0 = time.perf_counter()
    msg = llm.invoke([HumanMessage(content="请用一句话（不超过 40 字）说明 LangGraph 是什么，用中文。")])
    dt = time.perf_counter() - t0
    print(f"回复类型: {type(msg).__name__}   耗时: {dt:.2f}s")
    print("回复内容:")
    print("  " + str(msg.content).replace("\n", "\n  "))

    um = getattr(msg, "usage_metadata", None)
    rm = getattr(msg, "response_metadata", {}) or {}
    print("\n== 用量与元数据 ==")
    print("usage_metadata:", um)
    print("response_metadata 键:", sorted(rm.keys()))
    print("model_name:", rm.get("model_name"), "| finish_reason:", rm.get("finish_reason"))
    print("token_usage(原始):", rm.get("token_usage"))

    # ---------- 入口 2：init_chat_model 统一入口 ----------
    from langchain.chat_models import init_chat_model

    print("\n== 请求 2：init_chat_model(\"openai:...\") ==")
    llm2 = init_chat_model(
        cfg.llm.model,
        model_provider="openai",
        base_url=cfg.llm.base_url,
        api_key=cfg.llm.api_key,
        timeout=cfg.llm.timeout,
        temperature=0,
    )
    t0 = time.perf_counter()
    msg2 = llm2.invoke("只回复两个字：收到")
    dt2 = time.perf_counter() - t0
    print(f"回复: {msg2.content!r}   耗时: {dt2:.2f}s")
    print("构造出的类型:", type(llm2).__name__)

    # ---------- 给后面章节留个结论 ----------
    ok_content = bool(str(msg.content).strip()) and bool(str(msg2.content).strip())
    print("\n== 结论 ==")
    print("模型可调通:", "是" if ok_content else "否")
    print("usage_metadata 有值:", "是" if um else "否")
    return 0 if ok_content else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
