"""M7 极简真实天气 chat：真实 qwen4-max + 唯一工具 get_weather_now(真实和风天气) + time.sleep 模拟超时重试。

控制模拟故障的只有一个数字：FAIL_LEFT（初始 2）。
- 前两次调用工具：time.sleep(0.05) 模拟慢请求，然后 raise TimeoutError（不访问天气 API）。
- ToolRetryMiddleware(max_retries=2, tools=["get_weather_now"], retry_on=(TimeoutError,)) 自动重试同一次工具调用；
  第三次 FAIL_LEFT=0 → 真正调用和风天气 API 返回真实天气 → 模型根据真实结果回答。
- 没有数据库/缓存/幂等/checkpointer；FAIL_LEFT 消耗完后，后续新的天气查询直接成功。
- 这里的超时是 time.sleep + raise TimeoutError 模拟的；真实生产应设 HTTP client timeout，让底层抛真实 TimeoutError。

运行：
  cmd /c "run.cmd M7 real_weather_retry_simple.py --demo"   # 自动一次真实请求
  cmd /c "run.cmd M7 real_weather_retry_simple.py"          # 交互聊天，/exit 退出
"""
import json
import sys
import time
from pathlib import Path

from langchain.agents import create_agent
from langchain.agents.middleware import ToolRetryMiddleware
from langchain.chat_models import init_chat_model
from langchain.tools import tool
from langchain_core.messages import HumanMessage

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from common.labconfig import load_config  # noqa: E402
from common.qweather import QWeatherClient, WeatherError  # noqa: E402

SYSTEM_PROMPT = """你是一个简洁的中文天气助手，只有一个工具 get_weather_now(city)。
- 用户询问具体城市当前天气时，必须调用 get_weather_now(city)，不得编造数值。
- 回答引用工具返回的真实天气/观测时间/来源；工具返回 ok=false 或失败时如实说明。"""

FAIL_LEFT = 2            # ← 唯一的故障控制数字：前两次调用模拟超时，之后真实查询
_client = None


class TransientTimeout(TimeoutError):
    """模拟可重试的暂时超时。"""


def get_weather_client() -> QWeatherClient:
    global _client
    if _client is None:
        w = load_config().require_weather()
        _client = QWeatherClient(w.api_key, w.api_host, timeout=w.timeout, trust_env=w.trust_env)
    return _client


@tool
def get_weather_now(city: str) -> str:
    """查询指定城市【当前真实天气实况】（和风天气 API）。city 填中文城市名，如上海、北京、杭州。"""
    global FAIL_LEFT
    if FAIL_LEFT > 0:
        FAIL_LEFT -= 1
        print(f"[天气工具] time.sleep(0.05) 模拟超时 → 抛 TransientTimeout（FAIL_LEFT 剩余: {FAIL_LEFT}）")
        time.sleep(0.05)
        raise TransientTimeout("模拟天气查询请求超时")
    try:
        data = get_weather_client().weather_now(city)
    except WeatherError as exc:
        print(f"[天气工具] 真实 API 返回失败: {exc}")
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
    print(f"[天气工具] 真实和风天气查询成功: {data.get('city')} {data.get('condition')} {data.get('temp_c')}℃")
    return json.dumps({"ok": True, "data": data}, ensure_ascii=False)


def build_agent():
    cfg = load_config()
    model = init_chat_model(
        cfg.llm.model, model_provider="openai", base_url=cfg.llm.base_url,
        api_key=cfg.llm.api_key, timeout=cfg.llm.timeout, temperature=0,
    )
    retry = ToolRetryMiddleware(
        max_retries=2,                    # 初次之外最多再重试 2 次 = 总尝试最多 3 次
        tools=["get_weather_now"],        # 只包天气工具
        retry_on=(TransientTimeout,),     # TimeoutError 子类：只有模拟/真实超时会重试
        on_failure="error",
        initial_delay=0.01, backoff_factor=1.0, max_delay=0.02, jitter=False,
    )
    return create_agent(model=model, tools=[get_weather_now], system_prompt=SYSTEM_PROMPT, middleware=[retry])


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    agent = build_agent()

    if "--demo" in sys.argv:
        q = "请查询上海现在的天气。"
        print("用户>", q)
        result = agent.invoke({"messages": [HumanMessage(content=q)]})
        print("助手>", result["messages"][-1].content)
        return 0

    print("== M7 极简真实天气 retry chat == 输入 /exit 退出")
    while True:
        try:
            text = input("\n你> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见。")
            return 0
        if not text:
            continue
        if text.lower() in ("/exit", "/quit", "exit", "quit", "退出"):
            print("再见。")
            return 0
        try:
            result = agent.invoke({"messages": [HumanMessage(content=text)]})
            print("助手>", result["messages"][-1].content)
        except Exception as exc:
            print(f"[本轮出错] {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
