"""M9 阶段2：生成 9 条分层真实测试集 + 天气/空气质量期望快照（真实和风 API）。

测试集：data/air_quality_cases.jsonl（三档各3：省会/地级/县级）
期望集：data/air_quality_expected.jsonl（真实 weather_forecast(days=3) 今日条目 + air_quality 当前快照）
运行：cmd /c "run.cmd M9 build_air_quality_dataset.py"
注意：会覆盖 data 文件并消耗 9 次天气预报 + 9 次空气质量查询；生成后应紧接 real_parent_child_agent.py + analyze_parent_child_logs.py。
"""
import json
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from common.labconfig import load_config  # noqa: E402
from common.qweather import QWeatherClient  # noqa: E402

CHAPTER_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = CHAPTER_DIR / "data"

TIERS = {
    "provincial_capital": ["北京", "上海", "昆明"],
    "prefecture_city": ["苏州", "青岛", "桂林"],
    "county_city": ["昆山", "义乌", "晋江"],
}
TIER_LABELS = {"provincial_capital": "省会/直辖市", "prefecture_city": "地级市", "county_city": "县级市/县"}
WEATHER_FIELDS = ["city", "date", "day_condition", "night_condition", "temp_min_c", "temp_max_c", "precip_mm", "wind_dir_day", "wind_scale_day", "source"]
AIR_FIELDS = ["city", "aqi", "category", "primary_pollutant", "index_code", "index_name", "source"]

QUESTION_TEMPLATE = (
    "请先查询{city}今天的天气预报，再让空气质量子Agent查询{city}当前空气质量，"
    "综合判断今天是否适合户外活动，并列出天气（白天/夜间天气、最低/最高气温、降水、白天风向风力）"
    "和空气质量（AQI、等级、首要污染物）数据。所有数值必须来自工具返回，不得编造。"
)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    w = load_config().require_weather()
    client = QWeatherClient(w.api_key, w.api_host, timeout=w.timeout, trust_env=w.trust_env)
    cases, expected, failed = [], [], []
    n = 0
    for tier, cities in TIERS.items():
        for city in cities:
            n += 1
            cid = f"AC{n:02d}"
            cases.append({"id": cid, "tier": tier, "tier_label": TIER_LABELS[tier], "city": city, "question": QUESTION_TEMPLATE.format(city=city)})
            try:
                raw_w = client.weather_forecast(city, days=3)
                f = raw_w["forecast"][0]
                wdata = {"city": raw_w.get("city", city), "date": f.get("date"), "day_condition": f.get("day_condition"), "night_condition": f.get("night_condition"), "temp_min_c": f.get("temp_min_c"), "temp_max_c": f.get("temp_max_c"), "precip_mm": f.get("precip_mm"), "wind_dir_day": f.get("wind_dir_day"), "wind_scale_day": f.get("wind_scale_day"), "source": f.get("source")}
                raw_a = client.air_quality(city)
                adata = {"city": raw_a.get("city", city), "aqi": raw_a.get("aqi"), "category": raw_a.get("category"), "primary_pollutant": raw_a.get("primary_pollutant"), "index_code": raw_a.get("index_code"), "index_name": raw_a.get("index_name"), "source": raw_a.get("source")}
                expected.append({"id": cid, "tier": tier, "tier_label": TIER_LABELS[tier], "city": city, "snapshot_at": datetime.now().astimezone().isoformat(timespec="seconds"), "expected_weather": wdata, "expected_air": adata})
                print(f"{cid} {TIER_LABELS[tier]} {city} OK W={wdata['day_condition']}/{wdata['night_condition']} {wdata['temp_min_c']}~{wdata['temp_max_c']}℃ | AIR AQI={adata['aqi']} {adata['category']} {adata['primary_pollutant']}")
            except Exception as exc:
                failed.append({"id": cid, "city": city, "error": f"{type(exc).__name__}: {exc}"})
                print(f"{cid} {city} ERROR {type(exc).__name__}: {exc}")
            time.sleep(0.05)
    if failed:
        print("查询失败，不写 data:", failed)
        return 1
    counts = {tier: sum(1 for c in cases if c["tier"] == tier) for tier in TIERS}
    if len(cases) != 9 or any(v != 3 for v in counts.values()):
        print("数量校验失败（应9条且三档各3）:", counts)
        return 1
    (DATA_DIR / "air_quality_cases.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in cases) + "\n", encoding="utf-8")
    (DATA_DIR / "air_quality_expected.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in expected) + "\n", encoding="utf-8")
    print(f"写入 {len(cases)} 条测试集 / {len(expected)} 条期望集到 {DATA_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
