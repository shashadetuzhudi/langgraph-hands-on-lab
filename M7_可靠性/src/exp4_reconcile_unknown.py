"""M7 实验 4：网关已发送但响应丢失 → 本地状态标 unknown，不盲重发，查账后决定。

流程：
  send_once 调网关（第一次在账本提交后抛 GatewayResponseLost）→ 节点 catch 后返回 status="unknown"
  （不抛异常/不触发自动重试，因为此刻不知道是否真的发送成功；不能直接宣称失败再重发）
  → reconcile 节点只读 gateway.lookup(delivery_key)：
       找到账本记录 → status="sent", resolved_from="gateway_lookup"
       找不到 → status="not_sent_confirmed"（后续可安全用同一 key 重试）
本实验用幂等网关 + lose_first_response=True，send 调用只发生 1 次，查账确认已发送，账本 1 条。

运行：cmd /c "run.cmd M7 exp4_reconcile_unknown.py"
"""
import sys
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from gateway import FakeMailGateway, GatewayResponseLost

OUT_DIR = Path(__file__).resolve().parents[1] / "output"
DB_PATH = OUT_DIR / "m7_ledger_reconcile.sqlite"
DELIVERY_KEY = "mail-reconcile-8a4d2e1f9c7b6033"


class ReconcileState(TypedDict, total=False):
    delivery_key: str
    subject: str
    body: str
    status: str
    error: str
    sent_record: dict | None
    resolution: str


def build_graph(gateway: FakeMailGateway):
    calls: list[str] = []

    def send_once(state: ReconcileState) -> dict:
        calls.append("send_once")
        try:
            res = gateway.send(delivery_key=state["delivery_key"], subject=state["subject"], body=state["body"])
            return {"status": "sent", "sent_record": res}
        except GatewayResponseLost as exc:
            # 关键：不能 return failed / 不能抛异常触发盲目重试；现在真实结果未知
            return {"status": "unknown", "error": f"{type(exc).__name__}: {exc}"}

    def reconcile(state: ReconcileState) -> dict:
        record = gateway.lookup(state["delivery_key"])   # 只读查账
        if record is not None:
            return {"status": "sent", "sent_record": record, "resolution": "gateway_lookup_found"}
        return {"status": "not_sent_confirmed", "resolution": "gateway_lookup_not_found"}

    builder = StateGraph(ReconcileState)
    builder.add_node("send_once", send_once)
    builder.add_node("reconcile", reconcile)
    builder.add_edge(START, "send_once")
    builder.add_edge("send_once", "reconcile")
    builder.add_edge("reconcile", END)
    return builder.compile(), calls


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(DB_PATH) + suffix)
        if p.exists():
            p.unlink()

    gw = FakeMailGateway(DB_PATH, idempotent=True, lose_first_response=True)
    graph, calls = build_graph(gw)
    result = graph.invoke({"delivery_key": DELIVERY_KEY, "subject": "M7 unknown 对账测试", "body": "账本已有则不要盲重发。"})
    records = gw.records(DELIVERY_KEY)

    print("=" * 78)
    print("send_once 收到 GatewayResponseLost → 本地标 unknown；reconcile 只读网关账本")
    print("节点调用轨迹:", calls)
    print("网关 send 调用次数:", gw.send_calls, "| lookup 查到的记录数:", len(records))
    print("最终 State:")
    for k in ("status", "error", "resolution", "sent_record"):
        print(f"  {k}: {result.get(k)}")
    print("账本记录:", records)

    ok = (
        calls == ["send_once"] and gw.send_calls == 1 and len(records) == 1
        and result.get("status") == "sent" and result.get("resolution") == "gateway_lookup_found"
        and result.get("sent_record", {}).get("ledger_id") == records[0]["ledger_id"]
    )
    print("检查：不盲重发（send 只 1 次）、查账确认已发送并收敛为 sent =", "✅" if ok else "❌")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
