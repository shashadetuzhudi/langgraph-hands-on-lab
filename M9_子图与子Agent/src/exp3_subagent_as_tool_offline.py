"""M9 实验 3：把空气质量子图包成工具（离线确定性父图模拟父 Agent 调用）。

子图 child = build_air_subgraph()
工具 @tool analyze_air_quality(city) -> 内部 child.invoke({"city":city})，只返回 JSON 字符串：
  {"city","air_data","verdict"}
父 State 只有 city / child_result(字符串) / final_answer；没有 air_data/verdict 字段，
所以父只消费工具返回值，不直接看到子图内部 State/消息。
运行：cmd /c "run.cmd M9 exp3_subagent_as_tool_offline.py"
"""
import json
import sys
from typing import TypedDict

from langchain.tools import tool
from langgraph.graph import END, START, StateGraph

from m9_common import build_air_subgraph

CHILD = build_air_subgraph()


@tool
def analyze_air_quality(city: str) -> str:
    """子 Agent（空气质量分析）：输入城市，返回城市空气质量 JSON（city/air_data/verdict）。"""
    r = CHILD.invoke({"city": city})
    return json.dumps({"city": city, "air_data": r.get("air_data"), "verdict": r.get("verdict")}, ensure_ascii=False)


class ParentAgentState(TypedDict, total=False):
    city: str
    child_result: str
    final_answer: str


def call_subagent(state: ParentAgentState) -> dict:
    result = analyze_air_quality.invoke({"city": state["city"]})   # 父只拿到工具返回的字符串
    return {"child_result": result}


def finalize(state: ParentAgentState) -> dict:
    parsed = json.loads(state["child_result"])
    data = parsed.get("air_data") or {}
    verdict = parsed.get("verdict")
    if not data or verdict == "unknown":
        return {"final_answer": f"{state['city']} 空气质量子Agent无数据：{verdict}（fallback，不编造）"}
    return {"final_answer": f"{state['city']} 子Agent返回：AQI={data.get('aqi')}，{data.get('category')}，结论={verdict}"}


def build_parent():
    b = StateGraph(ParentAgentState)
    b.add_node("call_subagent", call_subagent)
    b.add_node("finalize", finalize)
    b.add_edge(START, "call_subagent")
    b.add_edge("call_subagent", "finalize")
    b.add_edge("finalize", END)
    return b.compile()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parent = build_parent()
    r_ok = parent.invoke({"city": "上海"})
    r_missing = parent.invoke({"city": "不存在的城市"})
    print("=" * 84)
    print("【1) 父图调用子 Agent 工具：上海】")
    print("父最终 State:", r_ok)
    print("父 State 字段:", sorted(r_ok.keys()), "| 包含子图内部 air_data/verdict? ->", "air_data" in r_ok or "verdict" in r_ok)
    print("工具返回(子图包装 JSON):", json.loads(r_ok["child_result"]))

    print("\n" + "=" * 84)
    print("【2) 缺失城市：子 Agent 返回 unknown，父走 fallback，不编造】")
    print("父最终 State:", r_missing)
    print("工具返回:", json.loads(r_missing["child_result"]))

    ok = (
        "air_data" not in r_ok and "verdict" not in r_ok
        and json.loads(r_ok["child_result"])["air_data"]["aqi"] == 50
        and json.loads(r_ok["child_result"])["verdict"] == "acceptable"
        and "AQI=50" in r_ok["final_answer"]
        and r_missing["final_answer"].endswith("（fallback，不编造）")
        and json.loads(r_missing["child_result"])["verdict"] == "unknown"
    )
    print("\n检查：父只拿工具返回、子图内部 State 不进入父 State、缺失城市 fallback 不编造 =", "✅" if ok else "❌")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
