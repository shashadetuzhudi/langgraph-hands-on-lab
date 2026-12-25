"""M7 实验 3（最关键）：重试会重跑整个节点，外部副作用必须用稳定幂等键去重。

同一个 send_email 节点，网关第一次调用都模拟：事务提交（写入已发送账本）后抛 GatewayResponseLost（响应丢失）；
节点挂 RetryPolicy(max_attempts=2, retry_on=GatewayResponseLost)，框架会自动重跑节点一次：
  1) 网关非幂等：每次 send 都 INSERT 一条账本 → 重试后账本出现两条（重复发送）。
  2) 网关幂等：send 按 delivery_key 查重，已存在则不再插入直接返回 duplicate_request=True
     → 重试仍用同一 delivery_key，账本只有一条（实际只发送一次）。
关键：delivery_key 在动作前已由输入 State 固定（mail-<draft_hash前16>），重跑不改变它；幂等去重由网关/持久账本做。
（真实 M6 SMTPSender 还没有持久幂等账本/事务 outbox，这里先把原理跑通。）

运行：cmd /c "run.cmd M7 exp3_idempotent_retry.py"
"""
import sys
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy

from gateway import FakeMailGateway, GatewayResponseLost

OUT_DIR = Path(__file__).resolve().parents[1] / "output"
DELIVERY_KEY = "mail-demo-6f2a1c9b4e8d7a30"   # 稳定：真实中由 thread_id + draft_version/hash 生成；动作前已有


class MailState(TypedDict, total=False):
    delivery_key: str
    subject: str
    body: str
    status: str
    gateway_result: dict


def build_graph(gateway: FakeMailGateway):
    calls: list[str] = []

    def send_email(state: MailState) -> dict:
        attempt = len(calls) + 1
        calls.append(f"call#{attempt}")
        # 第一次：网关内部已经 INSERT 账本提交，但这里收到异常；重试会重新执行本节点
        res = gateway.send(delivery_key=state["delivery_key"], subject=state["subject"], body=state["body"])
        return {"status": "sent", "gateway_result": res}

    builder = StateGraph(MailState)
    builder.add_node(
        "send_email",
        send_email,
        retry_policy=RetryPolicy(
            max_attempts=2, initial_interval=0.01, backoff_factor=1.0, max_interval=0.02,
            jitter=False, retry_on=GatewayResponseLost,
        ),
    )
    builder.add_edge(START, "send_email")
    builder.add_edge("send_email", END)
    return builder.compile(), calls


def run_case(label: str, db_name: str, *, idempotent: bool):
    db = OUT_DIR / db_name
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(db) + suffix)
        if p.exists():
            p.unlink()
    gw = FakeMailGateway(db, idempotent=idempotent, lose_first_response=True)
    graph, calls = build_graph(gw)
    init = {"delivery_key": DELIVERY_KEY, "subject": "M7 重试幂等测试", "body": "重试不应重复发送。"}
    result = graph.invoke(init)
    records = gw.records(DELIVERY_KEY)
    print(f"\n【{label}】idempotent={idempotent} lose_first_response=True")
    print("  节点调用轨迹:", calls, "| 调用次数:", len(calls), "| 网关 send 调用次数:", gw.send_calls)
    print("  最终 State.status:", result.get("status"), "| gateway_result:", result.get("gateway_result"))
    print("  账本记录数（按 delivery_key）:", len(records), "| ledger_ids:", [r["ledger_id"] for r in records])
    return result, gw, calls, records


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print("=" * 78)
    print("网关模拟：第一次 send 已在账本提交后抛 response lost；RetryPolicy(max_attempts=2) 自动重跑节点")

    res_bad, gw_bad, calls_bad, rec_bad = run_case("1) 非幂等网关（错误示范）", "m7_ledger_non_idempotent.sqlite", idempotent=False)
    res_ok, gw_ok, calls_ok, rec_ok = run_case("2) 幂等网关（delivery_key 去重）", "m7_ledger_idempotent.sqlite", idempotent=True)

    ok_bad = len(calls_bad) == 2 and len(rec_bad) == 2 and res_bad.get("status") == "sent"
    ok_idem = (
        len(calls_ok) == 2 and len(rec_ok) == 1 and res_ok.get("status") == "sent"
        and res_ok.get("gateway_result", {}).get("duplicate_request") is True
        and rec_ok[0]["delivery_key"] == DELIVERY_KEY
    )
    print("\n" + "=" * 78)
    print("检查：非幂等重试真的重复发了两条（账本2条） =", "✅" if ok_bad else "❌")
    print("      幂等重试账本只 1 条（duplicate_request=True，实际只发一次） =", "✅" if ok_idem else "❌")
    return 0 if (ok_bad and ok_idem) else 1


if __name__ == "__main__":
    raise SystemExit(main())
