"""M2 离线测试：全部用 FakeModel / 假工具 / 合成事实，不调用云端 LLM、不访问天气 API。

覆盖：
  - 手写图：无工具调用直接结束；合法工具调用闭环；一条 AIMessage 多个 tool_calls；
           未知工具返回错误 ToolMessage 不崩；参数校验失败不执行工具；
           工具返回 ok=false 作为数据回灌；max_llm_calls 超限给可解释收尾；
           system prompt 与工具确实交给模型
  - structured_judgment：规则边界分类；引用事实不符/档位违规/空字段被代码校验抓住
  - MemoryChat：历史随每轮累积并传给下一次 invoke；/clear 清空；空消息拒绝

真实 LLM + 真实天气 API 的集成演示见同章 output/*.log（不作为离线测试重复调用）。
运行：在 cmd 里  cmd /c "run.cmd M2 test_m2_offline.py"
"""
import json
import sys
import unittest

from langchain.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain.tools import tool

from chat_memory import MemoryChat
from structured_judgment import RunningJudgment, classify_expected, validate_judgment
from weather_agent_graph import build_weather_agent
from weather_tools import WEATHER_TOOLS, get_weather_now

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


# ---------------------------------------------------------------- 测试替身：不联网的假模型
class _FakeBound:
    def __init__(self, owner):
        self.owner = owner

    def invoke(self, messages):
        self.owner.calls.append(list(messages))
        if not self.owner.responses:
            raise AssertionError("FakeModel 预设的响应已用完，说明图多调用了一次模型")
        response = self.owner.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class FakeModel:
    """模拟 ChatOpenAI 的最小接口：bind_tools(...).invoke(messages) -> 预设 AIMessage。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.bound_tools = []

    def bind_tools(self, tools):
        self.bound_tools = list(tools)
        return _FakeBound(self)


@tool
def add(a: int, b: int) -> int:
    """把两个整数相加。"""
    return a + b


@tool
def failing_weather(city: str) -> str:
    """模拟一个可预期失败的真实工具：返回 ok=false 的 JSON。"""
    return json.dumps({"ok": False, "error": "模拟上游数据源暂不可用"}, ensure_ascii=False)


def tool_call(name: str, args: dict, call_id: str) -> dict:
    return {"name": name, "args": args, "id": call_id, "type": "tool_call"}


class HandWrittenGraphTests(unittest.TestCase):
    def test_no_tool_call_ends_after_one_model_request(self):
        fake = FakeModel([AIMessage(content="你好，我是天气助手。")])
        agent = build_weather_agent(model=fake, tools=[add])
        result = agent.invoke({"messages": [HumanMessage(content="你好")]})
        self.assertEqual(result["llm_calls"], 1)
        self.assertEqual([type(m).__name__ for m in result["messages"]], ["HumanMessage", "AIMessage"])
        self.assertEqual(result["messages"][-1].content, "你好，我是天气助手。")
        self.assertEqual(len(fake.calls), 1)
        # 发给模型的第一条是系统提示，后面接完整历史
        self.assertIsInstance(fake.calls[0][0], SystemMessage)
        self.assertIn("天气助手", fake.calls[0][0].content)
        self.assertEqual([t.name for t in fake.bound_tools], ["add"])

    def test_valid_tool_call_completes_loop(self):
        fake = FakeModel([
            AIMessage(content="", tool_calls=[tool_call("add", {"a": 2, "b": 3}, "call_ok_1")]),
            AIMessage(content="2 + 3 = 5"),
        ])
        agent = build_weather_agent(model=fake, tools=[add])
        result = agent.invoke({"messages": [HumanMessage(content="2+3 等于几？")]})
        self.assertEqual([type(m).__name__ for m in result["messages"]],
                         ["HumanMessage", "AIMessage", "ToolMessage", "AIMessage"])
        tool_msg = result["messages"][2]
        self.assertEqual(tool_msg.tool_call_id, "call_ok_1")
        self.assertEqual(tool_msg.name, "add")
        self.assertEqual(str(tool_msg.content), "5")
        self.assertEqual(result["llm_calls"], 2)
        self.assertEqual(result["messages"][-1].content, "2 + 3 = 5")
        # 第二次模型调用看到的历史里一定包含刚执行完的 ToolMessage
        second_prompt = fake.calls[1]
        self.assertTrue(any(isinstance(m, ToolMessage) and m.tool_call_id == "call_ok_1" for m in second_prompt))

    def test_multiple_tool_calls_in_one_message_all_executed(self):
        fake = FakeModel([
            AIMessage(content="", tool_calls=[
                tool_call("add", {"a": 1, "b": 2}, "call_multi_1"),
                tool_call("add", {"a": 10, "b": 20}, "call_multi_2"),
            ]),
            AIMessage(content="结果分别是 3 和 30"),
        ])
        agent = build_weather_agent(model=fake, tools=[add])
        result = agent.invoke({"messages": [HumanMessage(content="算两题")]})
        tool_msgs = [m for m in result["messages"] if isinstance(m, ToolMessage)]
        self.assertEqual([m.tool_call_id for m in tool_msgs], ["call_multi_1", "call_multi_2"])
        self.assertEqual([str(m.content) for m in tool_msgs], ["3", "30"])
        self.assertEqual(result["llm_calls"], 2)

    def test_unknown_tool_returns_error_message_and_loop_continues(self):
        fake = FakeModel([
            AIMessage(content="", tool_calls=[tool_call("delete_everything", {"force": True}, "call_bad_name")]),
            AIMessage(content="抱歉，这个工具不可用。"),
        ])
        agent = build_weather_agent(model=fake, tools=[add])
        result = agent.invoke({"messages": [HumanMessage(content="删除所有东西")]})
        tool_msg = next(m for m in result["messages"] if isinstance(m, ToolMessage))
        payload = json.loads(str(tool_msg.content))
        self.assertEqual(tool_msg.tool_call_id, "call_bad_name")
        self.assertEqual(tool_msg.status, "error")
        self.assertFalse(payload["ok"])
        self.assertIn("未知工具", payload["error"])
        self.assertIn("add", payload["allowed_tools"])
        self.assertEqual(result["llm_calls"], 2)
        self.assertEqual(result["messages"][-1].content, "抱歉，这个工具不可用。")

    def test_bad_arguments_are_rejected_before_tool_executes(self):
        fake = FakeModel([
            AIMessage(content="", tool_calls=[tool_call("get_weather_now", {}, "call_bad_args")]),
            AIMessage(content="查询参数不完整。"),
        ])
        agent = build_weather_agent(model=fake, tools=[get_weather_now])
        result = agent.invoke({"messages": [HumanMessage(content="查天气")]})
        tool_msg = next(m for m in result["messages"] if isinstance(m, ToolMessage))
        payload = json.loads(str(tool_msg.content))
        self.assertEqual(tool_msg.status, "error")
        self.assertEqual(tool_msg.tool_call_id, "call_bad_args")
        self.assertIn("参数校验失败", payload["error"])
        # 参数校验没过，工具函数没有被真正执行（否则这里会尝试读取配置/访问网络）
        self.assertEqual(result["llm_calls"], 2)

    def test_tool_reported_failure_json_is_passed_back_as_data(self):
        fake = FakeModel([
            AIMessage(content="", tool_calls=[tool_call("failing_weather", {"city": "北京"}, "call_fail_json")]),
            AIMessage(content="很抱歉，天气数据源暂时不可用。"),
        ])
        agent = build_weather_agent(model=fake, tools=[failing_weather])
        result = agent.invoke({"messages": [HumanMessage(content="北京天气")]})
        tool_msg = next(m for m in result["messages"] if isinstance(m, ToolMessage))
        payload = json.loads(str(tool_msg.content))
        self.assertFalse(payload["ok"])
        self.assertIn("暂不可用", payload["error"])
        self.assertEqual(result["llm_calls"], 2)

    def test_max_llm_calls_stops_with_explainable_notice(self):
        fake = FakeModel([
            AIMessage(content="", tool_calls=[tool_call("add", {"a": 1, "b": 1}, "call_loop_1")]),
            AIMessage(content="", tool_calls=[tool_call("add", {"a": 2, "b": 2}, "call_loop_2")]),
            # 不应该出现第三次模型响应；若出现说明预算没生效
            AIMessage(content="不应该被调用"),
        ])
        agent = build_weather_agent(model=fake, tools=[add], max_llm_calls=2)
        result = agent.invoke({"messages": [HumanMessage(content="一直算")]})
        self.assertEqual(result["llm_calls"], 2)
        self.assertEqual(len(fake.calls), 2)  # 模型只被调用了 2 次
        tool_msgs = [m for m in result["messages"] if isinstance(m, ToolMessage)]
        self.assertEqual(len(tool_msgs), 1)  # 第二次模型提议后已达上限，不再执行工具
        final = result["messages"][-1]
        self.assertIsInstance(final, AIMessage)
        self.assertIn("已达到最大模型调用轮数 max_llm_calls=2", final.content)
        self.assertIn("停止继续调用工具", final.content)

    def test_real_tool_registry_metadata_without_network(self):
        self.assertEqual([t.name for t in WEATHER_TOOLS],
                         ["get_weather_now", "get_weather_forecast", "get_air_quality"])
        self.assertEqual(list(WEATHER_TOOLS[0].args_schema.model_fields.keys()), ["city"])
        self.assertEqual(list(WEATHER_TOOLS[1].args_schema.model_fields.keys()), ["city", "days"])


class StructuredJudgmentTests(unittest.TestCase):
    @staticmethod
    def facts(temp=22, aqi=45, precip=0, condition="晴"):
        return {
            "city": "测试城",
            "weather": {"temp_c": temp, "precip_mm": precip, "condition": condition},
            "air_quality": {"aqi": aqi},
        }

    def test_rule_classification_boundaries(self):
        cases = [
            (dict(), "yes"),
            (dict(temp=8, aqi=100), "yes"),
            (dict(temp=28, aqi=100), "yes"),
            (dict(temp=7.9), "conditional"),
            (dict(temp=28.1), "conditional"),
            (dict(aqi=101), "conditional"),
            (dict(aqi=150), "conditional"),
            (dict(precip=0.1), "conditional"),
            (dict(condition="雾"), "conditional"),
            (dict(aqi=151), "no"),
            (dict(temp=-0.1), "no"),
            (dict(temp=30.1), "no"),
            (dict(precip=5), "no"),
            (dict(condition="雷阵雨"), "no"),
        ]
        for kwargs, expected in cases:
            with self.subTest(kwargs=kwargs):
                self.assertEqual(classify_expected(self.facts(**kwargs)), expected)

    def test_validate_accepts_consistent_judgment(self):
        facts = self.facts(temp=4, aqi=29, condition="晴")
        judgment = RunningJudgment(suitable="conditional", temperature_c=4, aqi=29,
                                   reasons=["气温 4℃ 低于 8℃"], advice="注意保暖")
        self.assertEqual(validate_judgment(judgment, facts), [])

    def test_validate_catches_fabricated_facts(self):
        facts = self.facts(temp=22, aqi=45)
        judgment = RunningJudgment(suitable="yes", temperature_c=25, aqi=60,
                                   reasons=["编造的数值"], advice="去跑步")
        errors = validate_judgment(judgment, facts)
        self.assertTrue(any("气温引用错误" in e for e in errors))
        self.assertTrue(any("AQI 引用错误" in e for e in errors))

    def test_validate_catches_rule_violation_even_if_facts_correct(self):
        facts = self.facts(temp=4, aqi=29, condition="晴")  # 规则应为 conditional
        judgment = RunningJudgment(suitable="yes", temperature_c=4, aqi=29,
                                   reasons=["忽略低温规则"], advice="去跑步")
        errors = validate_judgment(judgment, facts)
        self.assertTrue(any("档位不符合规则" in e for e in errors))
        self.assertIn("conditional", errors[0])

    def test_validate_catches_empty_reasons_or_advice(self):
        facts = self.facts()
        judgment = RunningJudgment(suitable="yes", temperature_c=22, aqi=45, reasons=[], advice="  ")
        errors = validate_judgment(judgment, facts)
        self.assertTrue(any("reasons 不能为空" in e for e in errors))
        self.assertTrue(any("advice 不能为空" in e for e in errors))


class _EchoAgent:
    """假 Agent：返回 [收到历史 + 新回复]，并记下每次收到多少条消息。"""

    def __init__(self):
        self.seen_lengths = []

    def invoke(self, payload):
        incoming = list(payload["messages"])
        self.seen_lengths.append(len(incoming))
        last = incoming[-1]
        reply = AIMessage(content=f"收到{len(incoming)}条消息，最后一条：{last.content}")
        return {"messages": [*incoming, reply]}


class MemoryChatTests(unittest.TestCase):
    def test_history_accumulates_and_is_passed_to_next_call(self):
        fake_agent = _EchoAgent()
        chat = MemoryChat(agent=fake_agent)
        reply1 = chat.ask("我叫小明")
        self.assertEqual(reply1, "收到1条消息，最后一条：我叫小明")
        self.assertEqual(len(chat.messages), 2)  # Human + AI

        reply2 = chat.ask("我叫什么？")
        # 第二轮实际送给 agent 的是 [第1轮 Human, 第1轮 AI, 第2轮 Human] 共 3 条
        self.assertEqual(fake_agent.seen_lengths, [1, 3])
        self.assertEqual(reply2, "收到3条消息，最后一条：我叫什么？")
        self.assertEqual(len(chat.messages), 4)
        self.assertEqual([type(m).__name__ for m in chat.messages],
                         ["HumanMessage", "AIMessage", "HumanMessage", "AIMessage"])
        self.assertEqual(chat.messages[0].content, "我叫小明")

    def test_clear_resets_memory_and_empty_message_rejected(self):
        fake_agent = _EchoAgent()
        chat = MemoryChat(agent=fake_agent)
        chat.ask("第一句")
        chat.clear()
        self.assertEqual(chat.messages, [])
        chat.ask("重新开始")
        self.assertEqual(fake_agent.seen_lengths, [1, 1])
        with self.assertRaises(ValueError):
            chat.ask("   ")


if __name__ == "__main__":
    unittest.main(verbosity=2)
