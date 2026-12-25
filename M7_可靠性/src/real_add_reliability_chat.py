"""M7 单文件真实示例：真实 LLM chat + 唯一工具 add + ToolRetryMiddleware 超时重试 + 幂等账本测试。

一个文件包含三个实验：
  1) 真实 chat：真实 qwen4-max + 工具 add(a,b)；模型决定调用 add。
  2) 超时重试：给 create_agent 挂 ToolRetryMiddleware(max_retries=2, retry_on=TransientTimeout)。
     第一次新的 add 调用故意前两次抛 TransientTimeout（模拟服务暂时超时、账本未写入），
     中间件自动重试；第 3 次成功 → 模型根据工具结果回答。
  3) 幂等：add 的计算结果写入本地 SQLite 账本（delivery_key = add-<a>-<b>）。
     幂等自检直接模拟“账本已提交但响应丢失”（抛 TransientTimeout），再用同一 key 调第二次：
     第二次命中账本缓存、不重复写入，账本该 key 始终只有 1 条。
     命令：/幂等测试；或 --demo 自动跑真实模型超时重试 + 幂等自检。

运行（真实模型需 config.toml [llm]；本地 SQLite 账本 output/real_add_ledger.sqlite）：
  cmd /c "run.cmd M7 real_add_reliability_chat.py --demo"
  cmd /c "run.cmd M7 real_add_reliability_chat.py"          # 交互聊天；/幂等测试、/exit
"""
import json
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from typing import TypedDict

from langchain.agents import create_agent
from langchain.agents.middleware import ToolRetryMiddleware
from langchain.chat_models import init_chat_model
from langchain.tools import tool
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from common.labconfig import load_config  # noqa: E402

CHAPTER_DIR = Path(__file__).resolve().parents[1]
OUT_DIR = CHAPTER_DIR / "output"
LEDGER_DB = OUT_DIR / "real_add_ledger.sqlite"

SYSTEM_PROMPT = """你是一个简洁的中文加法助手，只有一个工具 add(a,b)。
- 用户要求计算整数加法时，必须调用 add(a,b)，不要自己心算。
- 工具可能经内部重试才返回；以工具返回 JSON 里的 result 为准，只有 ok=true 才报告结果；失败时如实说明。"""


class TransientTimeout(TimeoutError):
    """模拟可重试的暂时超时（不是永久参数错误）。"""


# 模拟开关：demo/交互进程启动时由 main 设置；只在工具内部使用，不暴露给模型参数。
SIM = {"fail_before_commit": 0, "lose_response_keys": set(), "attempts": 0}


def _connect():
    return sqlite3.connect(str(LEDGER_DB))


def init_ledger() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with closing(_connect()) as conn:
        with conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS add_ledger ("
                "delivery_key TEXT PRIMARY KEY, a INTEGER NOT NULL, b INTEGER NOT NULL, "
                "result INTEGER NOT NULL, created_at TEXT NOT NULL)"
            )


def reset_ledger() -> None:
    if LEDGER_DB.exists():
        LEDGER_DB.unlink()
    init_ledger()


def ledger_count(key: str) -> int:
    with closing(_connect()) as conn:
        row = conn.execute("SELECT COUNT(*) FROM add_ledger WHERE delivery_key=?", (key,)).fetchone()
    return int(row[0])


@tool
def add(a: int, b: int) -> str:
    """计算整数 a + b，返回 JSON（ok/a/b/result/cached/attempt）。可能暂时超时并由框架自动重试；结果按 add-a-b 幂等记账。"""
    init_ledger()
    key = f"add-{a}-{b}"
    SIM["attempts"] += 1
    attempt = SIM["attempts"]

    with closing(_connect()) as conn:
        row = conn.execute("SELECT result FROM add_ledger WHERE delivery_key=?", (key,)).fetchone()
    if row is not None:
        print(f"[add 尝试#{attempt}] key={key} 已在账本 → 返回缓存结果 {row[0]}（cached，不重复写入）")
        return json.dumps({"ok": True, "a": a, "b": b, "result": row[0], "cached": True, "attempt": attempt}, ensure_ascii=False)

    # 场景一：模拟暂时超时（账本尚未写入）；ToolRetryMiddleware 会重试整个工具调用
    if SIM["fail_before_commit"] > 0:
        SIM["fail_before_commit"] -= 1
        print(f"[add 尝试#{attempt}] a={a}, b={b} → 模拟暂时超时（账本未写入）")
        time.sleep(0.01)
        raise TransientTimeout(f"模拟 add 计算服务暂时超时（attempt {attempt}）")

    result = a + b
    with closing(_connect()) as conn:
        with conn:
            conn.execute(
                "INSERT OR IGNORE INTO add_ledger(delivery_key,a,b,result,created_at) VALUES (?,?,?,?,?)",
                (key, a, b, result, time.strftime("%Y-%m-%d %H:%M:%S")),
            )

    # 场景二：模拟“账本已提交但响应丢失”；正常由重试/第二次调用命中缓存（幂等自检使用）
    if key in SIM["lose_response_keys"]:
        SIM["lose_response_keys"].remove(key)
        print(f"[add 尝试#{attempt}] key={key} 已写入账本 result={result}，但模拟响应丢失（抛 TransientTimeout）")
        raise TransientTimeout(f"模拟 add 已记账但响应超时（ledger 已有 {key}）")

    print(f"[add 尝试#{attempt}] key={key} a={a} b={b} → 成功 result={result}，账本写入 1 条")
    return json.dumps({"ok": True, "a": a, "b": b, "result": result, "cached": False, "attempt": attempt}, ensure_ascii=False)


