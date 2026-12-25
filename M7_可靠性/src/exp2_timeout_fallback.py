"""M7 实验 2：节点 timeout + error_handler 降级（异步节点；本机 LangGraph 1.3.6 的 timeout 只支持异步节点）。

slow_weather 节点 await 0.2s，但 timeout=0.05s → 触发 NodeTimeoutError；
节点级 error_handler(state, error: NodeError) 捕获后返回降级结果，而不是让整个调用无限等待/直接崩。
（sync 节点不能被 in-process timeout 安全取消，官方文档明确 timeout 仅 async。）

运行：cmd /c "run.cmd M7 exp2_timeout_fallback.py"
"""
import asyncio
import sys
import time
from typing import TypedDict

from langgraph.errors import NodeError
from langgraph.graph import END, START, StateGraph


class WeatherState(TypedDict, total=False):
    city: str
    status: str
    weather: str
    error_type: str


async def slow_weather(state: WeatherState) -> dict:
    await asyncio.sleep(0.2)          # 模拟慢请求（超时 0.05s 会打断它）
    return {"status": "ok", "weather": "late result"}


def timeout_fallback(state: WeatherState, error: NodeError) -> dict:
    inner = getattr(error, "error", None)
    inner_type = type(inner).__name__ if inner is not None else type(error).__name__
    return {
        "status": "degraded",
        "weather": "降级：天气服务超时，暂用缓存/稍后重试提示",
        "error_type": inner_type,
    }


async def main_async() -> tuple[dict, float]:
    builder = StateGraph(WeatherState)
    builder.add_node("slow_weather", slow_weather, timeout=0.05, error_handler=timeout_fallback)
    builder.add_edge(START, "slow_weather")
    builder.add_edge("slow_weather", END)
    graph = builder.compile()
    t0 = time.perf_counter()
    result = await graph.ainvoke({"city": "上海"})
    return result, time.perf_counter() - t0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print("=" * 78)
    print("异步 slow_weather: sleep 0.2s；timeout=0.05s；error_handler 降级")
    result, elapsed = asyncio.run(main_async())
    print("最终 State:", result)
    print("耗时约:", f"{elapsed:.3f}s（明显小于 0.2s，超时生效）")
    ok = (
        result.get("status") == "degraded"
        and "降级" in result.get("weather", "")
        and result.get("error_type") == "NodeTimeoutError"
        and elapsed < 0.18
    )
    print("检查：慢请求被 timeout 截断、error_handler 降级返回 =", "✅" if ok else "❌")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
