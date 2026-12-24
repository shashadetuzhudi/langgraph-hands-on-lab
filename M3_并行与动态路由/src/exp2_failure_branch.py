"""M3 实验 2：故意设计失败分支，验证并行失败不会写坏主数据。

两个失败来源（都在 worker 的预期异常捕获范围）：
  - "故障城"：lookup_city 抛 CityDataError（模拟天气源临时故障）
  - "拉萨"  ：不在本地假数据表中，抛 LookupError（没有该城市数据）

预期：
  - 成功的 worker 只写 results；失败的 worker 只写 errors，不写 results；
  - 部分失败时 status="partial"，主数据 weather_by_city 只包含成功城市且内容完整；
  - 全部失败时 status="failed"，weather_by_city 为空，errors 记录原因；
  - 失败分支不会把半成品/错误对象写进主数据，也不会覆盖成功的并行结果。

注意：这里 catch 的是预期内的数据源异常，返回结构化错误更新，让图能继续汇总。
     未捕获的程序 bug / 模型节点异常、重试退避、熔断、幂等属于 M7 的可靠性范围。
     全程纯函数、离线、无模型。

运行：在项目根目录执行  cmd /c "run.cmd M3 exp2_failure_branch.py"
"""
import sys
from pathlib import Path

from weather_fanout import CITY_WEATHER, FAIL_CITY, build_weather_graph

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

CHAPTER_DIR = Path(__file__).resolve().parents[1]
OUT_DIR = CHAPTER_DIR / "output"


def main() -> int:
    graph = build_weather_graph()
    report: list[str] = []
    all_ok = True

    def emit(line: str = "") -> None:
        print(line)
        report.append(line)

    def show_trace(payload: dict) -> None:
        emit("节点执行轨迹（每个并行 worker 返回哪些通道）：")
        for chunk in graph.stream(payload, stream_mode="updates"):
            for node_name, partial in chunk.items():
                if node_name == "fetch_city":
                    if "results" in partial:
                        item = partial["results"][0]
                        emit(f"  fetch_city -> results=[{item['city']} ok={item['ok']}]")
                    elif "errors" in partial:
                        emit(f"  fetch_city -> errors={partial['errors']}（未写 results）")
                else:
                    emit(f"  {node_name} -> 字段 {sorted(partial.keys())}")

    # ------------------------------------------------------------ 场景 1：部分失败
    mixed = ["北京", FAIL_CITY, "上海", "拉萨", "成都"]
    emit("=" * 78)
    emit(f"场景 1：部分成功 + 部分失败  cities={mixed!r}")
    show_trace({"request": "混合场景", "cities": mixed})
    final = graph.invoke({"request": "混合场景", "cities": mixed})

    emit(f"status = {final.get('status')}")
    emit(f"results（仅成功记录） = {[(x['city'], x['ok']) for x in final.get('results', [])]}")
    emit(f"weather_by_city 主数据城市 = {list(final.get('weather_by_city', {}).keys())}")
    emit(f"errors = {final.get('errors')}")
    emit("summary:")
    for line in final.get("summary", "").splitlines():
        emit("  " + line)

    expected_ok = ["北京", "上海", "成都"]
    errors_sorted = sorted(final.get("errors", []))
    ok1 = (
        final.get("status") == "partial"
        and list(final.get("weather_by_city", {}).keys()) == expected_ok
        and len(final.get("results", [])) == 3
        and all(item.get("ok") is True for item in final.get("results", []))
        and FAIL_CITY not in final.get("weather_by_city", {})
        and "拉萨" not in final.get("weather_by_city", {})
        and len(errors_sorted) == 2
        and any(e.startswith(FAIL_CITY) for e in errors_sorted)
        and any(e.startswith("拉萨") for e in errors_sorted)
        # 成功城市的数据完好无损，与假数据源一致
        and final["weather_by_city"]["北京"] == CITY_WEATHER["北京"]
        and final["weather_by_city"]["成都"] == CITY_WEATHER["成都"]
        and "失败/错误记录" in final.get("summary", "")
    )
    all_ok &= ok1
    emit(f"检查：部分失败时成功数据完整、失败只进 errors、主数据无失败/脏数据 → {'✅' if ok1 else '❌'}")
    emit()

    # ------------------------------------------------------------ 场景 2：全部失败
    failed_all = [FAIL_CITY, "拉萨"]
    emit("=" * 78)
    emit(f"场景 2：全部失败  cities={failed_all!r}")
    show_trace({"request": "全部失败场景", "cities": failed_all})
    final2 = graph.invoke({"request": "全部失败场景", "cities": failed_all})
    emit(f"status = {final2.get('status')}")
    emit(f"results = {final2.get('results')}")
    emit(f"weather_by_city = {final2.get('weather_by_city')}")
    emit(f"errors = {sorted(final2.get('errors', []))}")
    emit("summary:")
    for line in final2.get("summary", "").splitlines():
        emit("  " + line)

    ok2 = (
        final2.get("status") == "failed"
        and final2.get("results", []) == []
        and final2.get("weather_by_city") == {}
        and len(final2.get("errors", [])) == 2
    )
    all_ok &= ok2
    emit(f"检查：全部失败时 status=failed、主数据为空、errors 有 2 条原因 → {'✅' if ok2 else '❌'}")
    emit()
    emit("总检查: " + ("✅ 全部符合预期" if all_ok else "❌ 有不符合预期的项"))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "failure_branch_report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("报告已写入:", OUT_DIR / "failure_branch_report.txt")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
