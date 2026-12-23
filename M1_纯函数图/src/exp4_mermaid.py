"""M1 实验 4：导出流程图 Mermaid，核对“我们画的图”和“框架理解的图”是否一致。

运行：在项目根目录执行  cmd /c "run.cmd M1 exp4_mermaid.py"
产物：
  output/pipeline_graph.mmd  纯 Mermaid 文本
  output/pipeline_graph.md   包在 ```mermaid 代码块里，支持 Mermaid 的 Markdown 预览可直接渲染
"""
import sys
from pathlib import Path

from pipeline import build_graph

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

CHAPTER_DIR = Path(__file__).resolve().parents[1]
OUT_DIR = CHAPTER_DIR / "output"


def main() -> int:
    graph = build_graph()
    drawable = graph.get_graph()          # 把编译后的图转成可绘制结构
    mermaid = drawable.draw_mermaid()     # 生成 Mermaid 文本（不联网、不调用外部服务）

    print("== Mermaid 文本 ==")
    print(mermaid)

    # 顺便核对节点与边：__start__/__end__ 是框架内部节点
    node_names = sorted(n for n in drawable.nodes if not str(n).startswith("__"))
    print("\n== 结构核对 ==")
    print("业务节点:", node_names)
    print("节点数:", len(node_names), "（预期 5 个）")
    print("边的数量:", len(drawable.edges), "（预期 7 条：START 1 条 + 顺序 2 条 + 条件分支 2 条 + 分支到 END 2 条）")

    expected_nodes = {"normalize_cities", "fetch_weather", "judge_running", "outdoor_advice", "indoor_advice"}
    ok_nodes = set(node_names) == expected_nodes
    print("节点集合与设计一致:", "✅" if ok_nodes else "❌")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    mmd_path = OUT_DIR / "pipeline_graph.mmd"
    md_path = OUT_DIR / "pipeline_graph.md"
    mmd_path.write_text(mermaid, encoding="utf-8")
    md_path.write_text("```mermaid\n" + mermaid.rstrip() + "\n```\n", encoding="utf-8")
    print("已写入:", mmd_path)
    print("已写入:", md_path)
    return 0 if ok_nodes else 1


if __name__ == "__main__":
    raise SystemExit(main())
