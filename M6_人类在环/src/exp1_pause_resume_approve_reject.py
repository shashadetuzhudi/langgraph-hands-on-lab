"""M6 实验 1：InMemorySaver 上的 interrupt 暂停 → 批准发送 / 拒绝零外发 / 坏恢复值 / 旧哈希批准。

图：START → draft_email → approval_gate(interrupt) → send_email 或 report_rejected → END
所有“发送”都是本地假发送器：只往 output/fake_outbox_exp1.jsonl 追加审计 JSONL，不接真实邮箱。

运行：在项目根目录执行  cmd /c "run.cmd M6 exp1_pause_resume_approve_reject.py"
"""
import sys
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from mail_lab import build_mail_graph, read_outbox

OUT_DIR = Path(__file__).resolve().parents[1] / "output"
OUTBOX = OUT_DIR / "fake_outbox_exp1.jsonl"


def cfg(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


def reset_file(path: Path) -> None:
    if path.exists():
        path.unlink()


def base_input(subject="晨报：上海今日天气与跑步提示", body="上海今日有阵雨，气温约 8℃，出门建议带伞并注意保暖。", cities=None):
    return {
        "recipient_alias": "self",
        "subject": subject,
        "body": body,
        "cities": cities or ["上海"],
        "sources": ["M6 离线演示：假天气摘要（非实时 API）"],
    }


def pause_and_payload(graph, thread_id: str, init: dict):
    r = graph.invoke(init, cfg(thread_id))
    payload = r["__interrupt__"][0].value
    snap = graph.get_state(cfg(thread_id))
    return r, payload, snap


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    reset_file(OUTBOX)
    graph = build_mail_graph(InMemorySaver(), OUTBOX)

    print("=" * 78)
    print("【1) 暂停：approval_gate 里 interrupt() 把具体待审批内容返回给调用方；此时零外发】")
    r, payload, snap = pause_and_payload(graph, "mail-approve", base_input())
    print("invoke 返回 __interrupt__ 条数:", len(r["__interrupt__"]))
    print("interrupt payload:")
    for k in ("type", "to", "subject", "body", "cities", "sources", "draft_hash", "idempotency_key"):
        print(f"  {k}: {payload.get(k)}")
    print("snapshot.next:", snap.next, "| snapshot.interrupts 数:", len(snap.interrupts))
    print("快照 status:", snap.values.get("status"), "| audit:", snap.values.get("audit"))
    outbox_at_pause = len(read_outbox(OUTBOX))
    print("暂停时 outbox 记录数:", outbox_at_pause)

    print("\n" + "=" * 78)
    print("【2) 批准恢复：Command(resume={'action':'approve','approved_by':'alice','draft_hash':当前草稿哈希})】")
    approve_resume = {"action": "approve", "approved_by": "alice", "draft_hash": payload["draft_hash"]}
    r_ok = graph.invoke(Command(resume=approve_resume), cfg("mail-approve"))
    print("恢复后 status/decision/sent/approved_by/sent_log_id:", {k: r_ok.get(k) for k in ("status", "decision", "sent", "approved_by", "sent_log_id")})
    print("恢复后 audit:", r_ok.get("audit"))
    records1 = read_outbox(OUTBOX)
    print("outbox 记录数:", len(records1))
    rec = records1[0]
    print("审计记录关键字段:")
    for k in ("idempotency_key", "to", "subject", "draft_hash", "approved_hash", "approved_by", "approved_at", "sent_at", "sender"):
        print(f"  {k}: {rec.get(k)}")
    snap_done = graph.get_state(cfg("mail-approve"))
    print("完成后 get_state next:", snap_done.next, "| sent:", snap_done.values.get("sent"))

    print("\n" + "=" * 78)
    print("【3) 拒绝恢复：Command(resume={'action':'reject','rejected_by':'alice','reason':'正文数据不对'}) → 零外发】")
    _, payload_rej, _ = pause_and_payload(graph, "mail-reject", base_input(subject="晨报：待拒绝的草稿", body="这份草稿会被拒绝，不应发送。"))
    before = len(read_outbox(OUTBOX))
    r_rej = graph.invoke(Command(resume={"action": "reject", "rejected_by": "alice", "reason": "正文数据不对"}), cfg("mail-reject"))
    print("拒绝后 status/decision/reason/rejected_by/sent:", {k: r_rej.get(k) for k in ("status", "decision", "reason", "rejected_by", "sent")})
    print("拒绝后 audit:", r_rej.get("audit"))
    after_reject = len(read_outbox(OUTBOX))
    print("outbox 记录数:", before, "→", after_reject)

    print("\n" + "=" * 78)
    print("【4) 坏恢复值：resume 传字符串（不是约定 dict）→ 安全按拒绝处理，零外发】")
    _, payload_bad, _ = pause_and_payload(graph, "mail-bad-resume", base_input(subject="坏恢复值测试", body="坏恢复值不应导致发送。"))
    r_bad = graph.invoke(Command(resume="看起来不错，批准吧"), cfg("mail-bad-resume"))
    print("坏恢复值后 status/decision/reason/sent:", {k: r_bad.get(k) for k in ("status", "decision", "reason", "sent")})

    print("\n" + "=" * 78)
    print("【5) 旧/错哈希批准：恢复值里的 draft_hash 与当前草稿不一致 → draft_hash_mismatch，零外发】")
    _, payload_stale, _ = pause_and_payload(graph, "mail-stale-hash", base_input(subject="旧哈希测试", body="旧哈希不应能批准新内容。"))
    r_stale = graph.invoke(Command(resume={"action": "approve", "approved_by": "alice", "draft_hash": "0" * 64}), cfg("mail-stale-hash"))
    print("错哈希后 status/decision/reason/sent:", {k: r_stale.get(k) for k in ("status", "decision", "reason", "sent")})

    records = read_outbox(OUTBOX)
    ok_pause = (len(r["__interrupt__"]) == 1 and snap.next == ("approval_gate",)
                and len(snap.interrupts) == 1 and payload.get("to") == "demo-self@example.test"
                and outbox_at_pause == 0)
    ok_approve = (r_ok.get("status") == "sent" and r_ok.get("sent") is True and len(records1) == 1
                  and rec.get("approved_hash") == payload["draft_hash"] and rec.get("approved_by") == "alice"
                  and bool(rec.get("approved_at")) and bool(rec.get("sent_at")) and snap_done.next == ())
    ok_reject = (r_rej.get("status") == "rejected" and r_rej.get("sent") is False
                 and r_rej.get("reason") == "正文数据不对" and after_reject == before)
    ok_bad = r_bad.get("status") == "rejected" and r_bad.get("reason") == "invalid_resume_format" and r_bad.get("sent") is False
    ok_stale = r_stale.get("status") == "rejected" and r_stale.get("reason") == "draft_hash_mismatch" and r_stale.get("sent") is False
    ok_outbox = (len(records) == 1 and records[0]["subject"] == "晨报：上海今日天气与跑步提示"
                 and records[0]["idempotency_key"] == rec["idempotency_key"])
    print("\n检查：")
    print("  暂停返回具体 payload、next=('approval_gate',)、零外发 =", "✅" if ok_pause else "❌")
    print("  批准后发送一次、审计含 approved_by/hash/时间 =", "✅" if ok_approve else "❌")
    print("  拒绝分支零外发（outbox 未增加）= ", "✅" if ok_reject else "❌")
    print("  坏恢复值安全拒绝 =", "✅" if ok_bad else "❌", "| 旧/错哈希批准安全拒绝 =", "✅" if ok_stale else "❌")
    print("  全部结束 outbox 仍只有批准的那 1 封 =", "✅" if ok_outbox else "❌")
    return 0 if (ok_pause and ok_approve and ok_reject and ok_bad and ok_stale and ok_outbox) else 1


if __name__ == "__main__":
    raise SystemExit(main())
