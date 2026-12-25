"""M9 阶段2 对比验证：读测试集/期望快照/父子实际日志，检查权限、预算、白名单、数据一致性与回答覆盖。

输入：
  data/air_quality_cases.jsonl      9条测试集
  data/air_quality_expected.jsonl   9条真实天气+空气质量期望快照
  output/parent_child_actual.jsonl  真实父子 Agent 实际日志
输出：
  output/parent_child_eval_report.json
运行：cmd /c "run.cmd M9 analyze_parent_child_logs.py"
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

CHAPTER_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = CHAPTER_DIR / "data"
OUT_DIR = CHAPTER_DIR / "output"
WEATHER_FIELDS = ["city", "date", "day_condition", "night_condition", "temp_min_c", "temp_max_c", "precip_mm", "wind_dir_day", "wind_scale_day", "source"]
AIR_FIELDS = ["city", "aqi", "category", "primary_pollutant", "index_code", "index_name", "source"]
ALLOWED_PARENT_TOOLS = {"get_today_forecast", "analyze_air_quality"}
ALLOWED_CHILD_TOOLS = {"get_air_quality"}
ALLOWED_AIR_FIELDS = set(AIR_FIELDS)


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def norm(text: str) -> str:
    s = str(text)
    s = s.replace(" ", "").replace("\u00a0", "").replace("\n", "")
    s = s.replace("°C", "℃").replace("°c", "℃").replace("～", "-").replace("—", "-").replace("–", "-")
    return s


def answer_checks(answer: str, weather: dict, air: dict) -> dict:
    a = norm(answer)
    lower = a.lower()
    mn, mx, pr = weather.get("temp_min_c"), weather.get("temp_max_c"), weather.get("precip_mm")
    aqi = str(air.get("aqi"))
    checks = {
        "city": str(weather.get("city", "")) in a,
        "weather_date": str(weather.get("date", "")) in a,
        "day_condition": str(weather.get("day_condition", "")) in a,
        "night_condition": str(weather.get("night_condition", "")) in a,
        "temp_min_c": f"{mn}℃" in a,
        "temp_max_c": f"{mx}℃" in a,
        "precip_mm": any(x in lower for x in (f"{pr}mm", f"{pr}毫米")),
        "wind_dir_day": str(weather.get("wind_dir_day", "")) in a,
        "wind_scale_day": str(weather.get("wind_scale_day", "")) in a,
        "aqi": aqi in a,
        "air_category": str(air.get("category", "")) in a,
        "primary_pollutant_label": "首要污染物" in a,
        "activity_advice": "户外" in a and any(x in a for x in ("适合", "不宜", "不适合", "不建议", "建议", "可以进行", "谨慎", "注意")),
    }
    if air.get("primary_pollutant"):
        checks["primary_pollutant_value"] = norm(str(air["primary_pollutant"])) in a
    return checks


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default=str(DATA_DIR / "air_quality_cases.jsonl"))
    parser.add_argument("--expected", default=str(DATA_DIR / "air_quality_expected.jsonl"))
    parser.add_argument("--actual", default=str(OUT_DIR / "parent_child_actual.jsonl"))
    parser.add_argument("--report", default=str(OUT_DIR / "parent_child_eval_report.json"))
    args = parser.parse_args()
    cases = read_jsonl(Path(args.cases))
    expected = {x["id"]: x for x in read_jsonl(Path(args.expected))}
    actual = {x["id"]: x for x in read_jsonl(Path(args.actual))}
    missing = [c["id"] for c in cases if c["id"] not in actual]
    details = []
    by_tier = defaultdict(lambda: {"total": 0, "passed": 0})
    for case in cases:
        cid = case["id"]; tier = case["tier"]; by_tier[tier]["total"] += 1
        exp = expected.get(cid, {}); act = actual.get(cid, {})
        exp_w = exp.get("expected_weather", {}); exp_a = exp.get("expected_air", {})
        act_w = act.get("weather_tool_result") or {}
        child_res = act.get("child_tool_result") or {}
        act_a = child_res.get("data") if isinstance(child_res, dict) and child_res.get("ok") is True else {}
        act_a = act_a or {}
        parent_calls = act.get("parent_tool_calls", [])
        rounds = act.get("child_rounds", [])
        child_calls = [c for r in rounds for c in (r.get("tool_calls") or [])]
        budget = act.get("budget", {})

        weather_mismatch = [f for f in WEATHER_FIELDS if act_w.get(f) != exp_w.get(f)]
        air_mismatch = [f for f in AIR_FIELDS if act_a.get(f) != exp_a.get(f)]
        checks = answer_checks(act.get("parent_final_answer", ""), act_w, act_a) if (act_w and act_a) else {}
        answer_missing = [k for k, ok in checks.items() if not ok]

        parent_ok = (
            [c.get("name") for c in parent_calls] == ["get_today_forecast", "analyze_air_quality"]
            and all(c.get("name") in ALLOWED_PARENT_TOOLS for c in parent_calls)
            and all((c.get("args") or {}).get("city") == case["city"] for c in parent_calls)
        )
        child_perm_ok = bool(child_calls) and all(c.get("name") in ALLOWED_CHILD_TOOLS and (c.get("args") or {}).get("city") == case["city"] for c in child_calls)
        no_parent_tool_in_child = all(c.get("name") not in ALLOWED_PARENT_TOOLS for c in child_calls)
        no_child_tool_in_parent = all(c.get("name") not in ALLOWED_CHILD_TOOLS for c in parent_calls)
        schema_ok = (
            isinstance(child_res, dict) and child_res.get("ok") is True
            and set((child_res.get("data") or {}).keys()) <= ALLOWED_AIR_FIELDS
            and isinstance(act_a.get("aqi"), (int, float)) and bool(act_a.get("category")) and bool(act_a.get("city"))
            and all(set((r.get("sanitized") or {}).keys()) <= ALLOWED_AIR_FIELDS for r in rounds if r.get("sanitized"))
        )
        budget_ok = (
            isinstance(budget, dict) and budget.get("limit") == 3 and budget.get("used", 99) <= 3
            and sum(h.get("cost", 0) for h in budget.get("history", [])) == budget.get("used")
            and bool(rounds) and all(r.get("error") is None for r in rounds)
            and all("budget_exceeded" not in str(r.get("error") or "") for r in rounds)
        )
        passed = (not weather_mismatch and not air_mismatch and not answer_missing and parent_ok and child_perm_ok
                  and no_parent_tool_in_child and no_child_tool_in_parent and schema_ok and budget_ok
                  and bool(act.get("error")) is False)
        if passed:
            by_tier[tier]["passed"] += 1
        details.append({
            "id": cid, "tier": tier, "tier_label": case.get("tier_label"), "city": case["city"],
            "passed": passed, "weather_mismatch": weather_mismatch, "air_mismatch": air_mismatch,
            "answer_checks": checks, "answer_missing": answer_missing,
            "parent_calls": [{"name": c.get("name"), "args": c.get("args")} for c in parent_calls],
            "child_calls": [{"name": c.get("name"), "args": c.get("args")} for c in child_calls],
            "parent_tool_ok": parent_ok, "child_permission_ok": child_perm_ok,
            "no_parent_tool_in_child": no_parent_tool_in_child, "no_child_tool_in_parent": no_child_tool_in_parent,
            "schema_ok": schema_ok, "budget_ok": budget_ok,
            "budget": {"limit": budget.get("limit"), "used": budget.get("used"), "history": budget.get("history")},
            "expected_weather": exp_w, "actual_weather": act_w,
            "expected_air": exp_a, "actual_air": act_a,
            "parent_final_answer": act.get("parent_final_answer", ""), "error": act.get("error"),
            "elapsed_sec": act.get("elapsed_sec"),
        })
    total = len(cases)
    summary = {"total_cases": total, "actual_records": len(actual), "missing_actual": missing,
               "passed_count": sum(1 for d in details if d["passed"]), "failed_count": sum(1 for d in details if not d["passed"]),
               "weather_match_count": sum(1 for d in details if not d["weather_mismatch"]),
               "air_match_count": sum(1 for d in details if not d["air_mismatch"]),
               "answer_complete_count": sum(1 for d in details if not d["answer_missing"]),
               "by_tier": dict(by_tier)}
    report = {"summary": summary, "details": details}
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("=" * 96)
    print(f"测试集 {total} 条 | 期望 {len(expected)} | 实际日志 {len(actual)}")
    for tier, st in by_tier.items():
        print(f"  {tier:<20} total={st['total']} passed={st['passed']}")
    print(f"  总体: passed={summary['passed_count']}/{total} failed={summary['failed_count']} | weather_match={summary['weather_match_count']}/{total} air_match={summary['air_match_count']}/{total} answer_complete={summary['answer_complete_count']}/{total}")
    if missing:
        print("缺少实际日志:", missing)
    print("-" * 96)
    for d in details:
        flag = "✅" if d["passed"] else "❌"
        extras = []
        if d["weather_mismatch"]: extras.append("weather_mismatch:" + ",".join(d["weather_mismatch"]))
        if d["air_mismatch"]: extras.append("air_mismatch:" + ",".join(d["air_mismatch"]))
        if d["answer_missing"]: extras.append("answer_missing:" + ",".join(d["answer_missing"]))
        if not d["parent_tool_ok"]: extras.append("parent_tool_fail")
        if not d["child_permission_ok"]: extras.append("child_permission_fail")
        if not d["schema_ok"]: extras.append("schema_fail")
        if not d["budget_ok"]: extras.append("budget_fail")
        if d["error"]: extras.append("error:" + str(d["error"])[:80])
        print(f"{flag} {d['id']} {d['tier_label']:<8} {d['city']:<4} elapsed={d['elapsed_sec']}s used={d['budget'].get('used')}/{d['budget'].get('limit')} {(' | '.join(extras))}")
    print("\n报告已写入:", args.report)
    return 0 if summary["passed_count"] == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
