"""M3 实验 1：Send 动态 fan-out —— 同一张图，输入几个城市就并行几个 worker。

观察点：
  1. 输入 3 个城市：stream_mode="updates" 里出现 3 次 fetch_city 的更新（各只带回自己的城市结果）；
     输入 5 个城市：出现 5 次。同一张编译好的图，分支数量由数据动态决定。
  2. 最后只出现一次 aggregate_results（fan-in），它看到的是全部 worker 汇总后的 results/errors。
  3. results 的原始顺序可能随并行调度变化，但 aggregate_results 按请求城市顺序整理出
     weather_by_city，所以最终主数据顺序稳定。

运行：在项目根目录执行  cmd /c "run.cmd M3 exp1_send_dynamic_fanout.py"
"""
import sys
from pathlib import Path

from weather_fanout import build_weather_graph

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

CHAPTER_DIR = Path(__file__).resolve().parents[1]
OUT_DIR = CHAPTER_DIR / "output"

SCENARIOS = [
    ("3 个城市", ["北京", "上海", "成都"]),
    ("5 个城市", ["北京", "上海", "成都", "广州", "哈尔滨"]),
]


def main() -> int:
    graph = build_weather_graph()
    report: list[str] = []
    all_ok = True

    def emit(line: str = "") -> None:
        print(line)
        report.append(line)

    emit("=== Send 动态 fan-out 演示（同一张已编译图，输入城市数可变）===")
    for title, cities in SCENARIOS:
        emit("=" * 78)
        emit(f"场景：{title}  cities={cities!r}")
        payload = {"request": f"查询{title}的天气", "cities": cities}

        emit("节点执行轨迹（stream_mode='updates'）：")
        worker_cities: list[str] = []
        worker_chunks = 0
        aggregate_chunks = 0
        for chunk in graph.stream(payload, stream_mode="updates"):
            for node_name, partial in chunk.items():
                if node_name == "fetch_city":
                    worker_chunks += 1
                    got = [item["city"] for item in partial.get("results", [])]
                    worker_cities.extend(got)
                    emit(f"  fetch_city 实例#{worker_chunks}: 自己这一路的结果城市={got}"
                         + (f" errors={partial.get('errors')}" if partial.get("errors") else ""))
                elif node_name == "aggregate_results":
                    aggregate_chunks += 1
                    emit(f"  aggregate_results（fan-in）: 更新字段={sorted(partial.keys())}")
                else:
                    emit(f"  {node_name}: 更新字段={sorted(partial.keys())}")

        final = graph.invoke(payload)
        emit(f"最终 status = {final.get('status')}")
        emit(f"weather_by_city 的城市顺序 = {list(final.get('weather_by_city', {}).keys())}")
        emit("summary:")
        for line in final.get("summary", "").splitlines():
            emit("  " + line)

        ok = (
            worker_chunks == len(cities)
            and aggregate_chunks == 1
            and sorted(worker_cities) == sorted(cities)
            and final.get("status") == "complete"
            and list(final.get("weather_by_city", {}).keys()) == cities
            and final.get("errors") == []
        )
        all_ok &= ok
        emit(f"检查：worker 实例数={worker_chunks}（预期 {len(cities)}），聚合节点运行 {aggregate_chunks} 次（预期 1）→ {'✅' if ok else '❌'}")
        emit()

    emit("总检查: " + ("✅ 全部符合预期" if all_ok else "❌ 有不符合预期的项"))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "send_fanout_report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("报告已写入:", OUT_DIR / "send_fanout_report.txt")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
