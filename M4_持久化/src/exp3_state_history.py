"""M4 实验 3：get_state / get_state_history —— 看清每次调用产生了哪些 State 快照。

一个 thread 连续两轮后：
  - get_state(cfg)          → 最新快照（values / next / metadata / checkpoint_id）
  - get_state_history(cfg)  → 该 thread 的全部历史快照，返回顺序是「最新在前」
一次 invoke 往往产生不止一个 checkpoint（输入边界、每个 super-step 之后等），
所以两轮对话看到的历史快照数 > 2。具体数量随版本/图结构略有差异，以实测为准。

运行：在项目根目录执行  cmd /c "run.cmd M4 exp3_state_history.py"
"""
import sys

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from memory_graph import build_chat_graph, summarize_messages

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def main() -> int:
    graph = build_chat_graph(InMemorySaver())
    cfg = {"configurable": {"thread_id": "history-demo"}}

    graph.invoke({"messages": [HumanMessage(content="第一句话")]}, cfg)
    graph.invoke({"messages": [HumanMessage(content="第二句话")]}, cfg)

    print("== 最新快照 get_state(cfg) ==")
    latest = graph.get_state(cfg)
    print("turns:", latest.values.get("turns"))
    print("messages:", summarize_messages(latest.values.get("messages", [])))
    print("next（下一步待执行节点；空元组=已结束）:", latest.next)
    print("metadata:", latest.metadata)
    print("checkpoint_id:", latest.config.get("configurable", {}).get("checkpoint_id"))
    print("created_at:", latest.created_at)

    print("\n== 历史快照 get_state_history(cfg)（最新在前）==")
    history = list(graph.get_state_history(cfg))
    print("历史快照数量:", len(history))
    print("顺序   step  source   next                 turns  msg数  最后一条消息")
    for i, snap in enumerate(history):
        msgs = snap.values.get("messages", [])
        last = str(msgs[-1].content)[:34] if msgs else "-"
        ckpt = snap.config.get("configurable", {}).get("checkpoint_id", "")[-8:]
        print(f"{i:>3}   {str(snap.metadata.get('step')):>4}  {str(snap.metadata.get('source')):<8} "
              f"{str(snap.next):<20} {str(snap.values.get('turns')):>5}  {len(msgs):>4}    {last}  [{ckpt}]")

    checks = {
        "最新快照 == 历史第一条": latest.config == history[0].config,
        "最新状态 turns=2、消息 4 条": latest.values.get("turns") == 2 and len(latest.values.get("messages", [])) == 4,
        "存在已结束的快照（next=()）": any(s.next == () for s in history),
        "存在待执行节点的中间快照（next非空）": any(s.next for s in history),
        "inspect 到 checkpoint_id": bool(latest.config.get("configurable", {}).get("checkpoint_id")),
    }
    print("\n检查:")
    for name, ok in checks.items():
        print(f"  {'✅' if ok else '❌'} {name}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
