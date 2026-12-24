"""M3 实验 3：Command 同时更新 State 并跳转 —— 数据质量小路由。

三个场景：
  A 数据齐全（北京）              ：data_check 直接 Command → judge_node，不补查
  B 数据缺失但可恢复（上海）      ：data_check 更新 attempts+1 并 goto retry_fetch_node；
                                    补查成功 → 普通边回 data_check → Command → judge_node
  C 数据缺失且补查多次仍失败（拉萨）：补查 max_attempts=2 次 → data_check goto explain_node

观察点：
  - data_check 没有显式出边，去向全由它返回的 Command(goto=...) 决定；
  - Command(update=...) 与 goto 同时生效：attempts、route_note、route_history 都被写入；
  - route_history / retry_log 使用 operator.add，多轮追加不丢；
  - retry_fetch_node → data_check 是普通边（回边），形成有限循环。

运行：在项目根目录执行  cmd /c "run.cmd M3 exp3_command_router.py"
"""
import sys
from pathlib import Path

from command_router import build_command_router

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

CHAPTER_DIR = Path(__file__).resolve().parents[1]
OUT_DIR = CHAPTER_DIR / "output"

BEIJING_WEATHER = {"condition": "晴", "temp_c": 22, "aqi": 45, "wind_kmh": 9}

SCENARIOS = [
    (
        "A. 数据齐全 → judge_node",
        {"city": "北京", "weather": dict(BEIJING_WEATHER), "attempts": 0, "max_attempts": 2,
         "route_history": [], "retry_log": []},
        ["data_check", "judge_node"],
        0,
        "适合户外跑步",
    ),
    (
        "B. 数据缺失但可恢复（上海第一次补查成功）",
        {"city": "上海", "weather": None, "attempts": 0, "max_attempts": 2,
         "route_history": [], "retry_log": []},
        ["data_check", "retry_fetch_node", "data_check", "judge_node"],
        1,
        "适合户外跑步",
    ),
    (
        "C. 数据缺失且补查 2 次仍失败（拉萨）→ explain_node",
        {"city": "拉萨", "weather": None, "attempts": 0, "max_attempts": 2,
         "route_history": [], "retry_log": []},
        ["data_check", "retry_fetch_node", "data_check", "retry_fetch_node", "data_check", "explain_node"],
        2,
        "无法判断（数据缺失）",
    ),
]


def main() -> int:
    graph = build_command_router()
    report: list[str] = []
    all_ok = True

    def emit(line: str = "") -> None:
        print(line)
        report.append(line)

    emit("=== Command 同时更新 State + 跳转：数据质量路由 ===")
    for title, payload, expected_nodes, expected_attempts, expected_verdict in SCENARIOS:
        emit("=" * 78)
        emit(title)

        # 先观察实际执行了哪些节点（stream updates 每个 chunk 的 key 是刚执行完的节点名）
        executed: list[str] = []
        for chunk in graph.stream(payload, stream_mode="updates"):
            executed.extend(chunk.keys())
        emit(f"实际执行节点序列: {' → '.join(executed)}")

        final = graph.invoke(payload)
        emit(f"attempts = {final.get('attempts')}")
        emit(f"route_note（最近一次路由说明） = {final.get('route_note')}")
        emit("route_history（追加 reducer，完整轨迹）:")
        for line in final.get("route_history", []):
            emit("  - " + line)
        emit(f"retry_log = {final.get('retry_log')}")
        emit(f"verdict = {final.get('verdict')}")
        emit(f"summary = {final.get('summary')}")

        ok = (
            executed == expected_nodes
            and final.get("attempts") == expected_attempts
            and final.get("verdict") == expected_verdict
        )
        all_ok &= ok
        emit(f"检查：节点序列/补查次数/判定符合预期 → {'✅' if ok else '❌'}")
        emit()

    emit("总检查: " + ("✅ 全部符合预期" if all_ok else "❌ 有不符合预期的项"))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "command_router_report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("报告已写入:", OUT_DIR / "command_router_report.txt")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
