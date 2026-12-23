"""M1 额外练习（exp5）：给一条最简单的顺序流水线加上「奇偶判断」条件分支。

流程（纯函数，无模型、无网络）：

    START → call_data（把 result + 1） → judge（路由函数，不是节点）
                                            ├─ result 是偶数 → even_node → END
                                            └─ result 是奇数 → odd_node  → END

运行：在项目根目录执行  cmd /c "run.cmd M1 exp5_test.py"

说明：本文件是在学习者手写的 exp5_test.py 基础上补全 judge 与两个分支节点，
保留原有 MyTypedDict / call_data / main 的结构与打印习惯。
"""
import sys
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph


class MyTypedDict(TypedDict):
    data: str       # 原始输入文本（只读）
    result: int     # 被 call_data 处理后的数字
    output: str     # 最终结论，由 even_node 或 odd_node 写入


def call_data(state: MyTypedDict) -> dict:
    """节点 1：把 result 加 1。只返回要更新的字段（部分更新）。"""
    print("节点收到数据", state)
    update = {"result": state["result"] + 1}
    print("update更新+1", update)
    return update


def judge(state: MyTypedDict) -> Literal["even_node", "odd_node"]:
    """路由函数：根据处理后的 result 的奇偶，决定下一步去哪个节点。

    注意：条件边要求路由函数返回的是「下一个节点的名字」（字符串）或 END，
    不是 True/False。这里返回的 "even_node" / "odd_node" 必须和
    add_node(...) 注册的名字逐字一致。
    路由函数是纯判断：它读 state、返回名字，不修改 state，也不是一个节点。
    """
    number = state["result"]
    if number % 2 == 0:
        print(f"judge: result={number} 是偶数 -> 去 even_node")
        return "even_node"
    print(f"judge: result={number} 是奇数 -> 去 odd_node")
    return "odd_node"


def even_node(state: MyTypedDict) -> dict:
    """偶数分支终端节点：只写 output 字段（部分更新）。"""
    print("进入 even_node（偶数分支）")
    update = {"output": f"处理后的 result={state['result']} 是偶数：输出「偶数」"}
    print("even_node 返回", update)
    return update


def odd_node(state: MyTypedDict) -> dict:
    """奇数分支终端节点：只写 output 字段（部分更新）。"""
    print("进入 odd_node（奇数分支）")
    update = {"output": f"处理后的 result={state['result']} 是奇数：输出「奇数」"}
    print("odd_node 返回", update)
    return update


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    builder = StateGraph(MyTypedDict)

    # 注册节点：一个处理节点 + 两个互斥的分支节点
    builder.add_node("call_data", call_data)
    builder.add_node("even_node", even_node)
    builder.add_node("odd_node", odd_node)

    # 入口：START 固定去 call_data
    builder.add_edge(START, "call_data")

    # 关键：call_data 之后不再用普通边直接到 END，
    # 而是接条件边——call_data 执行完后调用 judge(state)，
    # 按它返回的字符串去 even_node 或 odd_node。
    builder.add_conditional_edges(
        "call_data",
        judge,
        ["even_node", "odd_node"],   # 允许的目的地列表，帮助框架校验与画图
    )

    # 两个分支各自收尾到 END（互斥：一次运行只会走其中一个）
    builder.add_edge("even_node", END)
    builder.add_edge("odd_node", END)

    graph = builder.compile()

    # 用两组输入验证两条分支都会走到：
    #   result=1 → call_data 后变 2（偶数）→ even_node
    #   result=2 → call_data 后变 3（奇数）→ odd_node
    cases = [
        {"data": "你好", "result": 1, "output": ""},
        {"data": "你好", "result": 2, "output": ""},
    ]

    all_ok = True
    for case in cases:
        print("=" * 64)
        print("初始状态:", case)
        result = graph.invoke(case)
        print("最终状态:", result)

        processed = case["result"] + 1
        expected_word = "偶数" if processed % 2 == 0 else "奇数"
        ok = result["result"] == processed and expected_word in result["output"]
        all_ok &= ok
        print("检查: 处理结果 =", result["result"], "| 预期分支输出含", expected_word, "| ", "✅" if ok else "❌")

    print("=" * 64)
    print("两条分支检查:", "✅ 全部符合预期" if all_ok else "❌ 有不符合预期的项")
    return 0 if all_ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
