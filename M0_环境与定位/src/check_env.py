"""M0 环境自检（不联网）：Python 版本、关键包版本、可导入性、配置是否存在。

运行：
    .\run.ps1 M0 check_env.py
"""
from __future__ import annotations

import importlib
import importlib.metadata as md
import platform
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from common.labconfig import ConfigError, ensure_utf8_console, load_config  # noqa: E402

PACKAGES = [
    "langgraph",
    "langchain",
    "langchain-core",
    "langchain-openai",
    "langgraph-checkpoint",
    "langgraph-prebuilt",
    "langgraph-sdk",
    "langsmith",
    "openai",
    "pydantic",
]


def main() -> int:
    ensure_utf8_console()
    print("Python :", sys.version.split()[0], "|", platform.platform())
    print("解释器 :", sys.executable)
    print("venv   :", "是（.venv 内）" if ".venv" in sys.prefix.lower() else "否（不在 .venv 里！）")
    print("\n== 关键包版本 ==")
    for name in PACKAGES:
        try:
            print(f"  {name:24s} {md.version(name)}")
        except md.PackageNotFoundError:
            print(f"  {name:24s} <未安装>")

    print("\n== 可导入性 ==")
    for mod in ("langgraph.graph", "langchain.agents", "langchain.chat_models", "langchain_openai", "langchain_core.messages"):
        try:
            importlib.import_module(mod)
            print(f"  import {mod:26s} OK")
        except Exception as exc:  # noqa: BLE001
            print(f"  import {mod:26s} FAIL: {type(exc).__name__}: {exc}")

    print("\n== 配置 ==")
    try:
        cfg = load_config()
        print("  config.toml 存在，内容（脱敏）:")
        for line in cfg.llm.describe().splitlines():
            print("    " + line)
    except ConfigError as exc:
        print("  配置问题:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
