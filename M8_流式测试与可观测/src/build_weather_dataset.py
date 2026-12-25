"""M8 测试集/期望结果集生成器（可复现）。

调用真实和风天气 `QWeatherClient.weather_forecast(city, days=3)` 的今日条目（forecast[0]），生成：
  data/weather_test_cases.jsonl       30 条测试集（省会/直辖市、地级市、县级市各 10）
  data/weather_expected_results.jsonl 30 条期望结果集（真实快照 + snapshot_at）
运行：cmd /c "run.cmd M8 build_weather_dataset.py"
注意：会覆盖现有 data 文件并消耗 30 次真实天气预报查询；若已有实际日志与旧期望匹配，请不要随意重跑（或重新跑 chat 后再 analyze）。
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
from common.qweather import QWeatherClient, WeatherError  # noqa: E402

CHAPTER_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = CHAPTER_DIR / "data"

TIERS = {
    "provincial_capital": ["北京", "上海", "广州", "成都", "杭州", "武汉", "西安", "南京", "沈阳", "昆明"],
    "prefecture_city": ["苏州", "无锡", "佛山", "东莞", "青岛", "大连", "厦门", "宁波", "温州", "桂林"],
    "county_city": ["昆山", "义乌", "晋江", "慈溪", "常熟", "江阴", "瑞安", "乐清", "南安", "宁乡"],
}
TIER_LABELS = {"provincial_capital": "省会/直辖市", "prefecture_city": "地级市", "county_city": "县级市/县"}

QUESTION_TEMPLATE = (
    "请查询{city}今天的天气预报，并严格按以下字段简要回答："
    "日期、白天天气、夜间天气、最低气温、最高气温、降水量、白天风向、白天风力、数据来源。"
    "所有数值必须来自工具返回，不得编造。"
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
            cid = f"TC{n:02d}"
            cases.append({"id": cid, "tier": tier, "tier_label": TIER_LABELS[tier], "city": city,
                          "question": QUESTION_TEMPLATE.format(city=city)})
            try:
                raw = client.weather_forecast(city, days=3)
                first = raw["forecast"][0]
                data = {
                    "city": raw.get("city", city), "date": first.get("date"),
                    "day_condition": first.get("day_condition"), "night_condition": first.get("night_condition"),
                    "temp_min_c": first.get("temp_min_c"), "temp_max_c": first.get("temp_max_c"),
                    "precip_mm": first.get("precip_mm"), "wind_dir_day": first.get("wind_dir_day"),
                    "wind_scale_day": first.get("wind_scale_day"), "source": first.get("source", "QWeather /v7/weather/3d"),
                }
                expected.append({"id": cid, "tier": tier, "tier_label": TIER_LABELS[tier], "city": city,
                                 "snapshot_at": datetime.now().astimezone().isoformat(timespec="seconds"), "expected": data})
                print(f"{cid} {TIER_LABELS[tier]} {city} OK {data['city']} {data['date']} {data['day_condition']}/{data['night_condition']} {data['temp_min_c']}~{data['temp_max_c']}℃")
            except (WeatherError, Exception) as exc:
                failed.append({"id": cid, "city": city, "error": f"{type(exc).__name__}: {exc}"})
                print(f"{cid} {city} ERROR {type(exc).__name__}: {exc}")
            time.sleep(0.03)

    if failed:
        print(f"有 {len(failed)} 个城市查询失败，未写入 data 文件；失败列表：", failed)
        return 1
    counts = {tier: sum(1 for c in cases if c["tier"] == tier) for tier in TIERS}
    if len(cases) != 30 or any(v != 10 for v in counts.values()):
        print("用例数量校验失败（应 30 条且三档各 10）：", counts)
        return 1
    (DATA_DIR / "weather_test_cases.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in cases) + "\n", encoding="utf-8")
    (DATA_DIR / "weather_expected_results.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in expected) + "\n", encoding="utf-8")
    print(f"写入 {len(cases)} 条测试集 / {len(expected)} 条期望集到 {DATA_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
