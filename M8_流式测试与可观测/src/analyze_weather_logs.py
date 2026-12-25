"""M8 测试验证：读取测试集/期望结果集/chat实际日志，逐条对比实际工具结果 + 答案字段覆盖，输出报告。

输入：
  data/weather_test_cases.jsonl      测试集（30条：省会/地级市/县级市各10）
  data/weather_expected_results.jsonl 期望结果集（真实和风预报快照；生成时点的 ground truth）
  output/weather_chat_actual.jsonl    chat测试日志（实际结果集：assistant_answer/tool_calls/actual_tool_result/error）
输出：
  output/weather_eval_report.json     对比报告（逐条 mismatch_fields/answer_missing/passed）
运行：cmd /c "run.cmd M8 analyze_weather_logs.py"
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


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def norm(text: str) -> str:
    s = str(text)
    s = s.replace(" ", "").replace("\u00a0", "").replace("\n", "")
    s = s.replace("°C", "℃").replace("°c", "℃").replace("º", "°").replace("～", "-").replace("—", "-").replace("–", "-")
    return s


def answer_checks(answer: str, data: dict) -> dict:
    a = norm(answer)
    lower = a.lower()
    mn, mx, pr = data.get("temp_min_c"), data.get("temp_max_c"), data.get("precip_mm")
    checks = {
        "city": str(data.get("city", "")) in a,
        "date": str(data.get("date", "")) in a,
        "day_condition": str(data.get("day_condition", "")) in a,
        "night_condition": str(data.get("night_condition", "")) in a,
        "temp_min_c": f"{mn}℃" in a,
        "temp_max_c": f"{mx}℃" in a,
        "precip_mm": any(x in lower for x in (f"{pr}mm", f"{pr}毫米")),
        "wind_dir_day": str(data.get("wind_dir_day", "")) in a,
        "wind_scale_day": str(data.get("wind_scale_day", "")) in a,
        "source": ("和风" in a) or ("qweather" in lower),
    }
    return checks


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default=str(DATA_DIR / "weather_test_cases.jsonl"))
    parser.add_argument("--expected", default=str(DATA_DIR / "weather_expected_results.jsonl"))
    parser.add_argument("--actual", default=str(OUT_DIR / "weather_chat_actual.jsonl"))
    parser.add_argument("--report", default=str(OUT_DIR / "weather_eval_report.json"))
    args = parser.parse_args()

    cases = read_jsonl(Path(args.cases))
    expected = {x["id"]: x for x in read_jsonl(Path(args.expected))}
    actual = {x["id"]: x for x in read_jsonl(Path(args.actual))}
    missing_actual = [c["id"] for c in cases if c["id"] not in actual]
    details = []
    by_tier = defaultdict(lambda: {"total": 0, "tool_match": 0, "answer_complete": 0, "passed": 0})
    for case in cases:
        cid = case["id"]
        tier = case.get("tier", "unknown")
        by_tier[tier]["total"] += 1
        exp = expected.get(cid, {}).get("expected", {})
        act = actual.get(cid, {})
        actual_data = act.get("actual_tool_result") or {}
        answer = act.get("assistant_answer") or ""

        mismatch_fields = []
        for f in WEATHER_FIELDS:
            if f not in exp or actual_data.get(f) != exp.get(f):
                mismatch_fields.append(f)
        checks = answer_checks(answer, actual_data) if actual_data else {k: False for k in ("city", "date", "day_condition", "night_condition", "temp_min_c", "temp_max_c", "precip_mm", "wind_dir_day", "wind_scale_day", "source")}
        answer_missing = [k for k, ok in checks.items() if not ok]
        tool_match = bool(actual_data) and not mismatch_fields
        answer_ok = bool(actual_data) and not answer_missing
        passed = tool_match and answer_ok and not act.get("error")
        if tool_match:
            by_tier[tier]["tool_match"] += 1
        if answer_ok:
            by_tier[tier]["answer_complete"] += 1
        if passed:
            by_tier[tier]["passed"] += 1
        details.append({
            "id": cid, "tier": tier, "tier_label": case.get("tier_label"), "city": case.get("city"),
            "tool_calls": act.get("tool_calls", []), "tool_match_expected": tool_match,
            "mismatch_fields": mismatch_fields, "expected": exp, "actual_tool_result": actual_data,
            "answer_checks": checks, "answer_missing": answer_missing, "answer_complete": answer_ok,
            "passed": passed, "error": act.get("error"), "elapsed_sec": act.get("elapsed_sec"),
            "assistant_answer": answer,
        })

    total = len(cases)
    summary = {
        "total_cases": total,
        "actual_records": len(actual),
        "missing_actual": missing_actual,
        "tool_match_count": sum(1 for d in details if d["tool_match_expected"]),
        "answer_complete_count": sum(1 for d in details if d["answer_complete"]),
        "passed_count": sum(1 for d in details if d["passed"]),
        "failed_count": sum(1 for d in details if not d["passed"]),
        "by_tier": dict(by_tier),
    }
    report = {"summary": summary, "details": details}
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=" * 96)
    print(f"测试集 {total} 条 | 期望 {len(expected)} 条 | 实际日志 {len(actual)} 条")
    for tier, st in by_tier.items():
        print(f"  {tier:<20} total={st['total']:>2} tool_match={st['tool_match']:>2} answer_complete={st['answer_complete']:>2} passed={st['passed']:>2}")
    print(f"  总体: tool_match={summary['tool_match_count']}/{total} | answer_complete={summary['answer_complete_count']}/{total} | passed={summary['passed_count']}/{total} | failed={summary['failed_count']}")
    if missing_actual:
        print("缺少实际日志的用例:", missing_actual)
    print("-" * 96)
    for d in details:
        flag = "✅" if d["passed"] else "❌"
        extra = []
        if d["mismatch_fields"]:
            extra.append("expected≠actual:" + ",".join(d["mismatch_fields"]))
        if d["answer_missing"]:
            extra.append("answer_missing:" + ",".join(d["answer_missing"]))
        if d["error"]:
            extra.append("error:" + str(d["error"])[:80])
        print(f"{flag} {d['id']} {d['tier_label']:<8} {d['city']:<4} tool_call={len(d['tool_calls'])} {(' | '.join(extra))}")
    print("\n报告已写入:", args.report)
    return 0 if summary["passed_count"] == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
