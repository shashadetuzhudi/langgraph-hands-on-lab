"""M9 进阶：课堂发动机演示的编排 Agent（真实 qwen4-max + 模块工具按需路由）。

父 Agent 不重复实现发动机细节；模块工具是已完成的 demo 成品/测试的薄包装（见 module_tools.py）：
  inspect_spec / single_cylinder(theta) / four_cylinder(theta) / run_demo_qa / get_demo_info
运行：
  cmd /c "run.cmd M9进阶_动态路由与工程化 classroom_engine_agent.py"          # 手动聊天 /exit
  cmd /c "run.cmd M9进阶_动态路由与工程化 classroom_engine_agent.py --demo"   # 5条路由用例，写 trace/eval
"""
import json
import sys
import time
from pathlib import Path

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from langchain_core.messages import HumanMessage, ToolMessage

PROJECT_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = PROJECT_DIR.parent
AGENT_DIR = Path(__file__).resolve().parent
for p in (str(PROJECT_ROOT), str(AGENT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)
from common.labconfig import load_config  # noqa: E402
from module_tools import four_cylinder, get_demo_info, inspect_spec, run_demo_qa, single_cylinder  # noqa: E402

DATA_DIR = PROJECT_DIR / "data"
OUT_DIR = PROJECT_DIR / "output"
ROUTING_CASES = DATA_DIR / "routing_cases.jsonl"
TRACE_PATH = OUT_DIR / "agent_trace.jsonl"
EVAL_PATH = OUT_DIR / "eval_report.json"

SYSTEM_PROMPT = """你是“发动机课堂演示”项目的主 Agent（编排者）。你不亲自编造或计算发动机细节，而是根据老师的问题，按需调用模块工具并汇总结果：
- inspect_spec(): 只查相位规范（四冲程边界、四缸点火顺序/相位偏移）；
- single_cylinder(theta): 查单缸在某个曲轴循环角 theta 的具体状态；
- four_cylinder(theta): 查四缸在某个曲轴循环角 theta 的各缸状态/点火顺序；
- run_demo_qa(): 运行课堂演示 QA 测试；
- get_demo_info(): 获取课堂演示的使用方式/文件入口/功能摘要。
规则：
1) 只调用解决当前问题所需的工具，不要无意义地把所有工具都调一遍；
2) 用户问具体角度状态时，单缸用 single_cylinder(theta)，四缸用 four_cylinder(theta)；
3) 用户只问规范时不计算具体角度；只问测试时才 run_demo_qa；只问怎么打开使用时才 get_demo_info；
4) 所有数值/结论必须来自工具返回，不得编造；工具返回 ok=false 时如实说明；
5) 回答用简洁清晰中文，面向老师课堂使用。"""

TOOLS = [inspect_spec, single_cylinder, four_cylinder, run_demo_qa, get_demo_info]


def build_model():
    cfg = load_config()
    return init_chat_model(cfg.model if hasattr(cfg, "model") else cfg.llm.model, model_provider="openai", base_url=cfg.llm.base_url, api_key=cfg.llm.api_key, timeout=cfg.llm.timeout, temperature=0)


def build_agent():
    return create_agent(model=build_model(), tools=TOOLS, system_prompt=SYSTEM_PROMPT)


def extract_trace(messages: list) -> tuple[list[dict], list[dict], str]:
    calls = []
    results = []
    name_by_id = {}
    for m in messages:
        for c in getattr(m, "tool_calls", None) or []:
            calls.append({"name": c.get("name"), "args": c.get("args"), "id": c.get("id")})
            if c.get("id"):
                name_by_id[c.get("id")] = c.get("name")
        if isinstance(m, ToolMessage):
            try:
                parsed = json.loads(str(m.content))
            except Exception:
                parsed = {"ok": False, "raw": str(m.content)[:200]}
            results.append({"name": name_by_id.get(getattr(m, "tool_call_id", None), "unknown"), "result": parsed})
    answer = ""
    for m in reversed(messages):
        if m.__class__.__name__ == "AIMessage" and getattr(m, "content", None):
            answer = str(m.content)
            break
    return calls, results, answer


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    agent = build_agent()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if "--demo" in sys.argv:
        cases = [json.loads(l) for l in ROUTING_CASES.read_text(encoding="utf-8").splitlines() if l.strip()]
        if TRACE_PATH.exists():
            TRACE_PATH.unlink()
        rows = []
        with TRACE_PATH.open("a", encoding="utf-8") as fh:
            for case in cases:
                t0 = time.perf_counter()
                result = agent.invoke({"messages": [HumanMessage(content=case["prompt"])]})
                calls, results, answer = extract_trace(result.get("messages", []))
                used = [c["name"] for c in calls]
                expected = case.get("expected_tools", [])
                route_ok = all(t in used for t in expected) and all(t in [x.name for x in TOOLS] for t in used)
                row = {"id": case["id"], "prompt": case["prompt"], "expected_tools": expected, "used_tools": used, "route_ok": route_ok, "tool_calls": calls, "tool_results": results, "final_answer": answer, "elapsed_sec": round(time.perf_counter() - t0, 3)}
                rows.append(row)
                fh.write(json.dumps(row, ensure_ascii=False) + "\n"); fh.flush()
                print(f"{case['id']} expected={expected} used={used} route_ok={route_ok} {row['elapsed_sec']}s")
        summary = {"total": len(rows), "route_ok": sum(1 for r in rows if r["route_ok"]), "failed_ids": [r["id"] for r in rows if not r["route_ok"]], "results_with_ok_false": [r["id"] for r in rows if any(x.get("result", {}).get("ok") is False for x in r["tool_results"])]}
        EVAL_PATH.write_text(json.dumps({"summary": summary, "details": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
        print("summary:", json.dumps(summary, ensure_ascii=False)); print("trace:", TRACE_PATH.name, "| eval:", EVAL_PATH.name)
        return 0 if summary["route_ok"] == summary["total"] else 1

    print("== 课堂发动机演示主 Agent（qwen4-max + 模块工具按需调用）== 输入 /exit 退出")
    while True:
        try:
            text = input("\n你> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见。"); return 0
        if not text: continue
        if text.lower() in ("/exit", "/quit", "exit", "quit", "退出"):
            print("再见。"); return 0
        try:
            r = agent.invoke({"messages": [HumanMessage(content=text)]})
            calls, _results, answer = extract_trace(r.get("messages", []))
            print("  [路由工具]", [c["name"] for c in calls])
            print("助手>", answer)
        except Exception as exc:
            print(f"[本轮出错] {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
