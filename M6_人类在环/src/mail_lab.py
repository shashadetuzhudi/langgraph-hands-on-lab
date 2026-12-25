"""M6 核心：带人工审批的假邮件工作流（interrupt / resume / reject / SQLite 恢复）。

图：
    START → draft_email → approval_gate ──approve──→ send_email      → END
                               │
                               └─reject/坏恢复值/哈希不匹配→ report_rejected → END

关键点：
  - `approval_gate` 内调用 `interrupt(payload)` 暂停，把具体待审批内容返回给调用方；
    恢复时 `Command(resume=...)` 会让该节点从头重新执行，`interrupt()` 这次返回恢复值。
    因此 interrupt 之前的代码可能重跑，绝不能在这里做发送等副作用！
  - payload 包含具体收件人、主题、正文、涉及城市/来源、draft_hash、idempotency_key；
    不是只有“继续吗”。
  - 恢复值必须带 action 与 draft_hash；批准时若 draft_hash 与当前草稿不一致（草稿被改/旧批准）
    一律拒绝（stale approval），宁可零外发。
  - `send_email` 是【假邮件发送器】：只往本地 JSONL 文件追加一条审计记录，不接真实邮箱。
    发之前再次校验 decision/approved_hash == draft_hash；state['sent'] 已 True 则跳过，
    保证本图一次批准只尝试一次（最终可靠一次/崩溃恢复幂等是 M7 的事）。

全部纯函数 + 本地假 outbox；不调用 LLM、不联网、不需要 key。
"""
import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict
import operator

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

CHAPTER_DIR = Path(__file__).resolve().parents[1]
DEFAULT_OUTBOX = CHAPTER_DIR / "output" / "fake_outbox.jsonl"

