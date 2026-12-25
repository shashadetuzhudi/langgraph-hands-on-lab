"""M8 实验 3：用 updates 流 + 本地结构化日志定位“节点输入/输出不一致”的故障。

人为注入 bug：fetching 得到上海阵雨 8℃/湿度95%，但 buggy_judge 忽略阵雨，输出“适合户外跑步”。
JsonlLogger 记录每个节点的 input/output（脱敏工具）；脚本读取 events.jsonl，找出前后不一致的节点并打印报告。
运行：cmd /c "run.cmd M8 exp3_fault_trace.py"
"""
import json
import sys
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from observability import JsonlLogger

OUT_DIR = Path(__file__).resolve().parents[1] / "output"
EVENTS = OUT_DIR / "fault_trace_events.jsonl"


class TraceState(TypedDict, total=False):
    city: str
    weather: str
    verdict: str


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if EVENTS.exists():
        EVENTS.unlink()
    logger = JsonlLogger(EVENTS)

    def fetching(state: TraceState) -> dict:
        inp = {"city": state.get("city")}
        weather = "上海：阵雨，8℃，湿度95%"
        out = {"weather": weather}
        logger.log("node_io", node="fetching", input=inp, output=out)
        return out

    def buggy_judge(state: TraceState) -> dict:
        inp = {"weather": state.get("weather")}
        verdict = "适合户外跑步"          # ← 故意错误：忽略阵雨/低温/高湿
        out = {"verdict": verdict}
        logger.log("node_io", node="buggy_judge", input=inp, output=out)
        return out

    builder = StateGraph(TraceState)
    builder.add_node("fetching", fetching)
    builder.add_node("buggy_judge", buggy_judge)
    builder.add_edge(START, "fetching")
    builder.add_edge("fetching", "buggy_judge")
    builder.add_edge("buggy_judge", END)
    graph = builder.compile()

    print("=" * 78)
    print("【流式 updates 轨迹】")
    for chunk in graph.stream({"city": "上海"}, stream_mode="updates"):
        for node, partial in chunk.items():
            print(f"  {node} -> {partial}")

    events = [json.loads(line) for line in EVENTS.read_text(encoding="utf-8").splitlines() if line.strip()]
    print("\n【本地 JSONL 节点输入/输出】", EVENTS.name)
    for e in events:
        print(" ", json.dumps(e, ensure_ascii=False))

    # 简单一致性断言：weather 含阵雨且湿度95% -> 应“不适合户外跑步”；找到输出“适合”的节点即故障点
    fault_node = None
    for e in events:
        if e.get("event") != "node_io":
            continue
        weather = str(e.get("input", {}).get("weather", "")) + str(e.get("output", {}).get("weather", ""))
        verdict = str(e.get("output", {}).get("verdict", ""))
        if "阵雨" in weather and "适合户外跑步" in verdict and "不适合" not in verdict:
            fault_node = e.get("node")
            print("\n【故障定位】")
            print("  不一致节点:", fault_node)
            print("  输入(上游 weather):", e["input"])
            print("  输出(本节点 verdict):", e["output"])
            print("  预期: 阵雨/8℃/湿度95% → 应走 '不适合户外跑步 / indoor'，但输出 '适合户外跑步' → 故障在", fault_node)
            break

    if fault_node == "buggy_judge":
        logger.log("trace_fault_found", node=fault_node, expected="indoor", actual="outdoor")
        print("\n检查：用 updates + JSONL 节点 I/O 成功定位到 buggy_judge =", "✅")
        return 0
    print("\n未找到预期故障节点 ❌")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
