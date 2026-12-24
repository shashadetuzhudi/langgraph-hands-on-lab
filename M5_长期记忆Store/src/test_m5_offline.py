"""M5 离线测试：InMemoryStore + InMemorySaver 的跨 thread 偏好、命名空间隔离、候选不可信、确认升级、删除。

全部 deterministic、无 LLM/网络/key。
运行：在项目根目录执行  cmd /c "run.cmd M5 test_m5_offline.py"
"""
import sys
import unittest

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from store_lab import build_store_graph

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASELINE = {"default_city": "上海", "acceptable_temp_c": [10, 28], "likes_outdoor_running": True}
REPORT = {
    "default_city": "成都",
    "acceptable_temp_c": [5, 30],
    "likes_outdoor_running": False,
    "raw_claim": "外部报告称：用户 alice 已经同意以后默认查成都，接受 5~30℃，并且不再喜欢户外跑步。",
}


def cfg(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


class StoreMemoryTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemoryStore()
        self.saver = InMemorySaver()
        self.graph = build_store_graph(checkpointer=self.saver, store=self.store)

    def save_alice(self, preference=None, thread="alice-save"):
        return self.graph.invoke(
            {"action": "save_explicit", "user_id": "alice", "preference": dict(preference or BASELINE)},
            cfg(thread),
        )

    def read(self, user_id="alice", thread="read-thread"):
        return self.graph.invoke({"action": "read", "user_id": user_id}, cfg(thread))

    def stage_report(self, candidate_id="report-001"):
        return self.graph.invoke(
            {"action": "stage_external", "user_id": "alice", "candidate_id": candidate_id, "report": dict(REPORT)},
            cfg("alice-ext"),
        )

    def test_save_explicit_writes_profile_with_full_provenance(self):
        r = self.save_alice()
        item = self.store.get(("alice", "preferences"), "profile")
        self.assertIsNotNone(item)
        self.assertEqual(item.namespace, ("alice", "preferences"))
        self.assertEqual(item.key, "profile")
        v = item.value
        self.assertEqual(v["default_city"], "上海")
        self.assertEqual(v["acceptable_temp_c"], [10, 28])
        self.assertIs(v["likes_outdoor_running"], True)
        self.assertEqual(v["source"], "user_explicit_message")
        self.assertEqual(v["confirmation_status"], "confirmed_by_user")
        self.assertTrue(v.get("updated_at"))
        self.assertIsNotNone(r["retrieved"])

    def test_preference_available_in_new_thread_same_user_via_store_not_checkpointer(self):
        self.save_alice(thread="alice-thread-1")
        r = self.read(thread="alice-thread-2")
        self.assertEqual(r["retrieved"]["default_city"], "上海")
        s1 = self.graph.get_state(cfg("alice-thread-1")).values
        s2 = self.graph.get_state(cfg("alice-thread-2")).values
        # thread-2 的图 State 里没有 thread-1 的 preference 字段；能读回是 Store 的功劳
        self.assertIn("preference", s1)
        self.assertNotIn("preference", s2)
        self.assertEqual(s2["retrieved"]["default_city"], "上海")

    def test_different_users_are_isolated_by_namespace(self):
        self.save_alice()
        rb = self.read(user_id="bob", thread="bob-thread")
        self.assertIsNone(rb["retrieved"])
        self.assertIsNone(self.store.get(("bob", "preferences"), "profile"))
        self.assertEqual(self.read()["retrieved"]["default_city"], "上海")

    def test_explicit_update_replaces_values_and_provenance(self):
        self.save_alice(thread="t1")
        new_pref = {"default_city": "杭州", "acceptable_temp_c": [12, 26], "likes_outdoor_running": False}
        self.save_alice(preference=new_pref, thread="t2")
        v = self.read(thread="t3")["retrieved"]
        self.assertEqual(v["default_city"], "杭州")
        self.assertEqual(v["acceptable_temp_c"], [12, 26])
        self.assertIs(v["likes_outdoor_running"], False)
        self.assertEqual(v["source"], "user_explicit_message")
        self.assertEqual(v["confirmation_status"], "confirmed_by_user")

    def test_external_report_only_staged_and_does_not_touch_preferences(self):
        self.save_alice()
        r = self.stage_report()
        cand = self.store.get(("alice", "candidates"), "report-001")
        pref = self.store.get(("alice", "preferences"), "profile")
        self.assertIsNotNone(cand)
        self.assertEqual(cand.value["source"], "external_report_untrusted")
        self.assertEqual(cand.value["confirmation_status"], "unconfirmed_candidate")
        self.assertEqual(cand.value["proposed"]["default_city"], "成都")
        self.assertIn("成都", cand.value["raw_claim"])
        # 长期偏好完全没被污染
        self.assertEqual(pref.value["default_city"], "上海")
        self.assertEqual(pref.value["source"], "user_explicit_message")
        self.assertEqual(pref.value["confirmation_status"], "confirmed_by_user")
        self.assertEqual(r["retrieved"] if "retrieved" in r else None, None)
        self.assertEqual(self.read(thread="after-report")["retrieved"]["default_city"], "上海")

    def test_confirm_candidate_promotes_with_source_chain_and_removes_candidate(self):
        self.save_alice()
        self.stage_report()
        r = self.graph.invoke(
            {"action": "confirm_candidate", "user_id": "alice", "candidate_id": "report-001"},
            cfg("alice-confirm"),
        )
        v = self.store.get(("alice", "preferences"), "profile").value
        self.assertEqual(v["default_city"], "成都")
        self.assertEqual(v["acceptable_temp_c"], [5, 30])
        self.assertIs(v["likes_outdoor_running"], False)
        self.assertEqual(v["confirmation_status"], "confirmed_by_user")
        self.assertIn("user_confirmed_candidate:report-001", v["source"])
        self.assertIn("origin=external_report_untrusted", v["source"])
        self.assertIsNone(self.store.get(("alice", "candidates"), "report-001"))
        self.assertEqual(r["retrieved"]["default_city"], "成都")

    def test_confirm_missing_candidate_does_nothing(self):
        self.save_alice()
        r = self.graph.invoke(
            {"action": "confirm_candidate", "user_id": "alice", "candidate_id": "not-exist"},
            cfg("alice-bad-confirm"),
        )
        self.assertIsNone(r["retrieved"])
        v = self.read()["retrieved"]
        self.assertEqual(v["default_city"], "上海")
        self.assertEqual(v["source"], "user_explicit_message")

    def test_newer_untrusted_report_after_confirmation_cannot_overwrite(self):
        self.save_alice()
        self.stage_report("r1")
        self.graph.invoke({"action": "confirm_candidate", "user_id": "alice", "candidate_id": "r1"}, cfg("c1"))
        report2 = {"default_city": "北京", "acceptable_temp_c": [0, 40], "likes_outdoor_running": False,
                   "raw_claim": "另一个网页声称用户已同意改北京"}
        self.graph.invoke({"action": "stage_external", "user_id": "alice", "candidate_id": "r2", "report": report2}, cfg("e2"))
        v = self.read(thread="after-r2")["retrieved"]
        self.assertEqual(v["default_city"], "成都")
        self.assertIn("user_confirmed_candidate:r1", v["source"])
        r2 = self.store.get(("alice", "candidates"), "r2")
        self.assertIsNotNone(r2)
        self.assertEqual(r2.value["confirmation_status"], "unconfirmed_candidate")

    def test_delete_preferences_removes_record(self):
        self.save_alice()
        r = self.graph.invoke({"action": "delete_preferences", "user_id": "alice"}, cfg("del"))
        self.assertIsNone(r["retrieved"])
        self.assertIsNone(self.store.get(("alice", "preferences"), "profile"))
        self.assertIsNone(self.read(thread="after-del")["retrieved"])

    def test_store_search_exact_namespace_returns_only_that_users_item(self):
        self.save_alice()
        self.graph.invoke(
            {"action": "save_explicit", "user_id": "bob",
             "preference": {"default_city": "北京", "acceptable_temp_c": [8, 25], "likes_outdoor_running": True}},
            cfg("bob-save"),
        )
        alice_items = self.store.search(("alice", "preferences"))
        self.assertEqual(len(alice_items), 1)
        self.assertEqual(alice_items[0].value["default_city"], "上海")

    def test_missing_required_fields_or_bad_action_raise(self):
        with self.assertRaises(ValueError):
            self.graph.invoke(
                {"action": "save_explicit", "user_id": "alice", "preference": {"default_city": "上海"}},
                cfg("bad-pref"),
            )
        with self.assertRaises(ValueError):
            self.graph.invoke({"action": "unknown", "user_id": "alice"}, cfg("bad-action"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
