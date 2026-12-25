"""M6 真实邮件 chat 的持久化审批策略（按受信 user_id 保存，跨 thread/跨进程有效）。

策略：
  ask            每次邮件发送前都 interrupt 询问（y 本次同意 / n 本次拒绝 / A 始终同意）
  always_approve 始终同意：新开会话/重启后自动批准发送（用户输入 A 后写入）
  always_reject  始终拒绝：自动拒绝、不外发（可通过 /调整审批策略 设置）

存储：标准库 sqlite3，独立于聊天 checkpointer 的 SQLite 文件（output/approval_policies.sqlite）。
"""
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

VALID_POLICIES = ("ask", "always_approve", "always_reject")
POLICY_LABELS = {
    "ask": "每次询问（y 同意 / n 拒绝 / A 始终同意）",
    "always_approve": "始终同意（新会话自动批准发送）",
    "always_reject": "始终拒绝（不发送）",
}
POLICY_ALIASES = {
    "ask": "ask", "每次询问": "ask", "每次": "ask", "询问": "ask",
    "always_approve": "always_approve", "always": "always_approve", "始终同意": "always_approve", "总是同意": "always_approve", "同意": "always_approve",
    "always_reject": "always_reject", "reject": "always_reject", "始终拒绝": "always_reject", "总是拒绝": "always_reject", "拒绝": "always_reject",
}


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def normalize_policy(text: str) -> str | None:
    """把 /调整审批策略 的用户输入映射为内部策略值；未知返回 None。"""
    return POLICY_ALIASES.get(text.strip())


class ApprovalPolicyStore:
    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn:
            with conn:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS approval_policy ("
                    "user_id TEXT PRIMARY KEY, policy TEXT NOT NULL, updated_at TEXT NOT NULL)"
                )

    def _connect(self):
        return sqlite3.connect(str(self.db_path))

    def get(self, user_id: str) -> str:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT policy FROM approval_policy WHERE user_id=?", (user_id,)).fetchone()
        return row[0] if row else "ask"

    def set(self, user_id: str, policy: str) -> str:
        if policy not in VALID_POLICIES:
            raise ValueError(f"未知审批策略：{policy!r}（可用 {VALID_POLICIES}）")
        with closing(self._connect()) as conn:
            with conn:
                conn.execute(
                    "INSERT INTO approval_policy(user_id, policy, updated_at) VALUES (?,?,?) "
                    "ON CONFLICT(user_id) DO UPDATE SET policy=excluded.policy, updated_at=excluded.updated_at",
                    (user_id, policy, now_iso()),
                )
        return policy

    def describe(self, user_id: str) -> str:
        p = self.get(user_id)
        return f"{p}（{POLICY_LABELS[p]}）"
