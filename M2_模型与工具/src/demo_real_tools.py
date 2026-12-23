"""M2 真实天气工具直连演示（不经过 LLM）：确认和风天气 API 与本项目工具包装可用。

运行：在项目根目录执行  cmd /c "run.cmd M2 demo_real_tools.py"
"""
import json
import sys

from weather_tools import WEATHER_TOOLS, get_air_quality, get_weather_forecast, get_weather_now


def show(title: str, raw: str) -> None:
    print(f"\n== {title} ==")
    data = json.loads(raw)
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    print("已注册真实工具（模型只看到这些 Schema）:")
    for tool in WEATHER_TOOLS:
        print(f"  - {tool.name}: 参数 {list(tool.args_schema.model_fields.keys())}")

    show("get_weather_now('北京')", get_weather_now.invoke({"city": "北京"}))
    show("get_weather_forecast('广州', days=3)", get_weather_forecast.invoke({"city": "广州", "days": 3}))
    show("get_air_quality('上海')", get_air_quality.invoke({"city": "上海"}))

    # 可预期失败：工具不抛异常，返回 ok=false + 中文原因，模型可以如实转告用户
    show("错误演示：get_weather_forecast('北京', days=5)", get_weather_forecast.invoke({"city": "北京", "days": 5}))
    show("错误演示：get_weather_now('')", get_weather_now.invoke({"city": ""}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
