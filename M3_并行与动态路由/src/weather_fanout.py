"""M3 主实验：用 Send 做动态 fan-out（多城市并行取数）+ reducer 汇总。

流程（全部纯函数、离线、无模型）：

    START
      → normalize_cities   规范化城市名（去空格/别名/去重），错误进入 errors（追加）
      → [条件边 dispatch_to_workers]  为每个城市返回一个 Send("fetch_city", {"city": 城市})
             ├─ fetch_city（实例 1，payload={"city": 城市1}）─┐
             ├─ fetch_city（实例 2，payload={"city": 城市2}）─┤  同一个 super-step 并行
             └─ ...                                         ┘  各自返回 results / errors
      → aggregate_results  【fan-in】等所有 worker 完成、reducer 合并后只运行一次
             ├─ 成功：results 追加一条 {"city", "ok": True, "weather"}
             ├─ 失败：只往 errors 追加说明，不写 results（不污染主数据）
      → END

关键点：
  1. 分支数量由输入城市列表动态决定；每个分支拿到自己的 payload（只含自己的 city），
     而不是整个父 State。
  2. 父 State 的 results / errors 用 operator.add 追加合并，多个 worker 写同一字段不冲突。
  3. worker 的输入 schema（CityTask）与父图 State（CityWeatherState）不同是正常的：
     Send 的第二个参数就是该 worker 这一次的输入。
  4. 所有 fetch_city 实例属于同一个 super-step；aggregate_results 在它们全部完成后才运行一次。
  5. 全程本地假数据；"故障城"故意抛错用于验证失败分支隔离；"拉萨"故意不在表中用于验证未知城市。
"""

import copy
import operator
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

# ============================================================================
# 1. 本地假数据与故意设计的故障
# ============================================================================

CITY_WEATHER: dict[str, dict[str, Any]] = {
    "北京": {"condition": "晴", "temp_c": 22, "aqi": 45, "wind_kmh": 9},
    "上海": {"condition": "多云", "temp_c": 20, "aqi": 55, "wind_kmh": 11},
    "成都": {"condition": "阴", "temp_c": 21, "aqi": 165, "wind_kmh": 4},
    "广州": {"condition": "晴", "temp_c": 33, "aqi": 55, "wind_kmh": 7},
    "哈尔滨": {"condition": "晴", "temp_c": 8, "aqi": 50, "wind_kmh": 10},
}

FAIL_CITY = "故障城"   # 刻意模拟“天气源临时故障”：抛 CityDataError
# “拉萨”刻意不在 CITY_WEATHER 中：查表会抛 LookupError

CITY_ALIASES: dict[str, str] = {
    "beijing": "北京",
    "shanghai": "上海",
    "chengdu": "成都",
    "guangzhou": "广州",
    "harbin": "哈尔滨",
}


class CityDataError(RuntimeError):
    """模拟下游数据源故障（可恢复性/重试策略是 M7 的内容，本章只做隔离）。"""


def lookup_city(city: str) -> dict[str, Any]:
    """纯查表：故障城抛 CityDataError；未知城市抛 LookupError；成功返回拷贝。"""
    if city == FAIL_CITY:
        raise CityDataError("模拟天气源临时故障（故意设计的失败分支）")
    record = CITY_WEATHER.get(city)
    if record is None:
        raise LookupError(f"没有「{city}」的模拟天气数据")
    return copy.deepcopy(record)


# ============================================================================
# 2. State 与 worker 输入 schema
# ============================================================================

class CityWeatherState(TypedDict, total=False):
    """父图（主流程）共享状态。"""

    request: str                                     # 原始请求文本，全程只读
    cities: list[str]                                # 规范化后的城市列表；normalize 覆盖写入
    # ↓ 两个追加 reducer：多个并行 worker 都往这两个列表里写，不会冲突或互相覆盖
    results: Annotated[list[dict[str, Any]], operator.add]  # 只放成功记录
    errors: Annotated[list[str], operator.add]       # 只放失败/错误说明
    weather_by_city: dict[str, dict[str, Any]]       # fan-in 后的主数据：按请求顺序整理；aggregate 覆盖写入
    status: str                                      # complete / partial / failed
    summary: str                                     # 汇总文字报告


class CityTask(TypedDict):
    """单个 fetch_city worker 的输入 schema：只包含自己这一路需要的 payload。"""

    city: str


# ============================================================================
# 3. 节点（普通 Python 纯函数）
# ============================================================================

