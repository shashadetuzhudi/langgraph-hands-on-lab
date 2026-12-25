"""M7 实验 1：RetryPolicy —— 暂时错误重试成功；永久错误不反复重试。

不稳定天气工具模拟：前两次抛 TransientError（503/网络抖动），第三次成功；
节点设 RetryPolicy(max_attempts=3, retry_on=TransientError, 极短 backoff 便于演示)。
另一图节点总是抛 PermanentError（参数非法/无权限）：不在 retry_on 范围内 → 只调用 1 次、异常直接抛出。

运行：cmd /c "run.cmd M7 exp1_retry_transient_permanent.py"
"""
import sys
import time
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy


class TransientError(Exception):
    """可重试的暂时错误：503、超时、网络抖动等。"""


class PermanentError(Exception):
    """不可重试的永久错误：参数非法、401/403 无权限等。"""


class WeatherState(TypedDict, total=False):
    city: str
    weather: str
    attempts_seen: int


def build_unstable_graph():
    call_log: list[str] = []

    def fetch_weather(state: WeatherState) -> dict:
        attempt = len(call_log) + 1
        call_log.append(f"attempt#{attempt}")
        if attempt <= 2:
            raise TransientError(f"模拟 503 服务暂时不可用（第 {attempt} 次）")
        return {"weather": "晴，20℃（第三次尝试成功）", "attempts_seen": attempt}

    builder = StateGraph(WeatherState)
    builder.add_node(
        "fetch_weather",
        fetch_weather,
        retry_policy=RetryPolicy(
            max_attempts=3, initial_interval=0.01, backoff_factor=1.0, max_interval=0.05,
            jitter=False, retry_on=TransientError,
        ),
    )
    builder.add_edge(START, "fetch_weather")
    builder.add_edge("fetch_weather", END)
    return builder.compile(), call_log


def build_permanent_graph():
    call_log: list[str] = []

    def bad_params(state: WeatherState) -> dict:
        attempt = len(call_log) + 1
        call_log.append(f"attempt#{attempt}")
        raise PermanentError("模拟 401 无权限 / 参数非法（不可重试）")

    builder = StateGraph(WeatherState)
    builder.add_node(
        "bad_params",
        bad_params,
        retry_policy=RetryPolicy(
            max_attempts=3, initial_interval=0.01, backoff_factor=1.0, max_interval=0.05,
            jitter=False, retry_on=TransientError,
        ),
    )
    builder.add_edge(START, "bad_params")
    builder.add_edge("bad_params", END)
    return builder.compile(), call_log


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    print("=" * 78)
    print("【1) 可重试错误：前两次 TransientError，第三次成功；RetryPolicy(max_attempts=3)】")
    graph1, log1 = build_unstable_graph()
    t0 = time.perf_counter()
    result = graph1.invoke({"city": "上海"})
    elapsed = time.perf_counter() - t0
    print("节点调用轨迹:", log1, "| 调用次数:", len(log1))
    print("最终 State:", result)
    print("耗时约:", f"{elapsed:.3f}s")
    ok1 = len(log1) == 3 and "第三次尝试成功" in result.get("weather", "") and result.get("attempts_seen") == 3

    print("\n" + "=" * 78)
    print("【2) 永久错误：PermanentError 不在 retry_on=TransientError 内 → 不重试】")
    graph2, log2 = build_permanent_graph()
    caught = None
    try:
        graph2.invoke({"city": "上海"})
    except PermanentError as exc:
        caught = exc
    print("节点调用轨迹:", log2, "| 调用次数:", len(log2))
    print("捕获异常:", type(caught).__name__ if caught else None, "|", caught)
    ok2 = caught is not None and len(log2) == 1

    print("\n检查：可重试错误 3 次尝试后成功 =", "✅" if ok1 else "❌",
          "| 永久错误仅尝试 1 次不重试 =", "✅" if ok2 else "❌")
    return 0 if (ok1 and ok2) else 1


if __name__ == "__main__":
    raise SystemExit(main())
