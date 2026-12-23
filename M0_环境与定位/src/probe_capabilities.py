"""M0 冒烟实验 2：探测「你的模型端点」到底支持哪些能力。

路线图 M0 要求记录三件事：
  1) 是否支持工具调用（tool calling）
  2) 是否支持流式（streaming）
  3) 是否有独立 usage / token 返回
后面对照实验还会顺手探：结构化输出（with_structured_output），M2 要用。

每个探针独立 try/except，一个失败不影响其余。结果同时打印并写入
M0_环境与定位/output/capabilities.json。

运行：
    .\run.ps1 M0 probe_capabilities.py
    .\run.ps1 M0 probe_capabilities.py --skip stream   # 跳过某个探针（可多次写）
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Literal

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from common.labconfig import ensure_utf8_console, load_config  # noqa: E402

CHAPTER_DIR = Path(__file__).resolve().parents[1]
OUT_DIR = CHAPTER_DIR / "output"


def make_llm(cfg, **extra):
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=cfg.llm.model,
        base_url=cfg.llm.base_url,
        api_key=cfg.llm.api_key,
        timeout=cfg.llm.timeout,
        temperature=0,
        **extra,
    )


# ---------------------------------------------------------------- 探针 1：基础 + usage
def probe_basic(cfg) -> dict:
    llm = make_llm(cfg)
    t0 = time.perf_counter()
    msg = llm.invoke("用一句不超过 20 字的中文回答：1+1 等于几？")
    dt = time.perf_counter() - t0
    um = getattr(msg, "usage_metadata", None)
    rm = getattr(msg, "response_metadata", {}) or {}
    return {
        "ok": True,
        "reply": str(msg.content),
        "elapsed_s": round(dt, 2),
        "usage_metadata": um,
        "raw_token_usage": rm.get("token_usage"),
        "model_name": rm.get("model_name"),
        "model_returned": rm.get("model") or rm.get("model_name"),
        "finish_reason": rm.get("finish_reason"),
    }


# ---------------------------------------------------------------- 探针 2：工具调用
def probe_tools(cfg) -> dict:
    from langchain_core.tools import tool
    from langchain_core.utils.function_calling import convert_to_openai_tool

    @tool
    def get_weather(city: str) -> str:
        """查询某个城市今天的天气（模拟数据）。city 填中文城市名。"""
        table = {"北京": "晴，22℃，微风", "上海": "小雨，19℃，东南风"}
        return table.get(city, "晴，20℃，微风")

    llm = make_llm(cfg)
    bound = llm.bind_tools([get_weather])
    t0 = time.perf_counter()
    msg = bound.invoke("请调用工具查一下北京今天的天气。")
    dt = time.perf_counter() - t0
    tool_calls = getattr(msg, "tool_calls", None) or []
    return {
        "ok": bool(tool_calls),
        "elapsed_s": round(dt, 2),
        "tool_schema_sent": convert_to_openai_tool(get_weather),
        "tool_calls_received": tool_calls,
        "content": str(msg.content),
        "finish_reason": (getattr(msg, "response_metadata", {}) or {}).get("finish_reason"),
        "usage_metadata": getattr(msg, "usage_metadata", None),
    }


# ---------------------------------------------------------------- 探针 3：流式
def probe_stream(cfg) -> dict:
    llm = make_llm(cfg, stream_usage=True)
    t0 = time.perf_counter()
    ttft = None
    chunks = 0
    pieces: list[str] = []
    last_usage = None
    last_chunk_with_usage = False
    for chunk in llm.stream("请从 1 数到 8，数字之间用顿号分隔，只输出数字。"):
        if ttft is None:
            ttft = time.perf_counter() - t0
        chunks += 1
        text = chunk.text if isinstance(getattr(chunk, "text", None), str) else str(chunk.content)
        if text:
            pieces.append(text)
        u = getattr(chunk, "usage_metadata", None)
        if u:
            last_usage = u
            last_chunk_with_usage = True
    dt = time.perf_counter() - t0
    full = "".join(pieces)
    return {
        "ok": chunks > 1 and bool(full.strip()),
        "chunks": chunks,
        "ttft_s": round(ttft, 3) if ttft is not None else None,
        "elapsed_s": round(dt, 2),
        "streamed_text": full,
        "stream_usage_requested": True,
        "usage_in_stream": last_usage,
    }


# ---------------------------------------------------------------- 探针 4：结构化输出
def probe_structured(cfg) -> dict:
    from pydantic import BaseModel, Field

    class RunJudgment(BaseModel):
        """跑步适合度判断。"""

        suitable: Literal["yes", "conditional", "no"] = Field(description="是否适合户外跑步")
        reasons: list[str] = Field(description="简短理由，1-3 条")
        advice: str = Field(description="给用户的一句建议")

    llm = make_llm(cfg)
    structured = llm.with_structured_output(RunJudgment)
    t0 = time.perf_counter()
    result = structured.invoke(
        "事实：北京今天晴，22℃，AQI 45，微风。按规则判断是否适合户外跑步，并给建议。"
    )
    dt = time.perf_counter() - t0
    return {
        "ok": isinstance(result, RunJudgment),
        "elapsed_s": round(dt, 2),
        "result_type": type(result).__name__,
        "result": result.model_dump() if isinstance(result, BaseModel) else str(result),
    }


PROBES = {
    "basic": probe_basic,
    "tools": probe_tools,
    "stream": probe_stream,
    "structured": probe_structured,
}


def main() -> int:
    ensure_utf8_console()
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip", action="append", default=[], choices=sorted(PROBES))
    args = parser.parse_args()

    cfg = load_config()
    print("端点:", cfg.llm.to_safe_dict())
    print("探测时间:", datetime.now().isoformat(timespec="seconds"))

    results: dict[str, dict] = {}
    for name, fn in PROBES.items():
        if name in args.skip:
            print(f"\n[{name}] 跳过")
            continue
        print(f"\n[{name}] 开始...")
        try:
            res = fn(cfg)
            results[name] = res
            brief = "OK" if res.get("ok") else "返回了但不满足预期"
            print(f"[{name}] {brief}")
            # 只打印关键字段，避免刷屏
            for k in ("reply", "elapsed_s", "ttft_s", "chunks", "streamed_text", "usage_metadata",
                      "tool_calls_received", "result"):
                if k in res:
                    v = res[k]
                    if isinstance(v, (str, list)) and len(str(v)) > 300:
                        v = str(v)[:300] + "…"
                    print(f"    {k}: {v}")
        except Exception as exc:  # noqa: BLE001
            results[name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
            print(f"[{name}] 失败: {type(exc).__name__}: {str(exc)[:300]}")
            traceback.print_exc()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / "capabilities.json"
    out_path.write_text(json.dumps({"endpoint": cfg.llm.to_safe_dict(), "results": results},
                                   ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print("\n== 汇总 ==")
    for name, res in results.items():
        print(f"  {name:10s} {'✅' if res.get('ok') else '❌'}")
    print("已写入:", out_path)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        raise SystemExit(1)
