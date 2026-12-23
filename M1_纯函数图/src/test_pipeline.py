"""M1 离线测试：用标准库 unittest（M8 才引入 pytest）。

覆盖：
  - 节点只返回自己负责的字段（部分更新）；节点可以脱离图单独重跑
  - 规则判断：正常、边界值、单项超标、多项超标
  - 路由函数：空判断 / 全部不适合 / 至少一个适合；且不修改入参
  - 编译后的图：户外正常、一好一坏、全部 AQI 超标室内、部分缺失、全部缺失、空输入
  - errors 的 operator.add reducer 跨节点累积；别名/去重/空名称
  - 条件分支：一次运行只经过 outdoor_advice / indoor_advice 之一

全部离线、无模型、无网络、确定性。
运行：在项目根目录执行  cmd /c "run.cmd M1 test_pipeline.py"
"""
import copy
import sys
import unittest

from pipeline import (
    FAKE_WEATHER,
    build_graph,
    fetch_weather,
    indoor_advice,
    judge_one,
    judge_running,
    normalize_cities,
    outdoor_advice,
    route_advice,
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def executed_nodes(graph, payload: dict) -> list[str]:
    """用 stream_mode='updates' 观察实际执行了哪些节点、按什么顺序。"""
    nodes: list[str] = []
    for chunk in graph.stream(payload, stream_mode="updates"):
        nodes.extend(chunk.keys())
    return nodes


class NormalizeTests(unittest.TestCase):
    def test_alias_trim_dedupe_and_bad_items(self):
        out = normalize_cities({"cities": [" beijing ", "北京", "", "CHENGDU", 123]})
        self.assertEqual(out["cities"], ["北京", "成都"])
        self.assertEqual(out["errors"], ["忽略第 3 个城市：名称为空", "忽略第 5 个城市：不是字符串"])
        self.assertEqual(set(out.keys()), {"cities", "errors"})  # 部分更新：只返回这两个字段

    def test_empty_city_list(self):
        out = normalize_cities({"cities": []})
        self.assertEqual(out["cities"], [])
        self.assertEqual(out["errors"], ["没有提供候选城市"])


class RuleTests(unittest.TestCase):
    def setUp(self):
        self.good = copy.deepcopy(FAKE_WEATHER["北京"])  # 晴 22℃ AQI45 风速9

    def test_good_weather_suitable(self):
        result = judge_one(self.good)
        self.assertTrue(result["suitable"])
        self.assertEqual(len(result["reasons"]), 1)

    def test_boundary_values_are_inclusive_and_suitable(self):
        weather = dict(self.good, temp_c=10, aqi=100, wind_kmh=20, condition="阴")
        result = judge_one(weather)
        self.assertTrue(result["suitable"], result)
        self.assertTrue(weather["temp_c"] == 10)  # judge_one 不修改入参

    def test_bad_air_quality(self):
        result = judge_one(dict(self.good, aqi=101))
        self.assertFalse(result["suitable"])
        self.assertIn("AQI 101 超过 100", "；".join(result["reasons"]))

    def test_bad_condition(self):
        result = judge_one(dict(self.good, condition="中雨"))
        self.assertFalse(result["suitable"])
        self.assertIn("天气为中雨", "；".join(result["reasons"]))

    def test_temperature_too_low_or_too_high(self):
        for temp, word in ((9.9, "低于"), (28.1, "高于")):
            with self.subTest(temp=temp):
                result = judge_one(dict(self.good, temp_c=temp))
                self.assertFalse(result["suitable"])
                self.assertIn(word, "；".join(result["reasons"]))

    def test_wind_too_strong(self):
        result = judge_one(dict(self.good, wind_kmh=20.1))
        self.assertFalse(result["suitable"])
        self.assertIn("风速 20.1 km/h 高于 20 km/h", "；".join(result["reasons"]))

    def test_multiple_failures_are_all_listed(self):
        result = judge_one(dict(self.good, aqi=150, condition="暴雨", temp_c=35, wind_kmh=30))
        self.assertFalse(result["suitable"])
        self.assertEqual(len(result["reasons"]), 4)
        joined = "；".join(result["reasons"])
        for word in ("AQI 150", "暴雨", "35℃", "风速 30"):
            self.assertIn(word, joined)


class RouteTests(unittest.TestCase):
    def test_empty_or_missing_judgments_go_indoor(self):
        self.assertEqual(route_advice({}), "indoor_advice")
        self.assertEqual(route_advice({"judgments": {}}), "indoor_advice")

    def test_all_unsuitable_go_indoor(self):
        state = {"judgments": {"成都": {"suitable": False}, "石家庄": {"suitable": False}}}
        self.assertEqual(route_advice(state), "indoor_advice")

    def test_any_suitable_goes_outdoor(self):
        state = {"judgments": {"北京": {"suitable": True}, "成都": {"suitable": False}}}
        self.assertEqual(route_advice(state), "outdoor_advice")

    def test_route_is_pure(self):
        state = {"judgments": {"北京": {"suitable": True}}}
        snapshot = copy.deepcopy(state)
        route_advice(state)
        self.assertEqual(state, snapshot)


class NodeContractTests(unittest.TestCase):
    def test_each_node_returns_only_its_own_fields(self):
        self.assertEqual(set(normalize_cities({"cities": ["北京"]})), {"cities", "errors"})
        self.assertEqual(set(fetch_weather({"cities": ["北京"]})), {"weather_by_city", "errors"})
        judged = judge_running({"weather_by_city": {"北京": dict(FAKE_WEATHER["北京"])}})
        self.assertEqual(set(judged), {"judgments", "errors"})

        base = {
            "request": "r", "cities": ["北京"],
            "weather_by_city": {"北京": dict(FAKE_WEATHER["北京"])},
            "judgments": {"北京": {"suitable": True, "reasons": ["ok"]}},
            "errors": [],
        }
        self.assertEqual(set(outdoor_advice(base)), {"advice_kind", "summary"})
        self.assertEqual(set(indoor_advice(base)), {"advice_kind", "summary"})

    def test_single_node_can_be_rerun_alone_without_graph(self):
        payload = {"cities": ["北京", "拉萨"]}
        first = fetch_weather(payload)
        second = fetch_weather(payload)
        self.assertEqual(first, second)  # 确定性：同样输入，同样输出
        self.assertEqual(list(first["weather_by_city"].keys()), ["北京"])
        self.assertEqual(first["errors"], ["未找到「拉萨」的模拟天气数据"])


class PipelineGraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = build_graph()

    def test_outdoor_normal(self):
        r = self.graph.invoke({"request": "北京今天适合晨跑吗？", "cities": ["北京"]})
        self.assertEqual(r["advice_kind"], "outdoor")
        self.assertEqual(r["request"], "北京今天适合晨跑吗？")
        self.assertEqual(r["cities"], ["北京"])
        self.assertEqual(r["weather_by_city"]["北京"]["aqi"], 45)
        self.assertTrue(r["judgments"]["北京"]["suitable"])
        self.assertEqual(r["errors"], [])
        self.assertIn("可以安排户外跑步", r["summary"])
        self.assertIn("可选户外城市：北京", r["summary"])

    def test_one_good_one_bad_still_outdoor_for_good_city(self):
        r = self.graph.invoke({"request": "测试", "cities": ["北京", "成都"]})
        self.assertEqual(r["advice_kind"], "outdoor")
        self.assertTrue(r["judgments"]["北京"]["suitable"])
        self.assertFalse(r["judgments"]["成都"]["suitable"])
        self.assertIn("不建议户外", r["summary"])
        self.assertIn("可选户外城市：北京", r["summary"])
        self.assertIn("AQI 165", r["summary"])

    def test_all_bad_aqi_goes_indoor(self):
        r = self.graph.invoke({"request": "测试", "cities": ["成都", "石家庄"]})
        self.assertEqual(r["advice_kind"], "indoor")
        self.assertEqual(r["errors"], [])
        self.assertFalse(any(item["suitable"] for item in r["judgments"].values()))
        self.assertIn("改为室内训练", r["summary"])
        self.assertIn("成都", r["summary"])
        self.assertIn("石家庄", r["summary"])
        self.assertNotIn("可以安排户外跑步", r["summary"])

    def test_partial_missing_keeps_outdoor_but_records_error(self):
        r = self.graph.invoke({"request": "测试", "cities": ["北京", "拉萨"]})
        self.assertEqual(r["advice_kind"], "outdoor")
        self.assertEqual(list(r["judgments"].keys()), ["北京"])
        self.assertEqual(r["errors"], ["未找到「拉萨」的模拟天气数据"])
        self.assertIn("拉萨", r["summary"])  # 错误记录出现在总结里，不静默丢数据

    def test_all_missing_goes_indoor_with_errors(self):
        r = self.graph.invoke({"request": "测试", "cities": ["拉萨"]})
        self.assertEqual(r["advice_kind"], "indoor")
        self.assertEqual(r["weather_by_city"], {})
        self.assertEqual(r["judgments"], {})
        self.assertEqual(r["errors"], ["未找到「拉萨」的模拟天气数据", "没有可评估的天气数据"])
        self.assertIn("无可用天气数据", r["summary"])

    def test_errors_reducer_accumulates_across_nodes(self):
        r = self.graph.invoke({"request": "测试", "cities": [" 北京 ", "", "拉萨"]})
        self.assertEqual(r["cities"], ["北京", "拉萨"])
        # 第一条来自 normalize_cities，第二条来自 fetch_weather —— 两条都在，靠 operator.add
        self.assertEqual(r["errors"], ["忽略第 2 个城市：名称为空", "未找到「拉萨」的模拟天气数据"])
        self.assertEqual(r["advice_kind"], "outdoor")
        self.assertIn("忽略第 2 个城市：名称为空", r["summary"])
        self.assertIn("未找到「拉萨」的模拟天气数据", r["summary"])

    def test_empty_cities_goes_indoor(self):
        r = self.graph.invoke({"request": "测试", "cities": []})
        self.assertEqual(r["advice_kind"], "indoor")
        self.assertEqual(r["cities"], [])
        self.assertEqual(r["errors"], ["没有提供候选城市", "没有可评估的天气数据"])
        self.assertIn("（无有效城市）", r["summary"])

    def test_alias_mapping_through_graph(self):
        r = self.graph.invoke({"request": "测试", "cities": [" beijing ", "北京", "CHENGDU", "chengdu"]})
        self.assertEqual(r["cities"], ["北京", "成都"])
        self.assertEqual(r["errors"], [])
        self.assertEqual(set(r["judgments"].keys()), {"北京", "成都"})

    def test_only_one_advice_branch_runs(self):
        outdoor_nodes = executed_nodes(self.graph, {"request": "r", "cities": ["北京"]})
        self.assertEqual(
            outdoor_nodes,
            ["normalize_cities", "fetch_weather", "judge_running", "outdoor_advice"],
        )
        indoor_nodes = executed_nodes(self.graph, {"request": "r", "cities": ["成都"]})
        self.assertEqual(
            indoor_nodes,
            ["normalize_cities", "fetch_weather", "judge_running", "indoor_advice"],
        )

    def test_result_does_not_contain_raw_weather_source_mutated(self):
        snapshot = copy.deepcopy(FAKE_WEATHER)
        self.graph.invoke({"request": "r", "cities": ["北京", "成都"]})
        self.assertEqual(FAKE_WEATHER, snapshot)


if __name__ == "__main__":
    unittest.main(verbosity=2)
