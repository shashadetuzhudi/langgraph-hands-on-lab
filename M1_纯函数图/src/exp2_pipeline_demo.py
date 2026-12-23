"""M1 实验 2：跑「候选城市跑步判断流水线」的五个代表场景。

每个场景：
  1) 用 graph.stream(..., stream_mode="updates") 偷看一下每个节点实际返回了哪些字段（只读观察；
     正式的流式 API 在 M8 学，这里借它把“部分更新”和执行路径显性化）；
  2) 用 graph.invoke(...) 拿最终 State，打印 advice_kind / errors / summary。

全部是纯函数 + 本地假数据：不调用模型、不发网络请求、每次结果完全一致。

运行：在项目根目录执行  cmd /c "run.cmd M1 exp2_pipeline_demo.py"
"""
import sys
from pathlib import Path

from pipeline import build_graph

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

CHAPTER_DIR = Path(__file__).resolve().parents[1]
OUT_DIR = CHAPTER_DIR / "output"

SCENARIOS = [
    ("A. 北京单城 → 天气各项达标，走户外分支", ["北京"], "北京今天适合晨跑吗？"),
    ("B. 北京 + 成都 → 一城适合一城不适合，至少一城适合 → 仍走户外分支", ["北京", "成都"], "这两个城市今天适合户外跑步吗？"),
    ("C. 成都 + 石家庄 → 两城 AQI 都超标 → 走室内分支", ["成都", "石家庄"], "这两个城市今天适合户外跑步吗？"),
    ("D. 拉萨 → 没有模拟数据，无法评估 → 走室内分支", ["拉萨"], "拉萨今天适合户外跑步吗？"),
    ("E. 别名 + 重复 + 空名称 + 缺失 → 规范化 & errors 追加 reducer", [" beijing ", "北京", "", "拉萨"], "清洗城市名后帮我评估。"),
]


def trace_updates(graph, payload: dict) -> list[str]:
    """返回形如 ['normalize_cities -> [cities, errors]', ...] 的轨迹行。"""
    lines: list[str] = []
    for chunk in graph.stream(payload, stream_mode="updates"):
        # stream_mode="updates" 的每个 chunk：{节点名: 该节点返回的部分更新}
        for node_name, partial in chunk.items():
            fields = ", ".join(sorted(partial.keys())) if isinstance(partial, dict) else str(partial)
            lines.append(f"{node_name} -> [{fields}]")
    return lines


def main() -> int:
    graph = build_graph()
    report_lines: list[str] = []

    def emit(line: str = "") -> None:
        print(line)
        report_lines.append(line)

    for title, raw_cities, request in SCENARIOS:
        emit("=" * 78)
        emit(title)
        emit(f"输入: request={request!r}  cities={raw_cities!r}")

        payload = {"request": request, "cities": raw_cities}
        emit("节点执行轨迹（每个节点返回的字段名）:")
        for line in trace_updates(graph, payload):
            emit("  " + line)

        final = graph.invoke(payload)
        emit(f"advice_kind : {final.get('advice_kind')}")
        emit(f"errors      : {final.get('errors')}")
        emit("summary:")
        for line in final.get("summary", "").splitlines():
            emit("  " + line)
        emit()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "pipeline_demo_report.txt").write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    print("报告已写入:", OUT_DIR / "pipeline_demo_report.txt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
