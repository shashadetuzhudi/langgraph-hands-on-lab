"""M1 主实验：候选城市跑步判断流水线（纯函数版，不调用任何 LLM）。

业务流程（全部确定性，可离线重复运行）：

    START
      → normalize_cities   规范化城市名：去空格、别名映射、去重；空名称记入 errors
      → fetch_weather      查本地假天气数据；查不到的城市记入 errors
      → judge_running      按固定阈值逐城判断是否适合户外跑步；无数据记入 errors
      → route_advice       【条件分支】至少一个城市适合 → 户外建议；否则 → 室内建议
      ├─ outdoor_advice    → END   生成"可以安排户外跑步"的总结
      └─ indoor_advice     → END   生成"改为室内训练"的总结

关键教学点：
  1. RunState 是贯穿所有节点的数据契约；节点只返回"要改的字段"（部分更新）。
  2. errors 用了 reducer operator.add：不同节点各自追加错误，不会互相覆盖。
     cities / weather_by_city / judgments / summary 没有 reducer：新值覆盖旧值。
  3. route_advice 是纯函数，只看 judgments；它只在 judge_running 之后被调用。
  4. 所有天气数据都是本地模拟数据，只用于学习，不是真实天气。

本章代码不依赖模型、不读 config.toml、不访问网络。
"""

import operator
from typing import Annotated, Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

# ============================================================================
# 1. 规则阈值（想改规则就改这里）
# ============================================================================

TEMP_MIN_C = 10.0      # 最低可接受气温（℃）
TEMP_MAX_C = 28.0      # 最高可接受气温（℃）
AQI_MAX = 100          # 最高可接受空气质量指数
WIND_MAX_KMH = 20.0    # 最大可接受风速（km/h）
BAD_CONDITIONS = frozenset({"小雨", "中雨", "大雨", "暴雨", "雷阵雨", "雪", "雾"})

# ============================================================================
# 2. 本地假数据（可重复、可预测；不是真实天气）
# ============================================================================

FAKE_WEATHER: dict[str, dict[str, Any]] = {
    "北京": {"condition": "晴", "temp_c": 22, "aqi": 45, "wind_kmh": 9},
    "上海": {"condition": "小雨", "temp_c": 19, "aqi": 38, "wind_kmh": 12},
    "成都": {"condition": "阴", "temp_c": 21, "aqi": 165, "wind_kmh": 4},
    "石家庄": {"condition": "晴", "temp_c": 26, "aqi": 190, "wind_kmh": 8},
    "哈尔滨": {"condition": "晴", "temp_c": 8, "aqi": 50, "wind_kmh": 10},
    "广州": {"condition": "晴", "temp_c": 33, "aqi": 55, "wind_kmh": 7},
    "西安": {"condition": "多云", "temp_c": 24, "aqi": 120, "wind_kmh": 6},
    "杭州": {"condition": "多云", "temp_c": 20, "aqi": 70, "wind_kmh": 25},
}

# 常见英文/拼音别名 → 标准中文城市名；"拉萨"故意不在假数据里，用来演示缺失分支
CITY_ALIASES: dict[str, str] = {
    "beijing": "北京",
    "shanghai": "上海",
    "chengdu": "成都",
    "shijiazhuang": "石家庄",
    "harbin": "哈尔滨",
    "guangzhou": "广州",
    "xian": "西安",
    "xi'an": "西安",
    "hangzhou": "杭州",
}


# ============================================================================
# 3. State 定义（数据契约）
# ============================================================================

class RunState(TypedDict, total=False):
    """跑步判断流水线的共享状态。

    total=False 表示初始输入不必提供全部字段（节点运行时用 .get 兜底）。
    """

    request: str                                   # 原始用户请求文本，全程只读
    cities: list[str]                              # 规范化后的候选城市；normalize 节点覆盖写入
    weather_by_city: dict[str, dict[str, Any]]     # 城市 → 天气数据；fetch 节点覆盖写入
    judgments: dict[str, dict[str, Any]]           # 城市 → 判断结果；judge 节点覆盖写入
    # ↓ 唯一带 reducer 的字段：每个节点返回的 errors 列表会“追加”到已有列表尾部
    errors: Annotated[list[str], operator.add]
    summary: str                                   # 最终文字建议，由两个 advice 节点之一写入
    advice_kind: str                               # "outdoor" 或 "indoor"


# ============================================================================
# 4. 纯函数节点：每个函数只读 state、返回“部分更新”的 dict
# ============================================================================

def normalize_cities(state: RunState) -> dict[str, Any]:
    """节点 1：规范化城市名（去空格、别名映射、去重），空名称记入 errors。"""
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

    # 只返回 cities 和 errors：request 等其它字段不归本节点管
    return {"cities": cities, "errors": errors}


def fetch_weather(state: RunState) -> dict[str, Any]:
    """节点 2：从本地假数据表查天气；查不到的城市不编造数据，记入 errors。"""
    weather_by_city: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    for city in state.get("cities") or []:
        record = FAKE_WEATHER.get(city)
        if record is None:
            errors.append(f"未找到「{city}」的模拟天气数据")
            continue
        weather_by_city[city] = dict(record)  # 拷贝一份，避免下游修改全局假数据

    return {"weather_by_city": weather_by_city, "errors": errors}