def normalize_cities(state: CityWeatherState) -> dict[str, Any]:
    """节点 1：清洗输入城市名，空名称/非字符串写入 errors；输出规范化后的 cities。"""
    raw_cities = state.get("cities") or []
    cities: list[str] = []
    seen: set[str] = set()
    errors: list[str] = []

    for index, raw in enumerate(raw_cities, start=1):
        if not isinstance(raw, str):
            errors.append(f"忽略第 {index} 个城市：不是字符串")
            continue
        name = raw.strip()
        if not name:
            errors.append(f"忽略第 {index} 个城市：名称为空")
            continue
        city = CITY_ALIASES.get(name.lower(), name)
        if city in seen:
            continue
        seen.add(city)
        cities.append(city)

    if not raw_cities:
        errors.append("没有提供候选城市")

    return {"cities": cities, "errors": errors}


def dispatch_to_workers(state: CityWeatherState) -> list[Send]:
    """条件边函数（不是节点）：动态 fan-out。

    对每个城市返回一个独立的 Send：
      - 第一个参数 "fetch_city" 是目标节点名；
      - 第二个参数 {"city": city} 是该 worker 这一次的私有输入 payload。
    返回几个 Send，框架就在同一个 super-step 启动几个 fetch_city 实例。
    """
    return [Send("fetch_city", {"city": city}) for city in (state.get("cities") or [])]


def fetch_city(task: CityTask) -> dict[str, Any]:
    """并行 worker 节点：输入只有自己这一路的 {"city": ...}；输出写回父图 State。

    - 成功：只返回 {"results": [一条成功记录]}，由父图 results 的 reducer 追加。
    - 失败：捕获预期内的数据源异常，只返回 {"errors": ["城市: 原因"]}，
      **不向 results 写任何东西** —— 失败分支不会污染主数据。
    """
    city = task["city"]
    try:
        weather = lookup_city(city)
    except (CityDataError, LookupError) as exc:
        return {"errors": [f"{city}: {exc}"]}

    return {
        "results": [
            {"city": city, "ok": True, "weather": weather, "source": "fake_weather_v1"}
        ]
    }


def aggregate_results(state: CityWeatherState) -> dict[str, Any]:
    """fan-in 节点：所有 worker 完成后只运行一次，把累积的 results/errors 整理成主数据。"""
    requested = state.get("cities") or []
    results = state.get("results") or []
    errors = state.get("errors") or []

    # 只信任 ok=True 的成功记录；按请求城市顺序输出（不依赖并行完成顺序）
    by_city: dict[str, dict[str, Any]] = {}
    for item in results:
        if item.get("ok") is True:
            by_city[item["city"]] = item["weather"]
    ordered = {city: by_city[city] for city in requested if city in by_city}

    if requested and len(ordered) == len(requested) and not errors:
        status = "complete"
    elif ordered:
        status = "partial"
    else:
        status = "failed"

    lines: list[str] = [
        "【并行天气采集汇总】",
        f"原始请求：{state.get('request', '（未提供）')}",
        f"请求城市：{'、'.join(requested) if requested else '（无）'}",
        f"成功城市（{len(ordered)}/{len(requested)}）：{'、'.join(ordered.keys()) or '无'}",
    ]
    if ordered:
        lines.append("主数据 weather_by_city（逐城）：")
        for city, weather in ordered.items():
            lines.append(
                f"- {city}：{weather['condition']}，{weather['temp_c']}℃，"
                f"AQI {weather['aqi']}，风速 {weather['wind_kmh']} km/h"
            )
    if errors:
        lines.append("失败/错误记录（只进 errors，不进入主数据）：" + "；".join(sorted(errors)))
    lines.append(f"整体状态：{status}")

    return {"weather_by_city": ordered, "status": status, "summary": "\n".join(lines)}


# ============================================================================
# 4. 拼图并编译
# ============================================================================

def build_weather_graph():
    """构建动态 fan-out / fan-in 图。节点数量固定，但 worker 实例数由输入决定。"""
    builder = StateGraph(CityWeatherState)

    builder.add_node("normalize_cities", normalize_cities)
    builder.add_node("fetch_city", fetch_city)            # 动态实例化的并行 worker 节点
    builder.add_node("aggregate_results", aggregate_results)

    builder.add_edge(START, "normalize_cities")

    # 条件边：normalize_cities 完成后调用 dispatch_to_workers，返回 list[Send]
    # 第三个参数声明允许的目标节点（用于校验/可视化）
    builder.add_conditional_edges(
        "normalize_cities",
        dispatch_to_workers,
        ["fetch_city"],
    )

    # fan-in：所有并行 fetch_city 完成后，aggregate_results 只被调用一次
    builder.add_edge("fetch_city", "aggregate_results")
    builder.add_edge("aggregate_results", END)

    return builder.compile()


def run_weather(cities: list[str], request: str = "查询这些城市今天的天气") -> CityWeatherState:
    """便捷入口：跑一次动态并行图，返回最终 State。"""
    graph = build_weather_graph()
    return graph.invoke({"request": request, "cities": list(cities)})