def build_agent():
    cfg = load_config()
    model = init_chat_model(
        cfg.llm.model, model_provider="openai", base_url=cfg.llm.base_url,
        api_key=cfg.llm.api_key, timeout=cfg.llm.timeout, temperature=0,
    )
    retry = ToolRetryMiddleware(
        max_retries=2,                         # 初次调用之外最多再重试 2 次 → 总共最多 3 次尝试
        tools=["add"],                         # 只对 add 工具生效
        retry_on=(TransientTimeout,),          # 仅暂时超时可重试；其它异常不重试
        on_failure="error",                    # 重试用尽仍失败则把异常抛给调用方
        initial_delay=0.01, backoff_factor=1.0, max_delay=0.02, jitter=False,
    )
    return create_agent(
        model=model, tools=[add], system_prompt=SYSTEM_PROMPT,
        middleware=[retry], checkpointer=InMemorySaver(),
    )


def idempotency_self_test() -> bool:
    """幂等自检：第一次调用 add(9001,9002) 在账本提交后抛超时（响应丢失），第二次同 key 调用命中缓存，账本仍1条。"""
    init_ledger()
    a, b = 9001, 9002
    key = f"add-{a}-{b}"
    with closing(_connect()) as conn:
        with conn:
            conn.execute("DELETE FROM add_ledger WHERE delivery_key=?", (key,))
    old_fail = SIM["fail_before_commit"]
    SIM["fail_before_commit"] = 0
    SIM["lose_response_keys"].add(key)

    print("\n" + "=" * 78)
    print("【幂等自检】第一次 add(9001, 9002)：模拟“账本已写入但响应丢失” → 抛 TransientTimeout")
    caught = None
    try:
        add.invoke({"a": a, "b": b})
    except TransientTimeout as exc:
        caught = exc
    count1 = ledger_count(key)
    print("第一次结果: 抛出", type(caught).__name__ if caught else None, "| 账本记录数:", count1)

    print("第二次调用 add(9001, 9002)（同一幂等 key 重试）：应直接命中账本缓存，不再插入")
    result2 = json.loads(add.invoke({"a": a, "b": b}))
    count2 = ledger_count(key)
    print("第二次返回:", result2, "| 账本记录数:", count1, "→", count2)
    SIM["fail_before_commit"] = old_fail
    ok = caught is not None and count1 == 1 and count2 == 1 and result2.get("result") == 18003 and result2.get("cached") is True
    print("幂等检查：提交后响应丢失、重试同 key 命中缓存、账本仅 1 条 =", "✅" if ok else "❌")
    return ok


def run_demo() -> int:
    reset_ledger()
    SIM["fail_before_commit"] = 2          # 第一次新的 add 调用：前两次超时 → 第 3 次成功
    SIM["lose_response_keys"].clear()
    SIM["attempts"] = 0
    agent = build_agent()
    cfg = {"configurable": {"thread_id": "m7-add-retry-demo"}}

    print("=" * 78)
    print("【真实 chat + 超时重试】ToolRetryMiddleware(max_retries=2, retry_on=TransientTimeout)")
    q = "请用 add 工具计算 123 + 456。"
    print("用户>", q)
    result = agent.invoke({"messages": [HumanMessage(content=q)]}, cfg)
    print("助手>", result["messages"][-1].content)
    count = ledger_count("add-123-456")
    ok_retry = count == 1 and "579" in str(result["messages"][-1].content)
    print("超时重试检查：前两次模拟超时后自动重试成功，最终账本 add-123-456 记录数 =", count, "→", "✅" if ok_retry else "❌")

    ok_idem = idempotency_self_test()
    print("\n总检查：真实 chat 超时重试 ✅/❌ =", "✅" if ok_retry else "❌", "| 幂等账本仅1条 =", "✅" if ok_idem else "❌")
    return 0 if (ok_retry and ok_idem) else 1


def interactive() -> int:
    init_ledger()
    SIM["fail_before_commit"] = 2          # 首个新的 add 调用演示两次超时重试；之后正常
    SIM["lose_response_keys"].clear()
    agent = build_agent()
    cfg = {"configurable": {"thread_id": "m7-add-chat"}}
    print("== M7 真实 LLM + add：超时重试(ToolRetryMiddleware) + SQLite 幂等账本 ==")
    print("首次新的 add 计算会模拟前两次超时，由框架自动重试第 3 次成功；相同 add 参数命中账本缓存。")
    print("命令：/幂等测试（运行响应丢失→同key重试→账本1条自检） ｜ /exit")
    while True:
        try:
            text = input("\n你> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见。")
            return 0
        if not text:
            continue
        if text.lower() in ("/exit", "/quit", "exit", "quit", "退出"):
            print("再见。")
            return 0
        if text == "/幂等测试":
            idempotency_self_test()
            continue
        try:
            result = agent.invoke({"messages": [HumanMessage(content=text)]}, cfg)
            print("助手>", result["messages"][-1].content)
        except Exception as exc:
            print(f"[本轮出错] {type(exc).__name__}: {exc}")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if "--demo" in sys.argv:
        return run_demo()
    return interactive()


if __name__ == "__main__":
    raise SystemExit(main())
