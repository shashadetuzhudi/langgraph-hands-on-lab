"""M6 离线测试：interrupt 暂停/恢复、批准/拒绝、坏恢复值、哈希过期、篡改、重复批准、错 thread、SQLite 重开。

全部确定性纯函数 + 本地假 outbox（JSONL 临时文件）；不调用 LLM/网络/真实邮箱。
运行：cmd /c "run.cmd M6 test_m6_offline.py"
"""
import sys
import tempfile
import unittest
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from mail_lab import build_mail_graph, canonical_draft_hash, read_outbox

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE_INPUT = {
    "recipient_alias": "self",
    "subject": "晨报：上海今日天气与跑步提示",
    "body": "上海今日有阵雨，气温约 8℃，出门建议带伞并注意保暖。",
    "cities": ["上海"],
    "sources": ["M6 离线演示：假天气摘要（非实时 API）"],
}


def cfg(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


class MailInterruptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.outbox = Path(self.tmp.name) / "outbox.jsonl"
        self.graph = build_mail_graph(InMemorySaver(), self.outbox)

    def tearDown(self):
        self.tmp.cleanup()

    def pause(self, thread="mail-t1", init=None):
        r = self.graph.invoke(dict(init or BASE_INPUT), cfg(thread))
        payload = r["__interrupt__"][0].value
        return r, payload

    def test_draft_structured_fields_and_hash(self):
        r, payload = self.pause()
        snap = self.graph.get_state(cfg("mail-t1"))
        v = snap.values
        self.assertEqual(v["to"], "demo-self@example.test")
        self.assertEqual(v["subject"], BASE_INPUT["subject"])
        self.assertEqual(v["body"], BASE_INPUT["body"])
        self.assertEqual(v["status"], "pending_approval")
        self.assertEqual(len(v["draft_hash"]), 64)
        self.assertEqual(v["draft_hash"], canonical_draft_hash(v["to"], v["subject"], v["body"]))
        self.assertEqual(v["idempotency_key"], "mail-" + v["draft_hash"][:16])
        self.assertTrue(any("draft_created" in a for a in v["audit"]))
        self.assertEqual(payload["draft_hash"], v["draft_hash"])

    def test_pause_returns_concrete_payload_and_next_node(self):
        r, payload = self.pause()
        self.assertEqual(len(r["__interrupt__"]), 1)
        for key in ("type", "to", "subject", "body", "cities", "sources", "draft_hash", "idempotency_key"):
            self.assertIn(key, payload)
        self.assertEqual(payload["type"], "email_approval_request")
        self.assertEqual(payload["cities"], ["上海"])
        snap = self.graph.get_state(cfg("mail-t1"))
        self.assertEqual(snap.next, ("approval_gate",))
        self.assertEqual(len(snap.interrupts), 1)
        self.assertEqual(snap.interrupts[0].value, payload)
        self.assertEqual(read_outbox(self.outbox), [])

    def test_unknown_recipient_alias_raises(self):
        bad = dict(BASE_INPUT, recipient_alias="not-configured")
        with self.assertRaises(ValueError):
            self.graph.invoke(bad, cfg("mail-bad-alias"))
        self.assertEqual(read_outbox(self.outbox), [])

    def test_approve_sends_fake_email_exactly_once_with_audit(self):
        _, payload = self.pause()
        resume = {"action": "approve", "approved_by": "alice", "draft_hash": payload["draft_hash"]}
        r = self.graph.invoke(Command(resume=resume), cfg("mail-t1"))
        self.assertEqual(r["status"], "sent")
        self.assertIs(r["sent"], True)
        self.assertEqual(r["decision"], "approve")
        self.assertEqual(r["approved_by"], "alice")
        self.assertEqual(r["sent_log_id"], payload["idempotency_key"])
        records = read_outbox(self.outbox)
        self.assertEqual(len(records), 1)
        rec = records[0]
        self.assertEqual(rec["idempotency_key"], payload["idempotency_key"])
        self.assertEqual(rec["to"], "demo-self@example.test")
        self.assertEqual(rec["subject"], BASE_INPUT["subject"])
        self.assertEqual(rec["draft_hash"], payload["draft_hash"])
        self.assertEqual(rec["approved_hash"], payload["draft_hash"])
        self.assertEqual(rec["approved_by"], "alice")
        self.assertTrue(rec["approved_at"])
        self.assertTrue(rec["sent_at"])
        self.assertEqual(rec["sender"], "fake_local_jsonl_sender")
        snap = self.graph.get_state(cfg("mail-t1"))
        self.assertEqual(snap.next, ())
        self.assertIs(snap.values["sent"], True)
        self.assertTrue(any("approval_granted" in a for a in snap.values["audit"]))

    def test_reject_zero_send(self):
        self.pause()
        r = self.graph.invoke(Command(resume={"action": "reject", "rejected_by": "alice", "reason": "正文数据不对"}), cfg("mail-t1"))
        self.assertEqual(r["status"], "rejected")
        self.assertEqual(r["decision"], "reject")
        self.assertIs(r["sent"], False)
        self.assertEqual(r["reason"], "正文数据不对")
        self.assertEqual(r["rejected_by"], "alice")
        self.assertEqual(read_outbox(self.outbox), [])
        self.assertEqual(self.graph.get_state(cfg("mail-t1")).next, ())
        self.assertTrue(any("no_send finalized" in a for a in r["audit"]))

    def test_bad_resume_format_and_invalid_action_rejected(self):
        self.pause(thread="bad-format")
        r1 = self.graph.invoke(Command(resume="看起来不错，批准"), cfg("bad-format"))
        self.assertEqual((r1["status"], r1["reason"], r1["sent"]), ("rejected", "invalid_resume_format", False))
        self.pause(thread="bad-action")
        r2 = self.graph.invoke(Command(resume={"action": "maybe", "approved_by": "alice"}), cfg("bad-action"))
        self.assertEqual((r2["status"], r2["reason"], r2["sent"]), ("rejected", "invalid_action", False))
        self.assertEqual(read_outbox(self.outbox), [])

    def test_wrong_or_missing_hash_approval_rejected(self):
        self.pause(thread="wrong-hash")
        r1 = self.graph.invoke(Command(resume={"action": "approve", "approved_by": "alice", "draft_hash": "0" * 64}), cfg("wrong-hash"))
        self.assertEqual((r1["status"], r1["reason"], r1["sent"]), ("rejected", "draft_hash_mismatch", False))
        self.pause(thread="missing-hash")
        r2 = self.graph.invoke(Command(resume={"action": "approve", "approved_by": "alice"}), cfg("missing-hash"))
        self.assertEqual((r2["status"], r2["reason"], r2["sent"]), ("rejected", "draft_hash_mismatch", False))
        self.assertEqual(read_outbox(self.outbox), [])

    def test_tampered_body_with_old_hash_rejected(self):
        _, payload = self.pause(thread="tamper")
        old_hash = payload["draft_hash"]
        self.graph.update_state(cfg("tamper"), {"body": "这是被篡改后的正文。"})
        r = self.graph.invoke(Command(resume={"action": "approve", "approved_by": "alice", "draft_hash": old_hash}), cfg("tamper"))
        self.assertEqual(r["status"], "rejected")
        self.assertEqual(r["reason"], "draft_modified_after_draft")
        self.assertIs(r["sent"], False)
        self.assertEqual(read_outbox(self.outbox), [])

    def test_duplicate_approval_does_not_send_twice(self):
        _, payload = self.pause(thread="dup")
        resume = {"action": "approve", "approved_by": "alice", "draft_hash": payload["draft_hash"]}
        r1 = self.graph.invoke(Command(resume=resume), cfg("dup"))
        self.assertEqual(r1["status"], "sent")
        self.assertEqual(len(read_outbox(self.outbox)), 1)
        r2 = self.graph.invoke(Command(resume=resume), cfg("dup"))
        self.assertEqual(r2["status"], "sent")
        self.assertIs(r2["sent"], True)
        self.assertEqual(len(read_outbox(self.outbox)), 1)   # 重复恢复没有第二封
        self.assertEqual(self.graph.get_state(cfg("dup")).next, ())

    def test_wrong_thread_resume_does_not_affect_original_or_send(self):
        _, payload = self.pause(thread="orig")
        r_other = self.graph.invoke(Command(resume={"action": "approve", "approved_by": "alice", "draft_hash": payload["draft_hash"]}), cfg("other"))
        # other 是空 thread，收到 resume 只会新起草并停在待审批，不会发送
        self.assertEqual(r_other["status"], "pending_approval")
        self.assertEqual(len(r_other.get("__interrupt__", [])), 1)
        self.assertEqual(read_outbox(self.outbox), [])
        snap_orig = self.graph.get_state(cfg("orig"))
        self.assertEqual(snap_orig.next, ("approval_gate",))
        self.assertEqual(len(snap_orig.interrupts), 1)
        self.assertEqual(snap_orig.values["draft_hash"], payload["draft_hash"])

    def test_sqlite_reopen_restores_same_draft_and_approves_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "mail.sqlite"
            outbox = Path(tmp) / "outbox_sqlite.jsonl"
            with SqliteSaver.from_conn_string(str(db)) as saver1:
                g1 = build_mail_graph(saver1, outbox)
                r1 = g1.invoke(dict(BASE_INPUT), cfg("sqlite-mail"))
                payload = r1["__interrupt__"][0].value
                self.assertEqual(read_outbox(outbox), [])
            with SqliteSaver.from_conn_string(str(db)) as saver2:
                g2 = build_mail_graph(saver2, outbox)
                snap = g2.get_state(cfg("sqlite-mail"))
                self.assertEqual(snap.next, ("approval_gate",))
                self.assertEqual(len(snap.interrupts), 1)
                self.assertEqual(snap.interrupts[0].value, payload)
                self.assertEqual(snap.values["draft_hash"], payload["draft_hash"])
                r2 = g2.invoke(Command(resume={"action": "approve", "approved_by": "alice", "draft_hash": payload["draft_hash"]}), cfg("sqlite-mail"))
                self.assertEqual(r2["status"], "sent")
                records = read_outbox(outbox)
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]["approved_hash"], payload["draft_hash"])
                self.assertEqual(g2.get_state(cfg("sqlite-mail")).next, ())


if __name__ == "__main__":
    unittest.main(verbosity=2)
