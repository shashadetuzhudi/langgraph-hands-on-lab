"""M6 真实邮件扩展的离线测试：审批策略持久化、配置解析、SMTP 构造（mock）、本地 .eml、工具策略分支。

不真实联网/发邮件：SMTP_SSL 用 fake 类替换，LocalFileSender 只写临时目录 .eml。
运行：cmd /c "run.cmd M6 test_real_mail_offline.py"
"""
import io
import json
import smtplib
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch

from approval_policy import ApprovalPolicyStore, normalize_policy
from real_email_sender import EmailConfigError, EmailSettings, LocalFileSender, SMTPSender, load_email_settings
from real_mail_tools import build_send_email_tool
import real_email_sender as res

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


class PolicyStoreTests(unittest.TestCase):
    def test_default_is_ask_and_persists_across_instances(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "policies.sqlite"
            p1 = ApprovalPolicyStore(path)
            self.assertEqual(p1.get("alice"), "ask")
            p1.set("alice", "always_approve")
            p1.set("bob", "always_reject")
            p2 = ApprovalPolicyStore(path)   # 新实例/新进程重开
            self.assertEqual(p2.get("alice"), "always_approve")
            self.assertEqual(p2.get("bob"), "always_reject")
            self.assertEqual(p2.get("carol"), "ask")
            p2.set("alice", "ask")
            self.assertEqual(ApprovalPolicyStore(path).get("alice"), "ask")

    def test_invalid_policy_raises_and_aliases_normalize(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = ApprovalPolicyStore(Path(tmp) / "p.sqlite")
            with self.assertRaises(ValueError):
                p.set("alice", "whatever")
            self.assertEqual(normalize_policy("始终同意"), "always_approve")
            self.assertEqual(normalize_policy("ask"), "ask")
            self.assertEqual(normalize_policy("always_reject"), "always_reject")
            self.assertIsNone(normalize_policy("不知道"))


class EmailConfigAndSenderTests(unittest.TestCase):
    def test_example_config_placeholders_are_rejected(self):
        example = Path(__file__).resolve().parents[2] / "config.example.toml"
        with self.assertRaises(EmailConfigError):
            load_email_settings(example)

    def test_valid_config_parses_and_to_defaults_from(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "c.toml"
            cfg.write_text(
                '[email]\nsmtp_host="smtp.example.test"\nsmtp_port=465\nuse_ssl=true\n'
                'from_addr="me@example.test"\npassword="auth-code"\ntimeout=12\n',
                encoding="utf-8",
            )
            s = load_email_settings(cfg)
            self.assertEqual((s.smtp_host, s.smtp_port, s.from_addr, s.to_addr, s.timeout),
                             ("smtp.example.test", 465, "me@example.test", "me@example.test", 12))
            self.assertIs(s.use_ssl, True)

    def test_smtp_sender_builds_message_and_uses_configured_recipient(self):
        settings = EmailSettings(smtp_host="smtp.example.test", smtp_port=465, from_addr="me@example.test",
                                 to_addr="me@example.test", password="auth-code", timeout=7)
        sent = []

        class FakeSMTP:
            def __init__(self, host, port, timeout, context):
                self.host, self.port, self.timeout = host, port, timeout
            def __enter__(self): return self
            def __exit__(self, *exc): return False
            def login(self, user, pwd): self.login_args = (user, pwd)
            def send_message(self, msg):
                sent.append((self.login_args, msg))
                return {}

        with patch.object(res.smtplib, "SMTP_SSL", FakeSMTP):
            out = SMTPSender(settings).send(subject="主题", body="正文内容", draft_hash="a" * 64, idempotency_key="mail-" + "a" * 16)
        self.assertTrue(out["ok"])
        self.assertEqual(out["transport"], "smtp_ssl")
        self.assertTrue(out["message_id"].startswith("<"))
        self.assertEqual(len(sent), 1)
        (login, msg) = sent[0]
        self.assertEqual(login, ("me@example.test", "auth-code"))
        self.assertEqual(msg["To"], "me@example.test")
        self.assertEqual(msg["Subject"], "主题")
        self.assertIn("正文内容", msg.get_content())
        self.assertEqual(msg["X-Idempotency-Key"], "mail-" + "a" * 16)

    def test_smtp_failure_returns_ok_false_without_password(self):
        settings = EmailSettings(smtp_host="smtp.example.test", smtp_port=465, from_addr="me@example.test",
                                 to_addr="me@example.test", password="super-secret-auth-code", timeout=7)

        class FailingSMTP:
            def __init__(self, *a, **k): pass
            def __enter__(self): return self
            def __exit__(self, *exc): return False
            def login(self, user, pwd): raise smtplib.SMTPAuthenticationError(535, b"auth failed")
            def send_message(self, msg): raise AssertionError("should not send")

        with patch.object(res.smtplib, "SMTP_SSL", FailingSMTP):
            out = SMTPSender(settings).send(subject="s", body="b", draft_hash="a" * 64, idempotency_key="mail-x")
        self.assertFalse(out["ok"])
        self.assertEqual(out["transport"], "smtp")
        self.assertIn("SMTPAuthenticationError", out["error"])
        self.assertNotIn("super-secret-auth-code", out["error"])

    def test_local_file_sender_writes_eml(self):
        with tempfile.TemporaryDirectory() as tmp:
            outbox = Path(tmp) / "output" / "local_mail_outbox"
            sender = LocalFileSender(outbox)
            out = sender.send(subject="本地主题", body="本地正文", draft_hash="a" * 64, idempotency_key="mail-" + "a" * 16)
            self.assertTrue(out["ok"])
            self.assertEqual(out["transport"], "local_eml")
            files = list(outbox.glob("*.eml"))
            self.assertEqual(len(files), 1)
            msg = BytesParser(policy=policy.default).parsebytes(files[0].read_bytes())
            self.assertEqual(msg["To"], "demo-self@example.test")
            self.assertEqual(msg["Subject"], "本地主题")
            self.assertIn("本地正文", msg.get_content())


class EmailToolPolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.store = ApprovalPolicyStore(root / "policies.sqlite")
        self.sender = LocalFileSender(root / "output" / "local_outbox")
        self.audit = root / "output" / "audit.jsonl"
        self.tool = build_send_email_tool(user_id="alice", policy_store=self.store, sender=self.sender, audit_path=self.audit)

    def tearDown(self):
        self.tmp.cleanup()

    def test_always_approve_policy_sends_without_interrupt_and_audits(self):
        self.store.set("alice", "always_approve")
        out = json.loads(self.tool.invoke({"subject": "策略主题", "body": "策略正文"}))
        self.assertEqual((out["status"], out["sent"], out["approval_mode"]), ("sent", True, "policy_always_approve"))
        self.assertEqual(len(list((Path(self.tmp.name) / "output" / "local_outbox").glob("*.eml"))), 1)
        rec = json.loads(self.audit.read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual((rec["decision"], rec["reason"], rec["sent"], rec["approval_mode"]),
                         ("approve", "persistent_policy_always_approve", True, "policy_always_approve"))
        self.assertEqual(rec["approved_by"], "policy:alice")
        self.assertEqual(rec["user_id"], "alice")
        self.assertIn("draft_hash", rec)
        self.assertNotIn("body", rec)   # 审计不落正文全文

    def test_always_reject_policy_does_not_send(self):
        self.store.set("alice", "always_reject")
        out = json.loads(self.tool.invoke({"subject": "策略主题", "body": "策略正文"}))
        self.assertEqual((out["status"], out["sent"], out["approval_mode"], out["reason"]),
                         ("rejected", False, "policy_always_reject", "persistent_policy_always_reject"))
        self.assertEqual(list((Path(self.tmp.name) / "output").glob("local_outbox/*.eml")), [])
        rec = json.loads(self.audit.read_text(encoding="utf-8").splitlines()[0])
        self.assertFalse(rec["sent"])
        self.assertEqual(rec["decision"], "reject")

    def test_invalid_empty_draft_returns_invalid_draft(self):
        out = json.loads(self.tool.invoke({"subject": " ", "body": ""}))
        self.assertEqual((out["status"], out["sent"]), ("invalid_draft", False))

    def test_ask_approval_choice_maps_inputs(self):
        from real_mail_chat import ask_approval_choice
        payload = {"to": "demo@example.test", "subject": "s", "body": "b", "draft_hash": "a" * 64, "idempotency_key": "mail-x"}
        for inputs, expected in ((["y"], "y"), (["n"], "n"), (["A"], "A"), (["bad", "Y"], "y")):
            seq = iter(inputs)
            buf = io.StringIO()
            with redirect_stdout(buf):
                got = ask_approval_choice(payload, input_fn=lambda _prompt: next(seq))
            self.assertEqual(got, expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