# 本地配置映射：收件人别名 → 假地址（学习阶段不外发真实邮件）
CONTACTS = {
    "self": "demo-self@example.test",
    "reviewer": "demo-reviewer@example.test",
}


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def canonical_draft_hash(to: str, subject: str, body: str) -> str:
    """草稿版本哈希：对规范化 JSON(to,subject,body) 做 SHA-256；任一字段改动都会变。"""
    raw = json.dumps({"to": to, "subject": subject, "body": body}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class MailState(TypedDict, total=False):
    # 输入/草稿字段
    recipient_alias: str
    subject: str
    body: str
    cities: list[str]
    sources: list[str]
    to: str
    draft_hash: str
    idempotency_key: str
    status: str
    # 审批字段
    decision: str            # approve / reject
    reason: str              # 拒绝原因 / 坏恢复值 / 哈希不匹配
    approved_by: str
    approved_hash: str
    approved_at: str
    rejected_by: str
    # 发送字段
    sent: bool
    sent_at: str
    sent_log_id: str
    audit: Annotated[list[str], operator.add]


def draft_email(state: MailState) -> dict[str, Any]:
    """draft_email 只生成结构化草稿：to 从本地 CONTACTS 映射，计算 draft_hash/idempotency_key。"""
    alias = state.get("recipient_alias", "self")
    to = CONTACTS.get(alias)
    if not to:
        raise ValueError(f"未知收件人别名：{alias!r}（可用 {list(CONTACTS)}）")
    subject = state.get("subject") or "（未命名草稿）"
    body = state.get("body") or ""
    h = canonical_draft_hash(to, subject, body)
    return {
        "to": to,
        "subject": subject,
        "body": body,
        "draft_hash": h,
        "idempotency_key": f"mail-{h[:16]}",
        "status": "pending_approval",
        "audit": [f"draft_created hash={h[:12]} idempotency_key=mail-{h[:16]}"],
    }


def approval_gate(state: MailState) -> dict[str, Any]:
    """调用 interrupt 暂停等待人工审批；恢复时本节点会从头重跑，interrupt 返回 resume 值。

    ⚠ interrupt 之前不要做任何副作用（发邮件/写库/扣费）：恢复是从节点开头重新执行。
    """
    # 每次进入本节点都从当前 state 重新计算草稿哈希（恢复会从节点开头重跑）
    current_hash = canonical_draft_hash(state.get("to", ""), state.get("subject", ""), state.get("body", ""))
    payload = {
        "type": "email_approval_request",
        "to": state.get("to"),
        "subject": state.get("subject"),
        "body": state.get("body"),
        "cities": state.get("cities", []),
        "sources": state.get("sources", []),
        "draft_hash": current_hash,
        "idempotency_key": state.get("idempotency_key"),
    }
    raw = interrupt(payload)      # 第一次在这抛 GraphInterrupt；resume 时这里返回恢复值
    at = now_iso()

    # 坏格式/未知动作 → 一律按拒绝处理（安全失败，不外发）
    if not isinstance(raw, dict):
        return {"decision": "reject", "reason": "invalid_resume_format", "audit": [f"approval_rejected reason=invalid_resume_format at={at}"]}
    action = raw.get("action")
    actor = str(raw.get("approved_by") or raw.get("rejected_by") or "unknown")
    if action == "reject":
        reason = str(raw.get("reason") or "user_rejected")
        return {"decision": "reject", "reason": reason, "rejected_by": actor,
                "audit": [f"approval_rejected by={actor} reason={reason} at={at}"]}
    if action != "approve":
        return {"decision": "reject", "reason": "invalid_action", "audit": [f"approval_rejected reason=invalid_action at={at}"]}

    # 审批期间草稿字段被改（state 与 draft_email 记录的草稿版本不一致）→ 安全拒绝
    if current_hash != state.get("draft_hash"):
        return {"decision": "reject", "reason": "draft_modified_after_draft", "approved_by": actor,
                "audit": [f"approval_rejected by={actor} reason=draft_modified_after_draft at={at}"]}

    # 批准必须绑定具体草稿版本哈希：旧批准/草稿被改后哈希不匹配 → 安全拒绝
    if raw.get("draft_hash") != current_hash:
        return {"decision": "reject", "reason": "draft_hash_mismatch", "approved_by": actor,
                "audit": [f"approval_rejected by={actor} reason=draft_hash_mismatch at={at}"]}
    return {"decision": "approve", "approved_by": actor, "approved_hash": current_hash, "approved_at": at,
            "audit": [f"approval_granted by={actor} hash={current_hash[:12]} at={at}"]}


def route_after_approval(state: MailState) -> Literal["send_email", "report_rejected"]:
    """只有明确 approve（经审批节点校验）才去发送；其它一律零外发拒绝分支。"""
    return "send_email" if state.get("decision") == "approve" else "report_rejected"


def _build_mail_graph_nodes(outbox_path: Path):
    outbox_path = Path(outbox_path)

    def send_email(state: MailState) -> dict[str, Any]:
        """假邮件发送器：仅追加本地 JSONL 审计记录；发送前再次校验批准哈希；已 sent 则跳过。"""
        if state.get("sent"):
            return {"status": "already_sent", "audit": ["send_skipped reason=already_sent"]}
        # 双保险：即使被错误路由到这里，也必须当前草稿哈希与批准哈希一致且 decision=approve
        current_hash = canonical_draft_hash(state.get("to", ""), state.get("subject", ""), state.get("body", ""))
        if (state.get("decision") != "approve" or state.get("approved_hash") != current_hash
                or state.get("draft_hash") != current_hash):
            return {"decision": "reject", "reason": "send_blocked_invalid_approval", "status": "blocked",
                    "audit": ["send_blocked reason=invalid_approval"]}
        outbox_path.parent.mkdir(parents=True, exist_ok=True)
        sent_at = now_iso()
        record = {
            "idempotency_key": state.get("idempotency_key"),
            "to": state.get("to"),
            "subject": state.get("subject"),
            "body": state.get("body"),
            "cities": state.get("cities", []),
            "sources": state.get("sources", []),
            "draft_hash": state.get("draft_hash"),
            "approved_hash": state.get("approved_hash"),
            "approved_by": state.get("approved_by"),
            "approved_at": state.get("approved_at"),
            "sent_at": sent_at,
            "sender": "fake_local_jsonl_sender",
        }
        with outbox_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        return {"sent": True, "sent_at": sent_at, "sent_log_id": record["idempotency_key"], "status": "sent",
                "audit": [f"send_attempted via fake_sender key={record['idempotency_key']} at={sent_at}"]}

    return send_email


def report_rejected(state: MailState) -> dict[str, Any]:
    """拒绝/坏恢复值/哈希过期的终端节点：保证零外发，并记录原因。"""
    reason = state.get("reason") or "rejected"
    return {"sent": False, "status": "rejected",
            "audit": [f"no_send finalized reason={reason}"]}


def build_mail_graph(checkpointer=None, outbox_path: Path | None = None):
    """编译邮件审批图；checkpointer 必填用于 interrupt 暂停/恢复（学习时用 InMemorySaver/SqliteSaver）。

    outbox_path 可传入临时路径（测试用），默认 output/fake_outbox.jsonl。
    """
    if checkpointer is None:
        raise ValueError("interrupt 工作流需要 checkpointer（例如 InMemorySaver 或 SqliteSaver）")
    outbox_path = Path(outbox_path) if outbox_path is not None else DEFAULT_OUTBOX
    send_email = _build_mail_graph_nodes(outbox_path)

    builder = StateGraph(MailState)
    builder.add_node("draft_email", draft_email)
    builder.add_node("approval_gate", approval_gate)
    builder.add_node("send_email", send_email)
    builder.add_node("report_rejected", report_rejected)
    builder.add_edge(START, "draft_email")
    builder.add_edge("draft_email", "approval_gate")
    builder.add_conditional_edges("approval_gate", route_after_approval,
                                  {"send_email": "send_email", "report_rejected": "report_rejected"})
    builder.add_edge("send_email", END)
    builder.add_edge("report_rejected", END)
    return builder.compile(checkpointer=checkpointer)


def read_outbox(path: Path) -> list[dict[str, Any]]:
    """读取假 outbox JSONL 为记录列表。"""
    path = Path(path)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
