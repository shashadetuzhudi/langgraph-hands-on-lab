"""M3 离线测试：标准库 unittest（与 M1 一致，不引入 pytest）。

覆盖：
  WeatherFanoutTests : 规范化、Send 独立 payload、动态 worker 数量、成功汇总顺序、
                       部分/全部失败隔离、只写结果/错误各自通道、reducers 追加
  CommandRouterTests : Command 同时 update+goto、三分支节点序列、可恢复补查、次数用完说明
  LoopGuardTests     : 显式业务上限、成功提前停止、RemainingSteps 主动收尾、硬 recursion_limit 抛错

全部纯函数、离线、无模型、无网络、确定性。
运行：在项目根目录执行  cmd /c "run.cmd M3 test_workflows.py"
"""
import copy
import re
import sys
import unittest

from langgraph.errors import GraphRecursionError

from command_router import RETRY_SOURCE, build_command_router, data_check, retry_fetch_node
from loop_guard import (
    build_loop_graph,
    route_after_work,
    route_without_remaining_guard,
)
from weather_fanout import (
    CITY_WEATHER,
    FAIL_CITY,
    CityDataError,
    aggregate_results,
    build_weather_graph,
    dispatch_to_workers,
    fetch_city,
    lookup_city,
    normalize_cities,
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def executed_nodes(graph, payload: dict) -> list[str]:
    nodes: list[str] = []
    for chunk in graph.stream(payload, stream_mode="updates"):
        nodes.extend(chunk.keys())
    return nodes


class WeatherFanoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = build_weather_graph()

    def test_normalize_alias_trim_dedupe_and_errors(self):
        out = normalize_cities({"cities": [" beijing ", "北京", "", "SHANGHAI", 123]})
        self.assertEqual(out["cities"], ["北京", "上海"])
        self.assertEqual(out["errors"], ["忽略第 3 个城市：名称为空", "忽略第 5 个城市：不是字符串"])
        self.assertEqual(set(out.keys()), {"cities", "errors"})

    def test_dispatch_returns_one_send_per_city_with_private_payload(self):
        sends = dispatch_to_workers({"cities": ["北京", "上海", "成都"]})
        self.assertEqual(len(sends), 3)
        self.assertTrue(all(s.node == "fetch_city" for s in sends))
        self.assertEqual([s.arg for s in sends], [{"city": "北京"}, {"city": "上海"}, {"city": "成都"}])
        # 每个 payload 只有自己这一路的 city 字段，不携带整个父 State
        self.assertTrue(all(set(s.arg.keys()) == {"city"} for s in sends))
        self.assertEqual(dispatch_to_workers({"cities": []}), [])

    def test_worker_count_is_dynamic_and_aggregate_runs_once(self):
        for cities in (["北京", "上海"], ["北京", "上海", "成都", "广州"]):
            with self.subTest(cities=cities):
                nodes = executed_nodes(self.graph, {"request": "r", "cities": cities})
                self.assertEqual(nodes.count("normalize_cities"), 1)
                self.assertEqual(nodes.count("fetch_city"), len(cities))
                self.assertEqual(nodes.count("aggregate_results"), 1)
                self.assertEqual(nodes[0], "normalize_cities")
                self.assertEqual(nodes[-1], "aggregate_results")

    def test_all_success_complete_and_request_order_preserved(self):
        cities = ["成都", "北京", "上海"]  # 刻意与假数据表顺序不同
        r = self.graph.invoke({"request": "测试", "cities": cities})
        self.assertEqual(r["status"], "complete")
        self.assertEqual(r["errors"], [])
        self.assertEqual(list(r["weather_by_city"].keys()), cities)
        self.assertEqual(len(r["results"]), 3)
        self.assertTrue(all(item["ok"] is True and item["source"] == "fake_weather_v1" for item in r["results"]))
        self.assertEqual(sorted(item["city"] for item in r["results"]), sorted(cities))
        for city in cities:
            self.assertEqual(r["weather_by_city"][city], CITY_WEATHER[city])
        self.assertIn("成功城市（3/3）", r["summary"])
        self.assertIn("整体状态：complete", r["summary"])

    def test_success_worker_returns_only_results_channel(self):
        update = fetch_city({"city": "北京"})
        self.assertEqual(set(update.keys()), {"results"})
        item = update["results"][0]
        self.assertEqual(item["city"], "北京")
        self.assertTrue(item["ok"])
        self.assertEqual(item["weather"], CITY_WEATHER["北京"])

    def test_failure_worker_returns_only_errors_channel(self):
        for city, error_type in ((FAIL_CITY, CityDataError), ("拉萨", LookupError)):
            with self.subTest(city=city):
                with self.assertRaises(error_type):
                    lookup_city(city)
                update = fetch_city({"city": city})
                self.assertEqual(set(update.keys()), {"errors"})  # 不向 results 写任何脏数据
                self.assertEqual(len(update["errors"]), 1)
                self.assertTrue(update["errors"][0].startswith(city + ": "))

    def test_partial_failure_is_isolated_from_main_data(self):
        cities = ["北京", FAIL_CITY, "上海", "拉萨", "成都"]
        r = self.graph.invoke({"request": "混合", "cities": cities})
        self.assertEqual(r["status"], "partial")
        self.assertEqual(list(r["weather_by_city"].keys()), ["北京", "上海", "成都"])
        self.assertEqual(len(r["results"]), 3)
        self.assertEqual(sorted(item["city"] for item in r["results"]), sorted(["北京", "上海", "成都"]))
        self.assertTrue(all(item["ok"] is True for item in r["results"]))
        self.assertNotIn(FAIL_CITY, r["weather_by_city"])
        self.assertNotIn("拉萨", r["weather_by_city"])
        self.assertEqual(len(r["errors"]), 2)
        self.assertTrue(any(e.startswith(FAIL_CITY) for e in r["errors"]))
        self.assertTrue(any(e.startswith("拉萨") for e in r["errors"]))
        self.assertEqual(r["weather_by_city"]["北京"], CITY_WEATHER["北京"])
        self.assertEqual(r["weather_by_city"]["成都"], CITY_WEATHER["成都"])
        self.assertIn("失败/错误记录", r["summary"])

    def test_all_failed_status_and_empty_main_data(self):
        r = self.graph.invoke({"request": "全失败", "cities": [FAIL_CITY, "拉萨"]})
        self.assertEqual(r["status"], "failed")
        self.assertEqual(r["results"], [])
        self.assertEqual(r["weather_by_city"], {})
        self.assertEqual(len(r["errors"]), 2)
        self.assertIn("成功城市（0/2）：无", r["summary"])
        self.assertIn("整体状态：failed", r["summary"])

    def test_errors_reducer_collects_from_normalize_and_workers(self):
        r = self.graph.invoke({"request": "错误叠加", "cities": ["北京", "", FAIL_CITY]})
        # 规范化后的城市应为 北京、故障城；空项错误来自 normalize_cities，故障错误来自 worker
        self.assertEqual(r["cities"], ["北京", FAIL_CITY])
        self.assertEqual(r["status"], "partial")
        self.assertEqual(len(r["errors"]), 2)
        self.assertTrue(any(e.startswith("忽略第 2 个城市") for e in r["errors"]))
        self.assertTrue(any(e.startswith(FAIL_CITY) for e in r["errors"]))
        self.assertEqual(list(r["weather_by_city"].keys()), ["北京"])

    def test_aggregate_is_order_independent_and_only_uses_ok_results(self):
        # 手工构造乱序完成的 results；聚合结果仍按请求顺序
        state = {
            "request": "手工",
            "cities": ["成都", "北京"],
            "results": [
                {"city": "成都", "ok": True, "weather": dict(CITY_WEATHER["成都"])},
                # 故意混入一条 ok=False 的脏记录：aggregate 必须忽略它，不能进主数据
                {"city": "拉萨", "ok": False, "weather": {"aqi": 999}},
                {"city": "北京", "ok": True, "weather": dict(CITY_WEATHER["北京"])},
            ],
            "errors": [],
        }
        out = aggregate_results(state)
        self.assertEqual(list(out["weather_by_city"].keys()), ["成都", "北京"])
        self.assertNotIn("拉萨", out["weather_by_city"])
        self.assertEqual(out["status"], "complete")
        self.assertEqual(set(out.keys()), {"weather_by_city", "status", "summary"})

    def test_graph_run_does_not_mutate_global_fake_data(self):
        snapshot = copy.deepcopy(CITY_WEATHER)
        self.graph.invoke({"request": "r", "cities": ["北京", "上海"]})
        self.assertEqual(CITY_WEATHER, snapshot)


class CommandRouterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = build_command_router()

    @staticmethod
    def payload(city, weather=None):
        return {"city": city, "weather": weather, "attempts": 0, "max_attempts": 2,
                "route_history": [], "retry_log": []}

    def test_command_updates_state_and_goto_together(self):
        # 数据齐全：Command 只更新路由记录并 goto judge_node，不动 attempts
        c1 = data_check({"weather": {"condition": "晴", "temp_c": 22, "aqi": 45, "wind_kmh": 9},
                         "attempts": 0, "max_attempts": 2})
        self.assertEqual(c1.goto, "judge_node")
        self.assertEqual(c1.update["attempts"] if "attempts" in c1.update else 0, 0)
        self.assertIn("route_history", c1.update)

        # 数据缺失且有预算：同一个 Command 里同时 attempts+1 且 goto retry_fetch_node
        c2 = data_check({"weather": None, "attempts": 0, "max_attempts": 2})
        self.assertEqual(c2.goto, "retry_fetch_node")
        self.assertEqual(c2.update["attempts"], 1)  # 证明 update 与 goto 同时生效
        self.assertEqual(len(c2.update["route_history"]), 1)

        # 补查次数用完：goto explain_node
        c3 = data_check({"weather": None, "attempts": 2, "max_attempts": 2})
        self.assertEqual(c3.goto, "explain_node")

    def test_complete_goes_directly_to_judge(self):
        good = {"condition": "晴", "temp_c": 22, "aqi": 45, "wind_kmh": 9}
        r = self.graph.invoke(self.payload("北京", good))
        self.assertEqual(executed_nodes(self.graph, self.payload("北京", good)), ["data_check", "judge_node"])
        self.assertEqual(r["attempts"], 0)
        self.assertEqual(r["verdict"], "适合户外跑步")
        self.assertEqual(r["retry_log"], [])
        self.assertEqual(len(r["route_history"]), 1)
        self.assertIn("数据齐全", r["route_history"][0])

    def test_complete_but_bad_weather_judges_unsuitable(self):
        bad = {"condition": "阴", "temp_c": 21, "aqi": 165, "wind_kmh": 4}
        r = self.graph.invoke(self.payload("成都", bad))
        self.assertEqual(r["verdict"], "不适合户外跑步：AQI 165 超过 100")
        self.assertIn("不适合", r["summary"])
        self.assertEqual(r["attempts"], 0)

    def test_missing_but_recoverable_retries_once(self):
        payload = self.payload("上海")
        self.assertEqual(
            executed_nodes(self.graph, payload),
            ["data_check", "retry_fetch_node", "data_check", "judge_node"],
        )
        r = self.graph.invoke(payload)
        self.assertEqual(r["attempts"], 1)
        self.assertEqual(r["retry_log"], ["第 1 次补查[上海]：取到数据"])
        self.assertEqual(len(r["route_history"]), 2)
        self.assertIn("retry_fetch_node", r["route_history"][0])
        self.assertIn("judge_node", r["route_history"][1])
        self.assertEqual(r["weather"], RETRY_SOURCE["上海"])
        self.assertEqual(r["verdict"], "适合户外跑步")

    def test_unrecoverable_exhausts_budget_and_explains(self):
        payload = self.payload("拉萨")
        self.assertEqual(
            executed_nodes(self.graph, payload),
            ["data_check", "retry_fetch_node", "data_check", "retry_fetch_node", "data_check", "explain_node"],
        )
        r = self.graph.invoke(payload)
        self.assertEqual(r["attempts"], 2)
        self.assertEqual(r["verdict"], "无法判断（数据缺失）")
        self.assertEqual(r["retry_log"], ["第 1 次补查[拉萨]：仍无数据", "第 2 次补查[拉萨]：仍无数据"])
        self.assertEqual(len(r["route_history"]), 3)
        self.assertIn("explain_node", r["route_history"][-1])
        self.assertIn("经过 2 次补查仍没有完整天气数据", r["summary"])

    def test_retry_node_is_pure_partial_update(self):
        out = retry_fetch_node({"city": "上海", "attempts": 1})
        self.assertEqual(set(out.keys()), {"weather", "retry_log"})
        self.assertEqual(out["weather"], RETRY_SOURCE["上海"])
        self.assertEqual(out["retry_log"], ["第 1 次补查[上海]：取到数据"])


class LoopGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = build_loop_graph()
        cls.reactive_graph = build_loop_graph(guard_with_remaining_steps=False)

    @staticmethod
    def payload(max_attempts=3, succeed_on_attempt=0):
        return {"attempts": 0, "max_attempts": max_attempts,
                "succeed_on_attempt": succeed_on_attempt, "log": []}

    def test_explicit_max_attempts_stops_with_explainable_status(self):
        r = self.graph.invoke(self.payload(max_attempts=3))
        self.assertEqual(r["status"], "stopped_explicit_cap")
        self.assertEqual(r["attempts"], 3)
        self.assertEqual(len(r["log"]), 3)
        self.assertTrue(all("失败" in line for line in r["log"]))
        self.assertIn("max_attempts=3", r["summary"])
        self.assertIn("停止重试", r["summary"])

    def test_success_before_cap_stops_immediately(self):
        r = self.graph.invoke(self.payload(max_attempts=5, succeed_on_attempt=2))
        self.assertEqual(r["status"], "success")
        self.assertEqual(r["attempts"], 2)
        self.assertEqual(len(r["log"]), 2)
        self.assertIn("成功", r["log"][-1])
        self.assertIn("第 2 次尝试成功", r["summary"])

    def test_remaining_steps_guard_wraps_up_before_framework_error(self):
        r = self.graph.invoke(self.payload(max_attempts=1000), {"recursion_limit": 8})
        self.assertEqual(r["status"], "stopped_remaining_steps")
        self.assertLess(r["attempts"], 1000)
        self.assertEqual(r["attempts"], 6)
        self.assertEqual(len(r["log"]), 6)
        self.assertIn("remaining_steps=1", r["summary"])
        self.assertIn("主动收尾", r["summary"])
        # 没有走业务上限节点
        self.assertNotEqual(r["status"], "stopped_explicit_cap")

    def test_remaining_steps_values_decrease_step_by_step(self):
        r = self.graph.invoke(self.payload(max_attempts=3))
        values = [int(m) for m in (re.search(r"remaining_steps=(\d+)", line).group(1) for line in r["log"])]
        self.assertEqual(len(values), 3)
        self.assertEqual(values, sorted(values, reverse=True))
        self.assertEqual([values[i] - values[i + 1] for i in range(2)], [1, 1])

    def test_hard_recursion_limit_raises_graph_recursion_error(self):
        with self.assertRaises(GraphRecursionError) as ctx:
            self.reactive_graph.invoke(self.payload(max_attempts=1000), {"recursion_limit": 8})
        self.assertIn("Recursion limit of 8 reached without hitting a stop condition", str(ctx.exception))

    def test_reactive_graph_still_honours_explicit_cap_when_reachable(self):
        r = self.reactive_graph.invoke(self.payload(max_attempts=3))
        self.assertEqual(r["status"], "stopped_explicit_cap")
        self.assertEqual(r["attempts"], 3)

    def test_route_functions_are_pure_decisions(self):
        base = {"attempts": 1, "max_attempts": 3, "remaining_steps": 100}
        self.assertEqual(route_after_work(dict(base, success=True)), "report_success")
        self.assertEqual(route_after_work(dict(base, success=False)), "work")
        self.assertEqual(route_after_work(dict(base, success=False, attempts=3)), "stop_max_attempts")
        self.assertEqual(route_after_work(dict(base, success=False, remaining_steps=2)), "wrap_up_remaining")
        # 无保护版本：即使 remaining_steps 很小也不主动收尾，仍返回 work，由框架硬拦截
        self.assertEqual(
            route_without_remaining_guard(dict(base, success=False, remaining_steps=1)),
            "work",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
