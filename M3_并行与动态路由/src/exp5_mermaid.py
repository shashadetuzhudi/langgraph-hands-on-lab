"""M3 实验 5：导出三张图的 Mermaid 文本并核对结构（离线，不联网）。

产物（output/）：
  send_graph.mmd / send_graph.md          Send 动态 fan-out 图
  command_graph.mmd / command_graph.md    Command 路由图（data_check 三条虚线出边）
  loop_graph.mmd / loop_graph.md          循环上限图（work 的自环 work -.-> work）

特别观察：
  Mermaid 画的是**静态拓扑**：Send 图里只画一个 fetch_city 节点和一条来自 normalize_cities 的虚线；
  运行时这个 worker 会按输入城市数实例化多次（见 exp1：3 城 3 次、5 城 5 次）。
  Command 图里 data_check 明明没有写 add_edge/add_conditional_edges，却画出三条虚线——
  这是它返回类型 Command[Literal[...]] 告诉框架的可能目的地。

运行：在项目根目录执行  cmd /c "run.cmd M3 exp5_mermaid.py"
"""
import sys
from pathlib import Path

from command_router import build_command_router
from loop_guard import build_loop_graph
from weather_fanout import build_weather_graph

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

CHAPTER_DIR = Path(__file__).resolve().parents[1]
OUT_DIR = CHAPTER_DIR / "output"


def main() -> int:
    graphs = [
        ("send_graph", "Send 动态 fan-out / fan-in 图", build_weather_graph()),
        ("command_graph", "Command 路由小图", build_command_router()),
        ("loop_graph", "显式上限 + RemainingSteps 循环图", build_loop_graph()),
    ]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    all_ok = True

    for stem, title, graph in graphs:
        drawable = graph.get_graph()
        mermaid = drawable.draw_mermaid()
        print("=" * 78)
        print(f"{title}  [{stem}]")
        print("业务节点:", sorted(str(n) for n in drawable.nodes if not str(n).startswith("__")))
        print("边（* 表示条件边/Command 虚线边）:")
        for edge in drawable.edges:
            flag = " *" if getattr(edge, "conditional", False) else ""
            print(f"  {edge.source} -> {edge.target}{flag}")
        print("-- Mermaid --")
        print(mermaid)

        mmd_path = OUT_DIR / f"{stem}.mmd"
        md_path = OUT_DIR / f"{stem}.md"
        mmd_path.write_text(mermaid, encoding="utf-8")
        md_path.write_text("```mermaid\n" + mermaid.rstrip() + "\n```\n", encoding="utf-8")
        print(f"已写入: {mmd_path.name} / {md_path.name}\n")

    # 结构核对
    g_send = build_weather_graph().get_graph()
    g_cmd = build_command_router().get_graph()
    g_loop = build_loop_graph().get_graph()
    checks = {
        "send 图：normalize_cities -.-> fetch_city 是条件边": any(
            e.source == "normalize_cities" and e.target == "fetch_city" and getattr(e, "conditional", False)
            for e in g_send.edges
        ),
        "send 图：fetch_city --> aggregate_results 是普通边": any(
            e.source == "fetch_city" and e.target == "aggregate_results" and not getattr(e, "conditional", False)
            for e in g_send.edges
        ),
        "command 图：data_check 有 3 条虚线出边（judge/retry/explain）": sorted(
            e.target for e in g_cmd.edges if e.source == "data_check" and getattr(e, "conditional", False)
        ) == ["explain_node", "judge_node", "retry_fetch_node"],
        "command 图：retry_fetch_node --> data_check 是普通回边": any(
            e.source == "retry_fetch_node" and e.target == "data_check" and not getattr(e, "conditional", False)
            for e in g_cmd.edges
        ),
        "loop 图：work -.-> work 条件自环存在": any(
            e.source == "work" and e.target == "work" and getattr(e, "conditional", False)
            for e in g_loop.edges
        ),
    }
    print("== 结构核对 ==")
    for name, ok in checks.items():
        print(f"  {'✅' if ok else '❌'} {name}")
        all_ok &= ok
    print("总检查:", "✅ 全部符合预期" if all_ok else "❌ 有不符合预期的项")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
