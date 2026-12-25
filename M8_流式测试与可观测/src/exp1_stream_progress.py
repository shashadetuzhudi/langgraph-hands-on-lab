"""M8 实验 1：流式输出——自定义进度事件(custom) + 节点更新(updates) + State 快照(values)。

图：START → retrieving → judging → awaiting_approval → sent → END
运行：cmd /c "run.cmd M8 exp1_stream_progress.py"
"""
import sys

from stream_pipeline import build_stream_graph


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    graph = build_stream_graph()
    initial = {"city": "上海"}

    print("=" * 78)
    print("【1) stream_mode=['updates','custom']：CLI 同时收进度事件和节点更新】")
    stages = []
    for mode, chunk in graph.stream(initial, stream_mode=["updates", "custom"]):
        if mode == "custom":
            print(f"  [进度 {int(chunk['progress']*100):>3}%] {chunk['stage']:<18} {chunk['message']}")
            stages.append(chunk["stage"])
        else:  # updates
            node, partial = next(iter(chunk.items()))
            print(f"  [节点更新] {node} -> {partial}")

    print("\n" + "=" * 78)
    print("【2) stream_mode='values'：每一步的完整 State 快照】")
    snapshots = list(graph.stream(initial, stream_mode="values"))
    for i, snap in enumerate(snapshots):
        print(f"  snapshot[{i}]: {snap}")
    print("  values 快照数:", len(snapshots))

    final = graph.invoke(initial)
    print("\n" + "=" * 78)
    print("【3) invoke 最终 State】", final)
    ok = (
        stages == ["retrieving", "retrieving", "judging", "judging", "awaiting_approval", "sent"]
        and final.get("status") == "sent"
        and "晨报已发送" in final.get("result", "")
        and len(snapshots) >= 5
    )
    print("\n检查：进度事件顺序 retrieving→judging→awaiting_approval→sent、最终 status=sent =", "✅" if ok else "❌")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
