"""M8 真实天气问答测试执行器：读取 30 条分层测试集，ask 真实 qwen4-max + 真实和风天气预报工具，写实际结果日志。

输入：data/weather_test_cases.jsonl（测试集：省会/地级市/县级市各10条）
输出：output/weather_chat_actual.jsonl（实际结果集：每条含 answer/tool_calls/actual_tool_result/error/elapsed）
工具：get_today_forecast(city) → QWeatherClient.weather_forecast(city, days=3) 的今日条目（真实API）。
运行：cmd /c "run.cmd M8 real_weather_qa_chat.py"
      可加 --limit N 只跑前 N 条（调试）；默认全部。
"""
import argparse
import json
import sys
import time
from pathlib import Path

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain.tools import tool
from langchain_core.messages import HumanMessage, ToolMessage

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from common.labconfig import load_config  # noqa: E402
from common.qweather import QWeatherClient, WeatherError  # noqa: E402

CHAPTER_DIR = Path(__file__).resolve().parents[1]
CASES_PATH = CHAPTER_DIR / "data" / "weather_test_cases.jsonl"
ACTUAL_PATH = CHAPTER_DIR / "output" / "weather_chat_actual.jsonl"

SYSTEM_PROMPT = """你是一个严谨的中文天气预报助手，只有一个工具 get_today_forecast(city)。
用户询问某城市今天的天气预报时，必须先调用 get_today_forecast(city)，不得凭记忆编造数值。
回答必须使用工具返回的 data，按以下字段清晰列出（全部值来自工具，不得自行改动/编造）：
城市、日期、白天天气、夜间天气、最低气温（℃）、最高气温（℃）、降水量（mm）、白天风向、白天风力、数据来源。
如果工具返回 ok=false，如实说明查询失败，不能编造天气数据。"""

_client = None


def get_qweather_client() -> QWeatherClient:
    global _client
    if _client is None:
        w = load_config().require_weather()
        _client = QWeatherClient(w.api_key, w.api_host, timeout=w.timeout, trust_env=w.trust_env)
    return _client


@tool
def get_today_forecast(city: str) -> str:
    """查询指定城市【今天】的真实天气预报（和风天气 3 天预报的第一条今日数据）。city 填中文地名，如北京/苏州/昆山。"""
    try:
        raw = get_qweather_client().weather_forecast(city, days=3)
        first = raw["forecast"][0]
        data = {
            "city": raw.get("city", city),
            "date": first.get("date"),
            "day_condition": first.get("day_condition"),
            "night_condition": first.get("night_condition"),
            "temp_min_c": first.get("temp_min_c"),
            "temp_max_c": first.get("temp_max_c"),
            "precip_mm": first.get("precip_mm"),
            "wind_dir_day": first.get("wind_dir_day"),
            "wind_scale_day": first.get("wind_scale_day"),
            "source": first.get("source", "QWeather /v7/weather/3d"),
        }
        return json.dumps({"ok": True, "data": data}, ensure_ascii=False)
    except WeatherError as exc:
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
    except Exception as exc:  # 网络/解析等异常也如实返回，不编造
        return json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False)


def build_agent():
    cfg = load_config()
    model = init_chat_model(
        cfg.llm.model, model_provider="openai", base_url=cfg.llm.base_url,
        api_key=cfg.llm.api_key, timeout=cfg.llm.timeout, temperature=0,
    )
    return create_agent(model=model, tools=[get_today_forecast], system_prompt=SYSTEM_PROMPT)


def extract_result(messages: list) -> tuple[list[dict], dict | None, str | None, str]:
    """从 agent.invoke 返回 messages 中提取：工具调用列表、工具返回的天气 data、工具错误、最终助手回答。"""
    tool_calls: list[dict] = []
    actual_data = None
    tool_error = None
    answers: list[str] = []
    for m in messages:
        calls = getattr(m, "tool_calls", None) or []
        for c in calls:
            tool_calls.append({"name": c.get("name"), "args": c.get("args"), "id": c.get("id")})
        if isinstance(m, ToolMessage):
            try:
                parsed = json.loads(str(m.content))
            except Exception:
                parsed = {"ok": False, "error": f"非JSON工具返回: {str(m.content)[:200]}"}
            if isinstance(parsed, dict) and parsed.get("ok") is True and isinstance(parsed.get("data"), dict):
                actual_data = parsed["data"]
            elif isinstance(parsed, dict) and parsed.get("ok") is False:
                tool_error = str(parsed.get("error"))
        if m.__class__.__name__ == "AIMessage" and getattr(m, "content", None):
            answers.append(str(m.content))
    answer = answers[-1] if answers else ""
    return tool_calls, actual_data, tool_error, answer


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    if not CASES_PATH.exists():
        print("找不到测试集:", CASES_PATH)
        return 2
    cases = [json.loads(line) for line in CASES_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.limit is not None:
        cases = cases[:args.limit]
    ACTUAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    if ACTUAL_PATH.exists():
        ACTUAL_PATH.unlink()

    agent = build_agent()
    print(f"== M8 真实天气问答测试：{len(cases)} 条用例；实际结果写入 {ACTUAL_PATH.name} ==")
    with ACTUAL_PATH.open("a", encoding="utf-8") as fh:
        for case in cases:
            t0 = time.perf_counter()
            record = {
                "id": case["id"], "tier": case.get("tier"), "tier_label": case.get("tier_label"),
                "city": case["city"], "question": case["question"],
                "run_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            }
            try:
                result = agent.invoke({"messages": [HumanMessage(content=case["question"])]})
                tool_calls, actual_data, tool_error, answer = extract_result(result.get("messages", []))
                record.update({
                    "assistant_answer": answer,
                    "tool_calls": tool_calls,
                    "actual_tool_result": actual_data,
                    "tool_error": tool_error,
                    "error": None if actual_data is not None else (tool_error or "no tool result"),
                    "elapsed_sec": round(time.perf_counter() - t0, 3),
                })
            except Exception as exc:
                record.update({
                    "assistant_answer": "", "tool_calls": [], "actual_tool_result": None,
                    "tool_error": f"{type(exc).__name__}: {exc}", "error": f"{type(exc).__name__}: {exc}",
                    "elapsed_sec": round(time.perf_counter() - t0, 3),
                })
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            fh.flush()
            status = "OK" if record.get("actual_tool_result") and record.get("assistant_answer") else "FAIL"
            print(f"{case['id']} {case.get('tier_label','')} {case['city']} {status} {record['elapsed_sec']}s error={record.get('error')}")
    print("完成，实际结果记录数:", len(cases), "| 文件:", ACTUAL_PATH)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
