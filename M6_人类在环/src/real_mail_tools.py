"""M6 真实邮件 chat 的发邮件工具：收件人固定、审批 interrupt、策略检查、可信哈希校验、真实/本地发送。

模型只能看到 `send_email_to_me(subject, body)`；收件人由受信配置/发送器决定（不能由模型填写）。
审批策略（SQLite 持久化，按 user_id）：
  ask            调用 interrupt(payload) 暂停，恢复值 choice: y 同意本次 / n 拒绝本次 / A 同意并写成 always_approve；
  always_approve 直接批准发送（新会话自动同意）；
  always_reject  直接拒绝、零外发。
恢复后从工具开头重跑：interrupt 前只有读策略/构造草稿/算哈希，没有发送副作用；真正发送在 interrupt 返回且校验通过之后。
"""
import json
from pathlib import Path
from typing import Any

from langchain.tools import tool
from langgraph.types import interrupt

from approval_policy import ApprovalPolicyStore
from mail_lab import canonical_draft_hash, now_iso


def _append_audit(audit_path: Path, record: dict[str, Any]) -> None:
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    with audit_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def build_send_email_tool(*, user_id: str, policy_store: ApprovalPolicyStore, sender: Any, audit_path: Path | str):
    """为受信 user_id 构造 send_email_to_me 工具；sender 可为 SMTPSender 或 LocalFileSender。"""
    audit_path = Path(audit_path)
    recipient = sender.recipient

    @tool
    def send_email_to_me(subject: str, body: str) -> str:
        """把一封邮件发送到当前用户已配置的邮箱（收件人固定，由受信配置决定，模型不能指定 to）。

        用户明确要求把天气/空气质量等结果发送邮件时使用：subject 填简洁中文主题，body 填完整中文正文。
        本工具可能触发人工审批：批准后才真实发送；返回 JSON 中包含 status（sent/rejected/send_failed）与
        sent 布尔值，必须如实告诉用户是否已发送，不能把 rejected/send_failed 说成已发送。
        """
        subject = str(subject or "").strip()
        body = str(body or "").strip()
        if not subject or not body:
            return json.dumps({"ok": False, "status": "invalid_draft", "sent": False, "error": "subject 和 body 不能为空"}, ensure_ascii=False)

        current_hash = canonical_draft_hash(recipient, subject, body)
        idempotency_key = f"mail-{current_hash[:16]}"
        policy = policy_store.get(user_id)
        payload = {
            "type": "email_approval_request",
            "to": recipient,
            "subject": subject,
            "body": body,
            "draft_hash": current_hash,
            "idempotency_key": idempotency_key,
            "policy_at_request": policy,
        }

        decision = ""
        reason = ""
        approved_by = ""
        approval_mode = ""

        if policy == "always_approve":
            decision, reason, approved_by, approval_mode = "approve", "persistent_policy_always_approve", f"policy:{user_id}", "policy_always_approve"
        elif policy == "always_reject":
            decision, reason, approved_by, approval_mode = "reject", "persistent_policy_always_reject", f"policy:{user_id}", "policy_always_reject"
        else:  # ask：interrupt 暂停，恢复时工具会从开头重跑，interrupt() 这次返回 raw
            raw = interrupt(payload)
            if not isinstance(raw, dict):
                decision, reason, approved_by, approval_mode = "reject", "invalid_resume_format", user_id, "user_ask"
            else:
                choice = str(raw.get("choice", "")).strip()
                if raw.get("draft_hash") != current_hash:
                    decision, reason, approved_by, approval_mode = "reject", "draft_changed_or_stale_approval", user_id, "user_ask"
                elif raw.get("approved_by") != user_id:
                    decision, reason, approved_by, approval_mode = "reject", "approver_mismatch", str(raw.get("approved_by") or "unknown"), "user_ask"
                elif choice in ("y", "Y"):
                    decision, reason, approved_by, approval_mode = "approve", "user_approved_once", user_id, "user_single_approve"
                elif choice in ("A", "a"):
                    policy_store.set(user_id, "always_approve")   # A：当前批准 + 持久策略始终同意（新会话生效）
                    decision, reason, approved_by, approval_mode = "approve", "user_always_approve", user_id, "user_always_approve"
                elif choice in ("n", "N"):
                    decision, reason, approved_by, approval_mode = "reject", "user_rejected", user_id, "user_ask"
                else:
                    decision, reason, approved_by, approval_mode = "reject", "invalid_choice", user_id, "user_ask"

        sent = False
        send_result: dict[str, Any] = {}
        if decision == "approve":
            send_result = sender.send(subject=subject, body=body, draft_hash=current_hash, idempotency_key=idempotency_key)
            sent = bool(send_result.get("ok"))
        status = "sent" if sent else ("send_failed" if decision == "approve" else "rejected")

        record = {
            "recorded_at": now_iso(),
            "user_id": user_id,
            "type": "email_approval_execution",
            "to": recipient,
            "subject": subject,
            "body_chars": len(body),
            "draft_hash": current_hash,
            "idempotency_key": idempotency_key,
            "decision": decision,
            "reason": reason,
            "approved_by": approved_by,
            "approval_mode": approval_mode,
            "policy_before": policy,
            "policy_after": policy_store.get(user_id),
            "sent": sent,
            "transport": send_result.get("transport"),
            "message_id": send_result.get("message_id"),
            "saved_path": send_result.get("saved_path"),
            "error": send_result.get("error"),
        }
        _append_audit(audit_path, record)

        if sent:
            return json.dumps({"ok": True, "status": "sent", "sent": True, "to": recipient, "subject": subject,
                               "draft_hash": current_hash, "idempotency_key": idempotency_key,
                               "approval_mode": approval_mode, "transport": send_result.get("transport"),
                               "message_id": send_result.get("message_id")}, ensure_ascii=False)
        if decision == "approve":
            return json.dumps({"ok": False, "status": "send_failed", "sent": False, "reason": "send_failed",
                               "error": send_result.get("error"), "to": recipient, "draft_hash": current_hash},
                              ensure_ascii=False)
        return json.dumps({"ok": False, "status": "rejected", "sent": False, "reason": reason,
                           "approval_mode": approval_mode, "to": recipient, "draft_hash": current_hash}, ensure_ascii=False)

    return send_email_to_me
