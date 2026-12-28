"""M9 进阶模块工具：每个工具 = 一个被模拟子 Agent 的薄包装。

工具内部直接调用已完成的课堂演示成品模块（Node 引擎核心/测试/文件信息），只返回结果 JSON，
不在这里重复实现相位/渲染/测试细节。
"""
import json
import subprocess
import sys
from pathlib import Path

from langchain.tools import tool

PROJECT_DIR = Path(__file__).resolve().parents[1]
CHAPTER_ROOT = PROJECT_DIR.parent
DEMO_DIR = PROJECT_DIR / "demo"
CLI = DEMO_DIR / "src" / "core_cli.js"
TEST_FILE = DEMO_DIR / "tests" / "engine_core.test.mjs"
GOLDEN_FILE = PROJECT_DIR / "data" / "golden_cases.json"


def _run_cmd(args: list[str], timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, cwd=str(CHAPTER_ROOT))


def _run_node_cli(*args: str) -> str:
    p = _run_cmd(["node", str(CLI), *args])
    if p.returncode != 0:
        return json.dumps({"ok": False, "error": (p.stdout or p.stderr or f"node exit {p.returncode}").strip()[:500]}, ensure_ascii=False)
    try:
        return json.dumps(json.loads(p.stdout), ensure_ascii=False)
    except Exception as exc:
        return json.dumps({"ok": False, "error": f"invalid engine_cli JSON: {exc}", "raw": p.stdout[:300]}, ensure_ascii=False)


@tool
def inspect_spec() -> str:
    """查询发动机相位规范：四冲程角度范围、四缸点火顺序/相位偏移/间隔（只读规范，不计算具体角度状态）。"""
    return _run_node_cli("spec")


@tool
def single_cylinder(theta: float) -> str:
    """调用单缸运动学模块：输入曲轴循环角 theta(0~720°)，返回单缸 phase/stroke/气门/活塞/火花状态 JSON。"""
    return _run_node_cli("single", str(theta))


@tool
def four_cylinder(theta: float) -> str:
    """调用四缸运动学模块：输入曲轴循环角 theta(0~720°)，返回直列四缸四个缸的状态、点火顺序和相位偏移 JSON。"""
    return _run_node_cli("four", str(theta))


@tool
def run_demo_qa() -> str:
    """运行课堂演示核心 QA 测试（Node 单测），返回通过/失败摘要，用于确认演示成品测试是否通过。"""
    try:
        p = _run_cmd(["node", str(TEST_FILE)], timeout=30)
        out = (p.stdout or "").strip()
        lines = out.splitlines()
        passed = sum(1 for l in lines if l.startswith("PASS "))
        summary = {"ok": p.returncode == 0, "passed": passed, "total_reported": any("ALL " in l for l in lines), "exit_code": p.returncode, "tail": lines[-3:]}
        if p.returncode != 0:
            summary["error"] = (p.stderr or out)[-500:]
        return json.dumps(summary, ensure_ascii=False)
    except Exception as exc:
        return json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False)


@tool
def get_demo_info() -> str:
    """获取课堂演示成品的使用方式、文件入口和功能摘要（只读文件信息）。"""
    entry = DEMO_DIR / "index.html"
    core = DEMO_DIR / "src" / "engine_core.js"
    info = {
        "ok": entry.exists() and core.exists(),
        "demo_entry": "demo/index.html",
        "open_instruction": "在教室电脑用 Chrome/Edge 双击打开 demo/index.html（离线，无需服务器）",
        "features": ["单缸四冲程", "直列四缸 1-3-4-2", "播放/暂停/±10°单步/角度滑条/转速调节", "四冲程颜色图例/点火高亮"],
        "teaching_model": "教学级运动学：cycle 720°, firing interval 180°, 不做 CFD/热力学/真实硬件",
    }
    if not info["ok"]:
        info["error"] = "demo files missing"
    return json.dumps(info, ensure_ascii=False)
