"""M8 跨章离线集成 pytest：天气正常/缺失/超时、路由、审批、重试+幂等、thread 隔离、Store 隔离。

所有测试用假/纯函数/临时 SQLite，不调 LLM/网络/key。
说明：这是 M8 集成测试，按相对路径加载前面章节的被测模块（不修改历史代码；上一章已公开 M0–M7）。
运行：.venv\\Scripts\\python.exe -m pytest "M8_流式测试与可观测\\src" -q
"""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

ROOT = Path(__file__).resolve().parents[2]
for rel in ("M4_持久化/src", "M5_长期记忆Store/src", "M6_人类在环/src", "M7_可靠性/src", "M8_流式测试与可观测/src"):
    p = str(ROOT / rel)
    if p not in sys.path:
        sys.path.insert(0, p)

from memory_graph import build_chat_graph  # noqa: E402
from store_lab import build_store_graph  # noqa: E402
from mail_lab import build_mail_graph, read_outbox  # noqa: E402
from exp2_timeout_fallback import main_async as timeout_main_async  # noqa: E402
from exp3_idempotent_retry import build_graph as build_retry_graph, DELIVERY_KEY  # noqa: E402
from gateway import FakeMailGateway  # noqa: E402
from weather_rules import advice_route, fetch_weather  # noqa: E402


def cfg(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


# ---------- 天气节点正常 / 缺失 / 超时 + 路由 ----------

def test_weather_normal_and_routes():
    sh = fetch_weather("上海")
    bj = fetch_weather("北京")
    assert sh is not None and sh["condition"] == "阵雨" and sh["temp_c"] == 8
    assert bj is not None and bj["condition"] == "晴" and bj["temp_c"] == 20
    assert advice_route(sh) == "indoor"      # 阵雨 + 低温 + 高湿
    assert advice_route(bj) == "outdoor"
    # 极端但非雨：低温 -> indoor；高湿 -> indoor
    assert advice_route({"condition": "晴", "temp_c": 5, "humidity_pct": 40}) == "indoor"
    assert advice_route({"condition": "多云", "temp_c": 20, "humidity_pct": 90}) == "indoor"


def test_weather_missing_returns_none_and_fallback_route():
    assert fetch_weather("不存在的城市") is None
    assert advice_route(None) == "fallback"


def test_weather_timeout_async_error_handler_fallback():
    result, elapsed = asyncio.run(timeout_main_async())
    assert result["status"] == "degraded"
    assert result["error_type"] == "NodeTimeoutError"
    assert "降级" in result["weather"]
    assert elapsed < 0.18       # 真正 timeout 0.05s，不等慢节点 sleep 0.2s


# ---------- 审批：拒绝零外发 / 批准一次 / 重复批准不重复 ----------

def test_approval_reject_zero_send():
    with tempfile.TemporaryDirectory() as tmp:
        outbox = Path(tmp) / "outbox.jsonl"
        graph = build_mail_graph(InMemorySaver(), outbox)
        c = cfg("m8-reject")
        r = graph.invoke({"recipient_alias": "self", "subject": "s", "body": "b"}, c)
        assert len(r["__interrupt__"]) == 1
        result = graph.invoke(Command(resume={"action": "reject", "rejected_by": "alice", "reason": "no"}), c)
        assert result["status"] == "rejected" and result["sent"] is False
        assert read_outbox(outbox) == []


def test_approval_approve_once_and_duplicate_resume_no_second_send():
    with tempfile.TemporaryDirectory() as tmp:
        outbox = Path(tmp) / "outbox.jsonl"
        graph = build_mail_graph(InMemorySaver(), outbox)
        c = cfg("m8-approve")
        r = graph.invoke({"recipient_alias": "self", "subject": "s", "body": "b"}, c)
        payload = r["__interrupt__"][0].value
        resume = {"action": "approve", "approved_by": "alice", "draft_hash": payload["draft_hash"]}
        r1 = graph.invoke(Command(resume=resume), c)
        assert r1["status"] == "sent" and r1["sent"] is True
        assert len(read_outbox(outbox)) == 1
        assert graph.get_state(c).next == ()
        r2 = graph.invoke(Command(resume=resume), c)   # 重复点击批准
        assert r2["status"] == "sent"
        assert len(read_outbox(outbox)) == 1           # 不重复发送
        rec = read_outbox(outbox)[0]
        assert rec["approved_by"] == "alice" and rec["approved_hash"] == payload["draft_hash"]


# ---------- 重试 + 幂等网关：只记一封 ----------

def test_retry_plus_idempotent_gateway_records_one_email():
    with tempfile.TemporaryDirectory() as tmp:
        gw = FakeMailGateway(Path(tmp) / "ledger.sqlite", idempotent=True, lose_first_response=True)
        graph, calls = build_retry_graph(gw)
        result = graph.invoke({"delivery_key": DELIVERY_KEY, "subject": "s", "body": "b"})
        assert len(calls) == 2                         # 节点因响应丢失被重试一次
        assert gw.send_calls == 2                      # 网关接口也被调两次
        assert gw.count(DELIVERY_KEY) == 1             # 但实际只记一封（幂等去重）
        assert result["status"] == "sent"
        assert result["gateway_result"]["duplicate_request"] is True


# ---------- thread 隔离与 Store namespace 隔离 ----------

def test_different_threads_do_not_share_history():
    graph = build_chat_graph(InMemorySaver())
    graph.invoke({"messages": [HumanMessage(content="A 的秘密")]}, cfg("m8-a"))
    rb = graph.invoke({"messages": [HumanMessage(content="B 你好")]}, cfg("m8-b"))
    assert rb["turns"] == 1 and len(rb["messages"]) == 2
    assert "A 的秘密" not in str(rb["messages"])
    ra2 = graph.invoke({"messages": [HumanMessage(content="还记得吗")]}, cfg("m8-a"))
    assert ra2["turns"] == 2 and "A 的秘密" in str(ra2["messages"])


def test_store_namespace_isolated_per_user():
    store = InMemoryStore()
    graph = build_store_graph(checkpointer=InMemorySaver(), store=store)
    graph.invoke({"action": "save_explicit", "user_id": "alice",
                  "preference": {"default_city": "上海", "acceptable_temp_c": [10, 28], "likes_outdoor_running": True}}, cfg("m8-store-1"))
    # 新 thread 同 alice 从 Store 读回
    r_alice = graph.invoke({"action": "read", "user_id": "alice"}, cfg("m8-store-2"))
    assert r_alice["retrieved"]["default_city"] == "上海"
    r_bob = graph.invoke({"action": "read", "user_id": "bob"}, cfg("m8-store-bob"))
    assert r_bob["retrieved"] is None
