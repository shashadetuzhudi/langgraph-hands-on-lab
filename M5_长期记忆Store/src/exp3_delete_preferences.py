"""M5 实验 3：长期记忆可删除 —— 用户要求“忘掉我的偏好”后，Store 中记录真正被删除。

流程：alice 在 thread-1 明确设置偏好 → thread-2 读取存在 → thread-3 删除 → thread-4 读取为空。
说明：Store 本身不会自动管理生命周期/遗忘权；“可删除/可纠正/可审计”需要应用层明确操作与权限。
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
    graph = build_store_graph(checkpointer=InMemorySaver(), store=store)
    pref = {"default_city": "杭州", "acceptable_temp_c": [12, 26], "likes_outdoor_running": True}

    graph.invoke({"action": "save_explicit", "user_id": "alice", "preference": pref}, cfg("alice-t1"))
    before = graph.invoke({"action": "read", "user_id": "alice"}, cfg("alice-t2"))
    print("删除前读取:", before["reply"])
    print("  Store item exists:", store.get(("alice", "preferences"), "profile") is not None)

    deleted = graph.invoke({"action": "delete_preferences", "user_id": "alice"}, cfg("alice-t3"))
    print("\n用户请求忘记偏好（delete_preferences）:", deleted["reply"])
    after = graph.invoke({"action": "read", "user_id": "alice"}, cfg("alice-t4"))
    print("删除后读取:", after["reply"])

    item_gone = store.get(("alice", "preferences"), "profile") is None
    ok = before["retrieved"] is not None and deleted["retrieved"] is None and after["retrieved"] is None and item_gone
    print("\n检查：删除前存在、删除后读取为空且 Store 记录消失 =", "✅" if ok else "❌")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
