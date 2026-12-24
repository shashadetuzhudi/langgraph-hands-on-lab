"""M3 实验 4：显式循环上限、RemainingSteps 主动收尾、recursion_limit 硬兜底。

四个场景（全部使用本地纯函数，不调用模型）：
  1. 显式业务上限：max_attempts=3，永远失败的 worker → 第 3 次失败后走 stop_max_attempts，
     返回 status="stopped_explicit_cap" 与可解释 summary（不抛异常、不空转）。
  2. 重试成功：succeed_on_attempt=2，max_attempts=5 → 第 2 次成功后走 report_success。
  3. RemainingSteps 主动收尾：max_attempts=1000（业务上限很大），recursion_limit=8；
     路由发现 remaining_steps<=2 就转去 wrap_up_remaining，优雅结束 status="stopped_remaining_steps"。
  4. 不设主动保护（guard_with_remaining_steps=False）且 max_attempts=1000、recursion_limit=8：
     运行到硬上限，抛出 langgraph.errors.GraphRecursionError —— 由调用方 try/except 捕获，演示硬兜底。

运行：在项目根目录执行  cmd /c "run.cmd M3 exp4_loop_limit.py"
"""
import sys
from pathlib import Path

from langgraph.errors import GraphRecursionError

from loop_guard import build_loop_graph

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

CHAPTER_DIR = Path(__file__).resolve().parents[1]
OUT_DIR = CHAPTER_DIR / "output"


def main() -> int:
    report: list[str] = []
    all_ok = True

    def emit(line: str = "") -> None:
        print(line)
        report.append(line)

    emit("=== 循环控制三层防线实验 ===")

    # ------------------------------------------------------------ 1 显式业务上限
    emit("=" * 78)
    emit("1) 显式业务上限：max_attempts=3，worker 永远失败（默认 recursion_limit 很大）")
    g1 = build_loop_graph()
    r1 = g1.invoke({"attempts": 0, "max_attempts": 3, "succeed_on_attempt": 0, "log": []})
    emit(f"status = {r1.get('status')}")
    emit(f"attempts = {r1.get('attempts')}")
    emit(f"summary = {r1.get('summary')}")
    emit("log:")
    for line in r1.get("log", []):
        emit("  - " + line)
    ok1 = (
        r1.get("status") == "stopped_explicit_cap"
        and r1.get("attempts") == 3
        and "max_attempts=3" in r1.get("summary", "")
        and len(r1.get("log", [])) == 3
    )
    all_ok &= ok1
    emit(f"检查：恰好尝试 3 次即停止，返回可解释业务失败 → {'✅' if ok1 else '❌'}")
    emit()

    # ------------------------------------------------------------ 2 重试成功
    emit("=" * 78)
    emit("2) 可恢复：succeed_on_attempt=2，max_attempts=5")
    r2 = g1.invoke({"attempts": 0, "max_attempts": 5, "succeed_on_attempt": 2, "log": []})
    emit(f"status = {r2.get('status')} | attempts = {r2.get('attempts')} | summary = {r2.get('summary')}")
    emit(f"log = {r2.get('log')}")
    ok2 = r2.get("status") == "success" and r2.get("attempts") == 2 and len(r2.get("log", [])) == 2
    all_ok &= ok2
    emit(f"检查：第 2 次成功即停止 → {'✅' if ok2 else '❌'}")
    emit()

    # ------------------------------------------------------------ 3 RemainingSteps 主动收尾
    emit("=" * 78)
    emit("3) RemainingSteps 主动收尾：max_attempts=1000，recursion_limit=8（guard_with_remaining_steps=True）")
    r3 = g1.invoke(
        {"attempts": 0, "max_attempts": 1000, "succeed_on_attempt": 0, "log": []},
        {"recursion_limit": 8},
    )
    emit(f"status = {r3.get('status')}")
    emit(f"attempts = {r3.get('attempts')}")
    emit(f"summary = {r3.get('summary')}")
    emit("log:")
    for line in r3.get("log", []):
        emit("  - " + line)
    ok3 = (
        r3.get("status") == "stopped_remaining_steps"
        and r3.get("attempts") == 6
        and "remaining_steps=1" in r3.get("summary", "")
    )
    all_ok &= ok3
    emit(f"检查：远未到 max_attempts 就被 RemainingSteps 保护主动收尾，无异常 → {'✅' if ok3 else '❌'}")
    emit()

    # ------------------------------------------------------------ 4 硬上限报错
    emit("=" * 78)
    emit("4) 不设 RemainingSteps 保护：max_attempts=1000，recursion_limit=8 → 硬上限抛错")
    g2 = build_loop_graph(guard_with_remaining_steps=False)
    ok4 = False
    try:
        r4 = g2.invoke(
            {"attempts": 0, "max_attempts": 1000, "succeed_on_attempt": 0, "log": []},
            {"recursion_limit": 8},
        )
        emit(f"意外没有报错：status={r4.get('status')} attempts={r4.get('attempts')}")
    except GraphRecursionError as exc:
        msg = str(exc).splitlines()[0]
        emit(f"捕获异常类型: {type(exc).__module__}.{type(exc).__name__}")
        emit(f"异常信息: {msg}")
        ok4 = "Recursion limit of 8 reached without hitting a stop condition" in msg
    all_ok &= ok4
    emit(f"检查：触发 langgraph.errors.GraphRecursionError 并被调用方捕获 → {'✅' if ok4 else '❌'}")
    emit()

    emit("总检查: " + ("✅ 全部符合预期" if all_ok else "❌ 有不符合预期的项"))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "loop_limit_report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("报告已写入:", OUT_DIR / "loop_limit_report.txt")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
