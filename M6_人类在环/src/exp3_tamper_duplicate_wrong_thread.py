"""M6 实验 3：批准内容被改 / 错 thread 恢复 / 重复点击批准。

  1) 草稿暂停后，用 update_state 修改 body（模拟草稿在审批期间被改），再用旧 draft_hash 批准
     → approval_gate 重新计算当前草稿哈希，与 draft_email 记录不一致 → 拒绝 draft_modified_after_draft，零外发；
  2) 给另一个 thread_id 发 Command(resume=...) → 不会恢复原 thread；原 pending 仍在、outbox 不变；
  3) 同一 thread 批准并完成后再重复一次相同 resume → 不产生第二封假邮件（状态已 sent，重复恢复无新增发送）。

全部用 InMemorySaver + 本地假 outbox output/fake_outbox_exp3.jsonl；不接真实邮箱。
运行：cmd /c "run.cmd M6 exp3_tamper_duplicate_wrong_thread.py"
"""
import sys
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from mail_lab import build_mail_graph, read_outbox

OUT_DIR = Path(__file__).resolve().parents[1] / "output"
OUTBOX = OUT_DIR / "fake_outbox_exp3.jsonl"


def cfg(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


def base_input(subject, body):
    return {
        "recipient_alias": "self",
        "subject": subject,
        "body": body,
        "cities": ["上海"],
        "sources": ["M6 离线演示：假天气摘要（非实时 API）"],
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if OUTBOX.exists():
        OUTBOX.unlink()
    graph = build_mail_graph(InMemorySaver(), OUTBOX)

    # 1) 审批期间内容被修改
    print("=" * 78)
    print("【1) 暂停后草稿 body 被 update_state 修改，再用旧 draft_hash 批准】")
    c_t = cfg("mail-tamper")
    r_t = graph.invoke(base_input("待审批草稿", "这是审批人看到的原始正文。"), c_t)
    old_hash = r_t["__interrupt__"][0].value["draft_hash"]
    print("暂停时原始正文:", graph.get_state(c_t).values.get("body"))
    print("旧草稿哈希:", old_hash)
    upd = graph.update_state(c_t, {"body": "这是被偷偷篡改后的正文。"})
    snap_t = graph.get_state(c_t)
    print("update_state 后正文:", snap_t.values.get("body"), "| 存储的 draft_hash:", snap_t.values.get("draft_hash"))
    print("update_state 返回的新 checkpoint cfg:", upd.get("configurable", {}).get("checkpoint_id"))
    r_tamper = graph.invoke(Command(resume={"action": "approve", "approved_by": "alice", "draft_hash": old_hash}), c_t)
    print("旧哈希批准结果 status/decision/reason/sent:", {k: r_tamper.get(k) for k in ("status", "decision", "reason", "sent")})
    after_tamper = len(read_outbox(OUTBOX))
    print("outbox 记录数:", after_tamper)

    # 2) 错 thread 恢复
    print("\n" + "=" * 78)
    print("【2) 原批准发给 thread=m.orig；错把 resume 发给 thread=m.other】")
    c_orig = cfg("m.orig")
    r_o = graph.invoke(base_input("错 thread 测试", "这封只在 m.orig 的审批通过后才应发送。"), c_orig)
    h_o = r_o["__interrupt__"][0].value["draft_hash"]
    before_wrong = len(read_outbox(OUTBOX))
    c_other = cfg("m.other")
    print("错 thread 恢复前 get_state(m.other): values =", graph.get_state(c_other).values, "| next =", graph.get_state(c_other).next)
    r_wrong = graph.invoke(Command(resume={"action": "approve", "approved_by": "alice", "draft_hash": h_o}), c_other)
    print("把 resume 发给 m.other 后 m.other 的 status:", r_wrong.get("status"), "| 返回 __interrupt__ 数:", len(r_wrong.get("__interrupt__", [])))
    after_wrong = len(read_outbox(OUTBOX))
    print("outbox 记录数:", before_wrong, "→", after_wrong)
    snap_orig = graph.get_state(c_orig)
    print("原 thread m.orig 仍: status =", snap_orig.values.get("status"), "| next =", snap_orig.next, "| interrupts 数 =", len(snap_orig.interrupts))

    # 3) 重复批准 / 重复点击
    print("\n" + "=" * 78)
    print("【3) 正常批准发送一次后，再重复一次相同 resume】")
    c_d = cfg("mail-duplicate")
    r_d = graph.invoke(base_input("重复批准测试", "这封应只被假发送一次。"), c_d)
    h_d = r_d["__interrupt__"][0].value["draft_hash"]
    resume_d = {"action": "approve", "approved_by": "alice", "draft_hash": h_d}
    before_d = len(read_outbox(OUTBOX))
    r_d1 = graph.invoke(Command(resume=resume_d), c_d)
    mid_d = len(read_outbox(OUTBOX))
    r_d2 = graph.invoke(Command(resume=resume_d), c_d)
    after_d = len(read_outbox(OUTBOX))
    print("第一次批准: status/sent =", r_d1.get("status"), "/", r_d1.get("sent"), "| outbox:", before_d, "→", mid_d)
    print("第二次重复: status/sent =", r_d2.get("status"), "/", r_d2.get("sent"), "| outbox:", mid_d, "→", after_d)

    records = read_outbox(OUTBOX)
    ok_tamper = (r_tamper.get("status") == "rejected" and r_tamper.get("reason") == "draft_modified_after_draft"
                 and r_tamper.get("sent") is False and after_tamper == 0)
    ok_wrong = after_wrong == 0 and len(snap_orig.interrupts) == 1 and snap_orig.next == ("approval_gate",)
    ok_dup = (r_d1.get("status") == "sent" and before_d == 0 and mid_d == 1 and after_d == 1
              and r_d2.get("status") == "sent" and bool(records) and records[0].get("subject") == "重复批准测试")
    print("\n检查：")
    print("  篡改后旧哈希批准被拒（draft_modified_after_draft，零发送） =", "✅" if ok_tamper else "❌")
    print("  错 thread 恢复不触碰原 thread、不产生外发 =", "✅" if ok_wrong and len(snap_orig.interrupts) == 1 else "❌")
    print("  重复批准不产生第二封（outbox 仅 +1） =", "✅" if ok_dup else "❌")
    return 0 if (ok_tamper and ok_wrong and ok_dup) else 1


if __name__ == "__main__":
    raise SystemExit(main())
