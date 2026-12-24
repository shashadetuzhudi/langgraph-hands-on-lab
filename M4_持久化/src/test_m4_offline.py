"""M4 离线测试：InMemorySaver 线程记忆、SQLite 跨连接恢复、状态历史、replay/fork。

全部使用确定性假聊天图/计数器图，不调用 LLM、不访问网络；SQLite 文件放临时目录，测完自动清理。
运行：在项目根目录执行  cmd /c "run.cmd M4 test_m4_offline.py"
"""
import sys
import tempfile
import unittest
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver

from exp4_time_travel import build_graph as build_counter_graph
from memory_graph import build_chat_graph

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def cfg(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


class InMemoryThreadTests(unittest.TestCase):
    def setUp(self):
        self.graph = build_chat_graph(InMemorySaver())

    def test_same_thread_remembers_and_counts_turns(self):
        r1 = self.graph.invoke({"messages": [HumanMessage(content="我叫小明")]}, cfg("a"))
        self.assertEqual(r1["turns"], 1)
        self.assertEqual(len(r1["messages"]), 2)

        r2 = self.graph.invoke({"messages": [HumanMessage(content="我叫什么？")]}, cfg("a"))
        self.assertEqual(r2["turns"], 2)
        self.assertEqual([type(m).__name__ for m in r2["messages"]],
                         ["HumanMessage", "AIMessage", "HumanMessage", "AIMessage"])
        self.assertIn("我叫小明", r2["messages"][-1].content)
        self.assertEqual(r2["messages"][0].content, "我叫小明")   # 旧历史被恢复+保留

    def test_different_threads_are_isolated(self):
        self.graph.invoke({"messages": [HumanMessage(content="A 的秘密")]}, cfg("a"))
        rb = self.graph.invoke({"messages": [HumanMessage(content="B 你好")]}, cfg("b"))
        self.assertEqual(rb["turns"], 1)
        self.assertEqual(len(rb["messages"]), 2)
        self.assertNotIn("A 的秘密", str(rb))

    def test_get_state_values_next_checkpoint_id(self):
        self.graph.invoke({"messages": [HumanMessage(content="你好")]}, cfg("state-a"))
        snap = self.graph.get_state(cfg("state-a"))
        self.assertEqual(snap.values["turns"], 1)
        self.assertEqual(len(snap.values["messages"]), 2)
        self.assertEqual(snap.next, ())
        self.assertTrue(snap.config["configurable"].get("checkpoint_id"))
        self.assertEqual(snap.metadata.get("source"), "loop")

    def test_unknown_thread_get_state_empty(self):
        snap = self.graph.get_state(cfg("does-not-exist"))
        self.assertEqual(snap.values, {})

    def test_new_inmemory_saver_cannot_recover_previous_state(self):
        self.graph.invoke({"messages": [HumanMessage(content="旧记忆")]}, cfg("a"))
        fresh = build_chat_graph(InMemorySaver())     # 模拟新进程：新的内存 saver 为空
        self.assertEqual(fresh.get_state(cfg("a")).values, {})
        r = fresh.invoke({"messages": [HumanMessage(content="新问题")]}, cfg("a"))
        self.assertEqual(r["turns"], 1)
        self.assertEqual(len(r["messages"]), 2)
        self.assertNotIn("旧记忆", str(r["messages"]))


class StateHistoryTests(unittest.TestCase):
    def test_history_newest_first_and_has_intermediate_and_final(self):
        graph = build_chat_graph(InMemorySaver())
        c = cfg("history-test")
        graph.invoke({"messages": [HumanMessage(content="第一句")]}, c)
        graph.invoke({"messages": [HumanMessage(content="第二句")]}, c)
        latest = graph.get_state(c)
        history = list(graph.get_state_history(c))
        self.assertGreater(len(history), 2)
        self.assertEqual(latest.config, history[0].config)
        # 最新在前：step 非递增（允许相同？正常应递减；只断言首项最大且最后有早期状态）
        steps = [s.metadata.get("step") for s in history]
        self.assertEqual(steps[0], max(steps))
        self.assertTrue(any(s.next for s in history))       # 有中间待执行快照
        self.assertTrue(any(s.next == () for s in history)) # 有已结束快照
        self.assertEqual(history[0].values["turns"], 2)


class SqlitePersistenceTests(unittest.TestCase):
    def test_sqlite_persists_across_new_connection(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "m4_test.sqlite"
            with SqliteSaver.from_conn_string(str(db)) as saver1:
                g1 = build_chat_graph(saver1)
                r1 = g1.invoke({"messages": [HumanMessage(content="我叫小明")]}, cfg("sqlite-a"))
                self.assertEqual(r1["turns"], 1)
            self.assertTrue(db.exists())

            # 关闭旧连接后重新打开同一文件，相当于新进程重新挂载 SqliteSaver
            with SqliteSaver.from_conn_string(str(db)) as saver2:
                g2 = build_chat_graph(saver2)
                before = g2.get_state(cfg("sqlite-a"))
                self.assertEqual(before.values.get("turns"), 1)
                self.assertEqual(len(before.values.get("messages", [])), 2)
                r2 = g2.invoke({"messages": [HumanMessage(content="我叫什么？")]}, cfg("sqlite-a"))
                self.assertEqual(r2["turns"], 2)
                self.assertEqual(len(r2["messages"]), 4)
                self.assertIn("我叫小明", r2["messages"][-1].content)

                # 同一数据库里的另一个 thread 是独立的
                rb = g2.invoke({"messages": [HumanMessage(content="另一个人")]}, cfg("sqlite-b"))
                self.assertEqual(rb["turns"], 1)
                self.assertEqual(len(rb["messages"]), 2)
                self.assertNotIn("小明", str(rb["messages"]))

    def test_sqlite_get_state_history_available_after_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "history.sqlite"
            with SqliteSaver.from_conn_string(str(db)) as saver1:
                g1 = build_chat_graph(saver1)
                g1.invoke({"messages": [HumanMessage(content="hi")]}, cfg("h"))
                g1.invoke({"messages": [HumanMessage(content="again")]}, cfg("h"))
            with SqliteSaver.from_conn_string(str(db)) as saver2:
                g2 = build_chat_graph(saver2)
                hist = list(g2.get_state_history(cfg("h")))
                self.assertGreater(len(hist), 2)
                self.assertEqual(hist[0].values["turns"], 2)
                self.assertTrue(all(s.config["configurable"]["thread_id"] == "h" for s in hist))


class TimeTravelTests(unittest.TestCase):
    def test_replay_reexecutes_downstream_and_side_effect_is_not_rolled_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            effect = Path(tmp) / "effect.log"
            graph = build_counter_graph(effect)
            c = cfg("replay")
            original = graph.invoke({"n": 0, "log": []}, c)
            self.assertEqual(original["log"], ["one:n=1", "two:n=2"])
            self.assertEqual(effect.read_text(encoding="utf-8").splitlines(), ["one", "two"])

            history = list(graph.get_state_history(c))
            old = next(s for s in history if s.next == ("two",))
            self.assertEqual(old.values["log"], ["one:n=1"])
            replayed = graph.invoke(None, old.config)
            self.assertEqual(replayed["log"], ["one:n=1", "two:n=2"])
            # 外部副作用追加了第二次 two，没有随 checkpoint 回滚
            self.assertEqual(effect.read_text(encoding="utf-8").splitlines(), ["one", "two", "two"])
            self.assertGreater(len(list(graph.get_state_history(c))), len(history))

    def test_fork_from_old_checkpoint_and_original_branch_remains(self):
        with tempfile.TemporaryDirectory() as tmp:
            effect = Path(tmp) / "fork_effect.log"
            graph = build_counter_graph(effect)
            c = cfg("fork")
            original = graph.invoke({"n": 0, "log": []}, c)
            original_final_cfg = graph.get_state(c).config

            old = next(s for s in graph.get_state_history(c) if s.next == ("two",))
            fork_cfg = graph.update_state(old.config, {"log": ["fork 修改"]})
            fork_state = graph.get_state(fork_cfg)
            self.assertEqual(fork_state.values["log"], ["one:n=1", "fork 修改"])
            self.assertEqual(fork_state.next, ("two",))

            forked_result = graph.invoke(None, fork_cfg)
            self.assertEqual(forked_result["log"], ["one:n=1", "fork 修改", "two:n=2"])
            self.assertEqual(forked_result["n"], 2)
            # fork 只重新执行了下游 two；外部副作用文件为 初始 two + fork 的 two
            self.assertEqual(effect.read_text(encoding="utf-8").splitlines(), ["one", "two", "two"])
            # 原分支最终快照仍可读、内容未被改写
            self.assertEqual(graph.get_state(original_final_cfg).values["log"], original["log"])
            self.assertEqual(graph.get_state(c).values["log"], forked_result["log"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
