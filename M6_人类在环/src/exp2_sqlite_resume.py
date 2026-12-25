"""M6 实验 2-B（SQLite 恢复进程）：全新进程打开同一 SQLite，恢复同一 thread 的待审批草稿并批准。

验证：
  - 本进程 PID 与进程 A 不同；
  - 恢复出的 interrupt payload 的收件人/主题/正文/draft_hash 与暂停时一致（同一草稿，不是新生成）；
  - 恢复前零外发，批准后假发送器只写一条记录，审计含谁/何时/批准哪个 hash。

前置：先运行 exp2_sqlite_pause.py。
运行：cmd /c "run.cmd M6 exp2_sqlite_resume.py"
"""
import os
import sys
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from mail_lab import build_mail_graph, read_outbox

OUT_DIR = Path(__file__).resolve().parents[1] / "output"
DB_PATH = OUT_DIR / "m6_mail_cross.sqlite"
OUTBOX = OUT_DIR / "fake_outbox_cross_process.jsonl"
THREAD = {"configurable": {"thread_id": "mail-cross-process"}}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if not DB_PATH.exists():
        print("找不到 SQLite 文件，请先运行 exp2_sqlite_pause.py")
        return 1

    print(f"[进程 B pid={os.getpid()}] 打开已有 SQLite: output/{DB_PATH.name}")
    with SqliteSaver.from_conn_string(str(DB_PATH)) as saver:
        graph = build_mail_graph(saver, OUTBOX)

        snap_before = graph.get_state(THREAD)
        print("恢复后、未 resume 时 snapshot:")
        print("  status:", snap_before.values.get("status"), "| next:", snap_before.next, "| interrupts 数:", len(snap_before.interrupts))
        print("  sent:", snap_before.values.get("sent"), "| outbox 记录数:", len(read_outbox(OUTBOX)))
        if not snap_before.interrupts:
            print("该 thread 没有待审批 interrupt（可能已被恢复过），退出")
            return 1
        payload = snap_before.interrupts[0].value
        print("恢复出的待审批内容（与进程 A 暂停时的同一草稿）:")
        for k in ("to", "subject", "body", "draft_hash", "idempotency_key"):
            print(f"  {k}: {payload.get(k)}")

        before = read_outbox(OUTBOX)
        resume = {"action": "approve", "approved_by": "alice", "draft_hash": payload["draft_hash"]}
        result = graph.invoke(Command(resume=resume), THREAD)
        after = read_outbox(OUTBOX)
        snap_after = graph.get_state(THREAD)
        print("\n批准恢复后:")
        print("  status/decision/sent/approved_by:", {k: result.get(k) for k in ("status", "decision", "sent", "approved_by")})
        print("  outbox 记录数:", len(before), "→", len(after))
        rec = after[-1] if after else {}
        print("  审计记录: approved_by=", rec.get("approved_by"), "| approved_hash=", rec.get("approved_hash"),
              "| approved_at=", rec.get("approved_at"), "| sent_at=", rec.get("sent_at"))
        print("  完成后 next:", snap_after.next, "| sent:", snap_after.values.get("sent"))

        ok = (
            len(before) == 0 and len(after) == 1
            and result.get("status") == "sent" and result.get("sent") is True
            and result.get("approved_by") == "alice"
            and rec.get("approved_hash") == payload["draft_hash"]
            and rec.get("to") == "demo-self@example.test"
            and "跨进程审批" in rec.get("subject", "")
            and snap_after.next == () and snap_after.values.get("sent") is True
        )
    print("\n检查：新进程恢复同一草稿、批准后仅假发送一次、审计含批准人/哈希/时间 =", "✅" if ok else "❌")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
