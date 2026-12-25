"""M6 实验 2-A（SQLite 暂停进程）：真实进程里 draft_email → approval_gate(interrupt) 后退出。

本进程只负责生成草稿并停在待审批；不发送任何邮件。
SQLite 文件：M6_人类在环/output/m6_mail_cross.sqlite
假 outbox：M6_人类在环/output/fake_outbox_cross_process.jsonl
下一步：另起全新进程运行 exp2_sqlite_resume.py，从同一 thread 恢复并批准。
"""
import os
import sys
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver

from mail_lab import build_mail_graph, read_outbox

OUT_DIR = Path(__file__).resolve().parents[1] / "output"
DB_PATH = OUT_DIR / "m6_mail_cross.sqlite"
OUTBOX = OUT_DIR / "fake_outbox_cross_process.jsonl"
THREAD = {"configurable": {"thread_id": "mail-cross-process"}}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(DB_PATH) + suffix)
        if p.exists():
            p.unlink()
    if OUTBOX.exists():
        OUTBOX.unlink()

    init = {
        "recipient_alias": "self",
        "subject": "晨报：上海今日天气与跑步提示（跨进程审批）",
        "body": "上海今日有阵雨，气温约 8℃，体感湿冷，出门建议带伞并注意保暖。",
        "cities": ["上海"],
        "sources": ["M6 离线演示：假天气摘要（非实时 API）"],
    }
    print(f"[进程 A pid={os.getpid()}] 生成草稿并在 approval_gate 暂停（SQLite: output/{DB_PATH.name}）")
    with SqliteSaver.from_conn_string(str(DB_PATH)) as saver:
        graph = build_mail_graph(saver, OUTBOX)
        result = graph.invoke(init, THREAD)
        payload = result["__interrupt__"][0].value
        snap = graph.get_state(THREAD)
        print("__interrupt__ 条数:", len(result["__interrupt__"]))
        print("待审批 payload:")
        for k in ("type", "to", "subject", "body", "cities", "sources", "draft_hash", "idempotency_key"):
            print(f"  {k}: {payload.get(k)}")
        print("snapshot.next:", snap.next, "| interrupts 数:", len(snap.interrupts), "| status:", snap.values.get("status"))
        print("本进程退出前 outbox 记录数:", len(read_outbox(OUTBOX)))
    print("进程 A 结束；下一步用全新进程运行 exp2_sqlite_resume.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