def judge_one(weather: dict[str, Any]) -> dict[str, Any]:
    """纯规则判断单个城市：任一指标不达标即不建议户外；全部达标才适合。"""
    reasons: list[str] = []

    if weather["aqi"] > AQI_MAX:
        reasons.append(f"AQI {weather['aqi']} 超过 {AQI_MAX:g}，空气质量不佳")
    if weather["condition"] in BAD_CONDITIONS:
        reasons.append(f"天气为{weather['condition']}，不适合户外跑步")
    if weather["temp_c"] < TEMP_MIN_C:
        reasons.append(f"气温 {weather['temp_c']}℃ 低于 {TEMP_MIN_C:g}℃")
    elif weather["temp_c"] > TEMP_MAX_C:
        reasons.append(f"气温 {weather['temp_c']}℃ 高于 {TEMP_MAX_C:g}℃")
    if weather["wind_kmh"] > WIND_MAX_KMH:
        reasons.append(f"风速 {weather['wind_kmh']} km/h 高于 {WIND_MAX_KMH:g} km/h")

    if reasons:
        return {"suitable": False, "reasons": reasons}

    ok = (
        f"{weather['condition']}、{weather['temp_c']}℃、AQI {weather['aqi']}、"
        f"风速 {weather['wind_kmh']} km/h，均在设定阈值内"
    )
    return {"suitable": True, "reasons": [ok]}


def judge_running(state: RunState) -> dict[str, Any]:
    """节点 3：逐城规则判断；没有任何可评估数据时追加一条 error。"""
    judgments: dict[str, dict[str, Any]] = {}
    for city, weather in (state.get("weather_by_city") or {}).items():
        judgments[city] = judge_one(weather)

    errors: list[str] = []
    if not judgments:
        errors.append("没有可评估的天气数据")
    return {"judgments": judgments, "errors": errors}


def route_advice(state: RunState) -> Literal["outdoor_advice", "indoor_advice"]:
    """路由函数（纯判断，不修改 State）：至少一个城市适合户外 → 户外建议节点，
    否则（全部不适合或没有任何可评估数据）→ 室内建议节点。"""
    judgments = state.get("judgments") or {}
    if any(item.get("suitable") for item in judgments.values()):
        return "outdoor_advice"
    return "indoor_advice"


def _format_summary(state: RunState, advice_kind: str) -> str:
    """把 State 里的判断结果拼成可读文字（纯函数，不访问外部）。"""
    lines: list[str] = []

    if advice_kind == "outdoor":
        lines.append("【跑步建议】可以安排户外跑步（至少一个候选城市适合）")
    else:
        lines.append("【跑步建议】改为室内训练")

    lines.append(f"原始请求：{state.get('request', '（未提供）')}")

    cities = state.get("cities") or []
    lines.append("候选城市（规范化后）：" + ("、".join(cities) if cities else "（无有效城市）"))

    weather_by_city = state.get("weather_by_city") or {}
    judgments = state.get("judgments") or {}

    if weather_by_city:
        lines.append("逐城判断：")
        for city, weather in weather_by_city.items():
            judgment = judgments.get(city, {})
            verdict = "适合户外" if judgment.get("suitable") else "不建议户外"
            reason = "；".join(judgment.get("reasons", []))
            lines.append(
                f"- {city}：{weather['condition']}，{weather['temp_c']}℃，"
                f"AQI {weather['aqi']}，风速 {weather['wind_kmh']} km/h → {verdict}（{reason}）"
            )
    else:
        lines.append("逐城判断：无可用天气数据，无法评估户外跑步条件。")

    if advice_kind == "outdoor":
        good = [city for city, item in judgments.items() if item.get("suitable")]
        lines.append("可选户外城市：" + "、".join(good) + "。其余城市请参考上面的原因。")
    elif weather_by_city:
        lines.append("原因：所有可评估城市均未达到户外跑步条件，建议改室内或等天气好转再跑。")

    errors = state.get("errors") or []
    if errors:
        lines.append("数据说明/错误记录：" + "；".join(errors))

    return "\n".join(lines)


def outdoor_advice(state: RunState) -> dict[str, Any]:
    """终端节点 A：生成户外建议。只写 summary 和 advice_kind。"""
    return {"advice_kind": "outdoor", "summary": _format_summary(state, "outdoor")}


def indoor_advice(state: RunState) -> dict[str, Any]:
    """终端节点 B：生成室内建议。只写 summary 和 advice_kind。"""
    return {"advice_kind": "indoor", "summary": _format_summary(state, "indoor")}


# ============================================================================
# 5. 拼图并编译
# ============================================================================

def build_graph():
    """构建并编译纯函数流水线图，返回可执行对象（每次调用返回一个独立的已编译图）。"""
    builder = StateGraph(RunState)

    # 5 个节点：3 个顺序处理 + 2 个互斥的终端建议节点
    builder.add_node("normalize_cities", normalize_cities)
    builder.add_node("fetch_weather", fetch_weather)
    builder.add_node("judge_running", judge_running)
    builder.add_node("outdoor_advice", outdoor_advice)
    builder.add_node("indoor_advice", indoor_advice)

    # 顺序边：START → 规范化 → 查天气 → 规则判断
    builder.add_edge(START, "normalize_cities")
    builder.add_edge("normalize_cities", "fetch_weather")
    builder.add_edge("fetch_weather", "judge_running")

    # 条件边：judge_running 之后由 route_advice 决定去哪个建议节点
    builder.add_conditional_edges(
        "judge_running",
        route_advice,
        ["outdoor_advice", "indoor_advice"],
    )

    # 两个分支各自到 END；它们是互斥的，一次运行只会走其中一个
    builder.add_edge("outdoor_advice", END)
    builder.add_edge("indoor_advice", END)

    return builder.compile()


def run_pipeline(cities: list[str], request: str = "今天适合户外跑步吗？") -> RunState:
    """便捷入口：用一组候选城市跑一遍图，返回最终 State。"""
    graph = build_graph()
    return graph.invoke({"request": request, "cities": list(cities)})
