"""M4 实验 4：时间旅行 —— 从旧 checkpoint 重放（replay）与分叉（fork）。

图很简单：START → one → two → END，每个节点把 n+1 并往 state['log'] 追加一条记录。
额外加一个纯本地的假副作用：每次节点执行都往一个本地日志文件追加一行（模拟“发邮件/写库”）。

要看清两件事：
  1. replay：选择旧 checkpoint（next=('two',)），invoke(None, old.config) 会重新执行 two；
     state 从旧点重新长出来看起来一样，但外部副作用文件会多一行 —— checkpoint 不回滚外部副作用！
  2. fork：从旧 checkpoint update_state(...) 写入一个修改，再从新 checkpoint 继续；
     会开出新分支（只重跑下游 two），原分支的最终快照仍可在历史里查到、没被改写。

运行：在项目根目录执行  cmd /c "run.cmd M4 exp4_time_travel.py"
"""
import operator
import sys
from pathlib import Path
from typing import Annotated, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

CHAPTER_DIR = Path(__file__).resolve().parents[1]
OUT_DIR = CHAPTER_DIR / "output"


class S(TypedDict, total=False):
    n: int
    log: Annotated[list[str], operator.add]


def build_graph(effect_file: Path):
    """每次构建一个独立图/独立 InMemorySaver；effect_file 是模拟的外部副作用日志。"""
    effect_file.parent.mkdir(parents=True, exist_ok=True)
    if effect_file.exists():
        effect_file.unlink()

    def side_effect(tag: str) -> None:
        with effect_file.open("a", encoding="utf-8") as fh:   # 外部副作用：追加本地文件，不会被 checkpoint 回滚
            fh.write(tag + "\n")

    def one(state: S) -> dict:
        n = state.get("n", 0) + 1
        side_effect("one")
        return {"n": n, "log": [f"one:n={n}"]}

    def two(state: S) -> dict:
        n = state.get("n", 0) + 1
        side_effect("two")
        return {"n": n, "log": [f"two:n={n}"]}

    builder = StateGraph(S)
    builder.add_node("one", one)
    builder.add_node("two", two)
    builder.add_edge(START, "one")
    builder.add_edge("one", "two")
    builder.add_edge("two", END)
    return builder.compile(checkpointer=InMemorySaver())


def effect_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    # ======================================================================
    # 1) 重放 replay
    # ======================================================================
    replay_effect = OUT_DIR / "replay_side_effect.log"
    graph = build_graph(replay_effect)
    cfg = {"configurable": {"thread_id": "replay-demo"}}

    original = graph.invoke({"n": 0, "log": []}, cfg)
    print("=" * 78)
    print("【1) 重放 replay】thread=replay-demo")
    print("首次完整运行 state:", original)
    print("首次运行后外部副作用日志:", effect_lines(replay_effect))

    history = list(graph.get_state_history(cfg))
    old = next(s for s in history if s.next == ("two",))
    print("选中旧 checkpoint: step =", old.metadata.get("step"), "| next =", old.next, "| values =", old.values)

    replayed = graph.invoke(None, old.config)     # 从旧 checkpoint 继续：会重新执行待运行的 two
    print("invoke(None, old.config) 重放结果:", replayed)
    print("重放后外部副作用日志:", effect_lines(replay_effect), "（two 出现次数 =", effect_lines(replay_effect).count("two"), "）")
    print("重放后线程最新快照:", graph.get_state(cfg).values)
    print("说明：one 没有再执行（没有新增 one），但 two 被重新执行了一次 → 外部文件多了一行；")
    print("      State 的 log 是从旧点重新长出来的，所以看起来仍只有一条 two；外部副作用却不会回滚。")

    replay_ok = (
        original["log"] == ["one:n=1", "two:n=2"]
        and replayed["log"] == ["one:n=1", "two:n=2"]
        and effect_lines(replay_effect) == ["one", "two", "two"]
        and len(list(graph.get_state_history(cfg))) > len(history)
    )

    # ======================================================================
    # 2) 分叉 fork
    # ======================================================================
    fork_effect = OUT_DIR / "fork_side_effect.log"
    graph2 = build_graph(fork_effect)
    cfg2 = {"configurable": {"thread_id": "fork-demo"}}

    original2 = graph2.invoke({"n": 0, "log": []}, cfg2)
    print("\n" + "=" * 78)
    print("【2) 分叉 fork】thread=fork-demo")
    print("首次完整运行 state:", original2)
    print("首次运行后外部副作用日志:", effect_lines(fork_effect))
    original_final = graph2.get_state(cfg2).config         # 记住原分支最终快照的位置

    history2 = list(graph2.get_state_history(cfg2))
    old2 = next(s for s in history2 if s.next == ("two",))
    print("选中旧 checkpoint: step =", old2.metadata.get("step"), "| next =", old2.next, "| values =", old2.values)

    # update_state 从旧 checkpoint 开新分支：写入一条人工修改（log 是追加 reducer，所以会追加）
    fork_cfg = graph2.update_state(old2.config, {"log": ["手动修改：来自 fork"]})
    fork_state = graph2.get_state(fork_cfg)
    print("update_state(old.config, {'log': ['手动修改：来自 fork']}) 产生的新快照:")
    print("  values =", fork_state.values, "| next =", fork_state.next)
    print("  fork checkpoint_id =", fork_cfg.get("configurable", {}).get("checkpoint_id"))

    fork_result = graph2.invoke(None, fork_cfg)            # 从新分支继续：只执行待运行的 two
    print("从 fork 快照继续 invoke(None, fork_cfg) 结果:", fork_result)
    print("fork 后线程最新快照:", graph2.get_state(cfg2).values)
    print("原分支最终快照是否仍在历史里且未被改写:", graph2.get_state(original_final).values)
    print("fork 运行后外部副作用日志:", effect_lines(fork_effect))

    fork_ok = (
        original2["log"] == ["one:n=1", "two:n=2"]
        and fork_state.values.get("log") == ["one:n=1", "手动修改：来自 fork"]
        and fork_state.next == ("two",)
        and fork_result["log"] == ["one:n=1", "手动修改：来自 fork", "two:n=2"]
        and graph2.get_state(original_final).values.get("log") == ["one:n=1", "two:n=2"]
        and effect_lines(fork_effect) == ["one", "two", "two"]   # 初始 one,two + fork 又执行了一次 two
    )

    print("\n检查：replay 重跑下游且外部副作用不回滚 =", "✅" if replay_ok else "❌",
          "| fork 从旧快照开分支、原分支仍可查 =", "✅" if fork_ok else "❌")
    return 0 if (replay_ok and fork_ok) else 1


if __name__ == "__main__":
    raise SystemExit(main())
