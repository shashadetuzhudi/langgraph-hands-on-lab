"""M7 假邮件网关：SQLite 持久化“已发送账本”，可模拟两类真实故障。

- 非幂等版（idempotent=False）：每调一次 send 就 INSERT 一条账本记录；响应丢失后重试会重复发送（账本两条）。
- 幂等版（idempotent=True）：send 先按 delivery_key 查账本；已存在则不再插入，直接返回已有记录（duplicate_request=True）。
- lose_first_response=True：第一次 send 在【账本事务提交之后】抛 GatewayResponseLost（模拟“已发成功但响应丢失”）；
  后续调用不再抛，正常按幂等/非幂等逻辑处理。
- lookup(delivery_key)：供“结果未知”时查账，不盲重发。
"""
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path


class GatewayResponseLost(Exception):
    """网关已经把邮件记入发送账本，但响应在网络/IPC 层丢失（调用方不知道成功）。"""


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class FakeMailGateway:
    def __init__(self, db_path: Path | str, *, idempotent: bool, lose_first_response: bool = False):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.idempotent = idempotent
        self.lose_first_response = lose_first_response
        self._lost_once = False
        self.send_calls = 0
        with closing(self._connect()) as conn:
            with conn:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS sent_ledger ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, delivery_key TEXT NOT NULL, "
                    "subject TEXT NOT NULL, body TEXT NOT NULL, sent_at TEXT NOT NULL)"
                )

    def _connect(self):
        return sqlite3.connect(str(self.db_path))

    def send(self, *, delivery_key: str, subject: str, body: str) -> dict:
        self.send_calls += 1
        duplicate = False
        row_id = None
        with closing(self._connect()) as conn:
            with conn:  # 事务：插入账本并提交
                if self.idempotent:
                    row = conn.execute(
                        "SELECT id, delivery_key, subject, body, sent_at FROM sent_ledger WHERE delivery_key=? ORDER BY id LIMIT 1",
                        (delivery_key,),
                    ).fetchone()
                    if row is not None:
                        duplicate = True
                        row_id, _, subject0, body0, sent_at0 = row
                    else:
                        cur = conn.execute(
                            "INSERT INTO sent_ledger(delivery_key, subject, body, sent_at) VALUES (?,?,?,?)",
                            (delivery_key, subject, body, now_iso()),
                        )
                        row_id = cur.lastrowid
                else:
                    cur = conn.execute(
                        "INSERT INTO sent_ledger(delivery_key, subject, body, sent_at) VALUES (?,?,?,?)",
                        (delivery_key, subject, body, now_iso()),
                    )
                    row_id = cur.lastrowid

        # 事务已提交之后模拟“响应丢失”：第一次调用抛异常，实际账本已经落了一条
        if self.lose_first_response and not self._lost_once:
            self._lost_once = True
            raise GatewayResponseLost(f"delivery_key={delivery_key} committed but response lost (ledger_id={row_id})")

        return {"ok": True, "delivery_key": delivery_key, "ledger_id": row_id,
                "duplicate_request": duplicate, "transport": "fake_gateway_sqlite"}

    def lookup(self, delivery_key: str) -> dict | None:
        """只读查账：这个 delivery_key 是否已实际发送（无论调用方有没有拿到响应）。"""
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT id, delivery_key, subject, body, sent_at FROM sent_ledger WHERE delivery_key=? ORDER BY id LIMIT 1",
                (delivery_key,),
            ).fetchone()
        if row is None:
            return None
        return {"ledger_id": row[0], "delivery_key": row[1], "subject": row[2], "body": row[3], "sent_at": row[4]}

    def count(self, delivery_key: str | None = None) -> int:
        with closing(self._connect()) as conn:
            if delivery_key is None:
                row = conn.execute("SELECT COUNT(*) FROM sent_ledger").fetchone()
            else:
                row = conn.execute("SELECT COUNT(*) FROM sent_ledger WHERE delivery_key=?", (delivery_key,)).fetchone()
        return int(row[0])

    def records(self, delivery_key: str | None = None) -> list[dict]:
        with closing(self._connect()) as conn:
            if delivery_key is None:
                rows = conn.execute("SELECT id, delivery_key, subject, body, sent_at FROM sent_ledger ORDER BY id").fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, delivery_key, subject, body, sent_at FROM sent_ledger WHERE delivery_key=? ORDER BY id",
                    (delivery_key,),
                ).fetchall()
        return [{"ledger_id": r[0], "delivery_key": r[1], "subject": r[2], "body": r[3], "sent_at": r[4]} for r in rows]
