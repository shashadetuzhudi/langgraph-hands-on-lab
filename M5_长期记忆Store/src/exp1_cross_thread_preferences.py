"""M5 实验 1：Checkpointer + InMemoryStore —— 用户在一个 thread 设的长期偏好，新 thread 仍能取回；不同用户隔离。

关键对照：
  - Checkpointer 按 thread_id 保存对话状态：alice-thread-1 与 alice-thread-2 是两个不同的 State 槽位；
  - Store 按命名空间 (user_id, "preferences") 保存长期偏好：同一 user_id 的新 thread 也能读到；
  - 换 user_id="bob" 读不到 alice 的偏好（命名空间隔离）。

运行：在项目根目录执行  cmd /c "run.cmd M5 exp1_cross_thread_preferences.py"
"""
import sys

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from store_lab import build_store_graph

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def cfg(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


def main() -> int:
    store = InMemoryStore()
    checkpointer = InMemorySaver()
    graph = build_store_graph(checkpointer=checkpointer, store=store)

    # 1) 用户 alice 在 thread-1 里明确设置长期偏好
    preference = {"default_city": "上海", "acceptable_temp_c": [10, 28], "likes_outdoor_running": True}
    r_save = graph.invoke(
        {"action": "save_explicit", "user_id": "alice", "preference": preference},
        cfg("alice-thread-1"),
    )
    print("【alice-thread-1】用户明确设置偏好:", preference)
    print("  节点回复:", r_save["reply"])
    print("  写入的长期记录:", r_save["retrieved"])

    # 2) 新开一个 thread（thread_id 不同，checkpointer 的 State 独立），同一 alice 仍能从 Store 读回
    r_read = graph.invoke({"action": "read", "user_id": "alice"}, cfg("alice-thread-2"))
    print("\n【alice-thread-2（全新 thread）】读取长期偏好:")
    print("  节点回复:", r_read["reply"])
    print("  retrieved:", r_read["retrieved"])

    # 3) 不同用户命名空间隔离
    r_bob = graph.invoke({"action": "read", "user_id": "bob"}, cfg("bob-thread-1"))
    print("\n【bob-thread-1】不同用户读取:")
    print("  节点回复:", r_bob["reply"])
    print("  retrieved:", r_bob["retrieved"])

    # 4) 看看 checkpointer 里两个 alice thread 的 State 差异：thread-2 没有 thread-1 的 preference
    state_t1 = graph.get_state(cfg("alice-thread-1")).values
    state_t2 = graph.get_state(cfg("alice-thread-2")).values
    print("\nCheckpointer 视角：")
    print("  alice-thread-1 State keys:", sorted(state_t1.keys()))
    print("  alice-thread-2 State keys:", sorted(state_t2.keys()))
    print("  → thread-2 的图 State 里没有 thread-1 的 preference 字段，却仍从 Store 读到了偏好。")

    # 5) 直接看 Store 的命名空间/键/值
    item = store.get(("alice", "preferences"), "profile")
    print("\nStore 直接查看 (alice, preferences)/profile:")
    print("  namespace =", item.namespace, "| key =", item.key)
    print("  value =", item.value)

    remembered = bool(r_read["retrieved"] and r_read["retrieved"].get("default_city") == "上海")
    fields_ok = bool(r_read["retrieved"]
                     and r_read["retrieved"].get("acceptable_temp_c") == [10, 28]
                     and r_read["retrieved"].get("likes_outdoor_running") is True
                     and r_read["retrieved"].get("confirmation_status") == "confirmed_by_user"
                     and r_read["retrieved"].get("source") == "user_explicit_message")
    bob_none = r_bob["retrieved"] is None
    state_proof = "preference" in state_t1 and "preference" not in state_t2
    print("\n检查：新 thread 读回 alice 偏好 =", "✅" if remembered and fields_ok else "❌",
          "| bob 读不到 =", "✅" if bob_none else "❌",
          "| 跨 thread 靠 Store 而非 checkpointer State =", "✅" if state_proof else "❌")
    return 0 if (remembered and fields_ok and bob_none and state_proof) else 1


if __name__ == "__main__":
    raise SystemExit(main())
