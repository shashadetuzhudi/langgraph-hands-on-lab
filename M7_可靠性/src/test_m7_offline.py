"""M7 离线测试：RetryPolicy 暂时/永久错误、异步 timeout error_handler、幂等网关重试、unknown 查账对账。

全部确定性本地函数 + SQLite 临时账本；不调用 LLM/网络/key。
运行：cmd /c "run.cmd M7 test_m7_offline.py"
"""
import asyncio
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from exp1_retry_transient_permanent import (
    PermanentError, TransientError, build_permanent_graph, build_unstable_graph,
)
from exp2_timeout_fallback import main_async as timeout_main_async
from exp3_idempotent_retry import build_graph as build_retry_graph, DELIVERY_KEY
from exp4_reconcile_unknown import build_graph as build_reconcile_graph
from gateway import FakeMailGateway, GatewayResponseLost

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


class RetryPolicyTests(unittest.TestCase):
    def test_transient_retries_then_succeeds_third_attempt(self):
        graph, log = build_unstable_graph()
        result = graph.invoke({"city": "上海"})
        self.assertEqual(len(log), 3)
        self.assertEqual(result["attempts_seen"], 3)
        self.assertIn("第三次尝试成功", result["weather"])

    def test_transient_retries_exhausted_raises_after_max_attempts(self):
        calls = []

        class S(TypedDict, total=False):
            x: int

        def always_503(state: S) -> dict:
            calls.append(1)
            raise TransientError("503 always")

        b = StateGraph(S)
        b.add_node("n", always_503, retry_policy=RetryPolicy(max_attempts=3, initial_interval=0.001, backoff_factor=1, max_interval=0.002, jitter=False, retry_on=TransientError))
        b.add_edge(START, "n"); b.add_edge("n", END)
        with self.assertRaises(TransientError):
            b.compile().invoke({"x": 1})
        self.assertEqual(len(calls), 3)

    def test_permanent_error_is_not_retried(self):
        graph, log = build_permanent_graph()
        with self.assertRaises(PermanentError):
            graph.invoke({"city": "上海"})
        self.assertEqual(len(log), 1)

    def test_async_timeout_routes_to_error_handler_fallback(self):
        t0 = time.perf_counter()
        result, elapsed = asyncio.run(timeout_main_async())
        self.assertEqual(result["status"], "degraded")
        self.assertEqual(result["error_type"], "NodeTimeoutError")
        self.assertIn("降级", result["weather"])
        self.assertLess(elapsed, 0.18)


class GatewayIdempotencyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _run_retry(self, name, idempotent):
        gw = FakeMailGateway(self.root / name, idempotent=idempotent, lose_first_response=True)
        graph, calls = build_retry_graph(gw)
        result = graph.invoke({"delivery_key": DELIVERY_KEY, "subject": "s", "body": "b"})
        return gw, graph, calls, result

    def test_non_idempotent_gateway_duplicates_on_retry(self):
        gw, graph, calls, result = self._run_retry("bad.sqlite", False)
        self.assertEqual(len(calls), 2)
        self.assertEqual(gw.send_calls, 2)
        self.assertEqual(gw.count(DELIVERY_KEY), 2)
        self.assertEqual(len(gw.records(DELIVERY_KEY)), 2)
        self.assertEqual(result["status"], "sent")
        self.assertIs(result["gateway_result"]["duplicate_request"], False)

    def test_idempotent_gateway_dedupes_retry_same_key(self):
        gw, graph, calls, result = self._run_retry("good.sqlite", True)
        self.assertEqual(len(calls), 2)            # 节点仍被重跑两次
        self.assertEqual(gw.send_calls, 2)         # 网关 send 接口也被调两次
        self.assertEqual(gw.count(DELIVERY_KEY), 1) # 但账本只有一条
        self.assertEqual(result["status"], "sent")
        self.assertIs(result["gateway_result"]["duplicate_request"], True)
        self.assertEqual(result["gateway_result"]["ledger_id"], 1)

    def test_idempotency_persists_across_gateway_instances(self):
        db = self.root / "persist.sqlite"
        gw1 = FakeMailGateway(db, idempotent=True)
        r1 = gw1.send(delivery_key="k-1", subject="s", body="b")
        self.assertFalse(r1["duplicate_request"])
        gw2 = FakeMailGateway(db, idempotent=True)   # 新实例/新进程重开同一个 SQLite 账本
        r2 = gw2.send(delivery_key="k-1", subject="s", body="b")
        self.assertTrue(r2["duplicate_request"])
        self.assertEqual(gw2.count("k-1"), 1)
        self.assertEqual(r1["ledger_id"], r2["ledger_id"])

    def test_gateway_lookup_found_after_response_lost(self):
        gw = FakeMailGateway(self.root / "reconcile.sqlite", idempotent=True, lose_first_response=True)
        graph, calls = build_reconcile_graph(gw)
        result = graph.invoke({"delivery_key": "k-unknown", "subject": "s", "body": "b"})
        self.assertEqual(calls, ["send_once"])
        self.assertEqual(gw.send_calls, 1)
        self.assertEqual(gw.count("k-unknown"), 1)
        self.assertEqual(result["status"], "sent")
        self.assertEqual(result["resolution"], "gateway_lookup_found")
        self.assertEqual(result["sent_record"]["ledger_id"], 1)

    def test_reconcile_not_found_marks_not_sent_confirmed(self):
        class LostBeforeCommitGateway:
            def __init__(self): self.send_calls = 0
            def send(self, **kwargs):
                self.send_calls += 1
                raise GatewayResponseLost("模拟提交前失败、账本没有记录")
            def lookup(self, key): return None

        gw = LostBeforeCommitGateway()
        graph, calls = build_reconcile_graph(gw)
        result = graph.invoke({"delivery_key": "k-missing", "subject": "s", "body": "b"})
        self.assertEqual(gw.send_calls, 1)
        self.assertEqual(result["status"], "not_sent_confirmed")
        self.assertEqual(result["resolution"], "gateway_lookup_not_found")
        self.assertIsNone(result.get("sent_record"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
