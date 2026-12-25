# `real_add_reliability_chat.py` 调用流程：`add` 为什么这么长？谁在控制重试/超时？SQLite 是什么？

> 2026-12-25。对应 [real_add_reliability_chat.py](src/real_add_reliability_chat.py)、[笔记.md](笔记.md) §10。
> 一句话：**`add` 函数里没有重试循环，也没有真正设置墙钟超时；重试由 `ToolRetryMiddleware` 在工具调用外层负责。`add` 里长的那段是在做「幂等账本 + 模拟暂时超时/响应丢失」；SQLite 是我们自己建的业务幂等账本，不是 LangGraph 的图 State/checkpointer。**

---

## 1. 组件总图

```mermaid
flowchart LR
  CLI["CLI / --demo<br/>用户请求或直接幂等自检"] --> AG

  subgraph AG["create_agent(...) 内部图"]
    direction LR
    M["模型节点<br/>真实 qwen4-max"] -->|"tool_calls: add(a,b)"| MW["ToolRetryMiddleware<br/>只包 add 工具调用"]
    MW -->|"尝试调用"| ADD["@tool add(a,b)"]
    ADD -->|"成功 JSON / 最终失败"| MW
    MW -->|"最终 ToolMessage 结果"| M
  end

  ADD -->|"查/插/计数 SQLite"| DB[("output/real_add_ledger.sqlite<br/>add_ledger(delivery_key PK, a,b,result,created_at)<br/>我们的业务幂等账本")]
  M <-->|"消息/最终回答"| CK[("InMemorySaver<br/>本演示的 thread 消息 State<br/>与超时/重试/幂等无关")]
```

- **`ToolRetryMiddleware`**：真正控制“失败后重试几次、是否重试、等多久”的地方；
- **`add`**：一次工具调用的业务实现 + 幂等查账/写账 + **故意模拟故障**；
- **SQLite**：我们的应用级幂等账本，用于同 key 去重/缓存；不是 LangGraph Store/checkpointer；
- **`InMemorySaver`**：仅保存 chat 的 messages thread state（给 `create_agent` 用）；本示例没有 interrupt，重点不在它。

---

## 2. 谁控制超时与重试？

### 2.1 `ToolRetryMiddleware`（外层控制）

```python
ToolRetryMiddleware(
    max_retries=2,                 # 初次调用之外最多再重试 2 次 → 总尝试最多 3 次
    tools=["add"],                 # 只包 add 工具；模型节点不重试
    retry_on=(TransientTimeout,),  # 只有这类异常会重试
    on_failure="error",            # 重试用尽仍失败 → 异常抛给调用方
    initial_delay=0.01,
    backoff_factor=1.0,
    max_delay=0.02,
    jitter=False,
)
```

它的行为不是我们手写的 while；是中间件在**工具调用层**包了一层：

```text
attempt = 0
try: 调 add
except TransientTimeout:
    若匹配 retry_on 且 attempt < max_retries:
        等待 delay（initial_delay * backoff_factor^retry_number，受 max_delay 封顶）
        attempt += 1，重新调 add（同一次 tool_call、同参数）
    否则 on_failure（error 则抛出；continue 则返回失败消息给模型）
```

- **`max_retries=2`**：初次之外再重试 2 次，总尝试 3 次；与节点 `RetryPolicy.max_attempts=3`（总数）命名不同；
- **`retry_on=(TransientTimeout,)`**：只有 `TransientTimeout` 会被重试；其他异常不重试；如果重试用尽，`on_failure="error"` 把异常抛出；
- **`tools=["add"]`**：只针对 add 工具，不会重试模型调用；
- **等待**：`initial_delay=0.01, backoff_factor=1.0, max_delay=0.02, jitter=False` → 每次等待约 0.01s，确定性；
- **模型不知道中间重试了几次**：ToolRetryMiddleware 在内部完成重试，最终只把一个 ToolMessage 结果（成功 JSON 或 on_failure 信息）交回模型。

> 注意：`ToolRetryMiddleware` 没有“真实墙钟超时”参数；它重试的是工具抛出的异常。**本 add 示例里的“超时”是 `add` 主动抛 `TransientTimeout(TimeoutError)` 模拟的**；真正 `timeout=` 墙钟截断 + error_handler 降级在 M7 exp2 的异步节点实验里。真实工具可以把 HTTP client timeout 抛出的 TimeoutError 交给这里的 `retry_on` 重试。

### 2.2 `add` 里没有重试循环

`add` 函数一次只做一次“尝试”。它里面的 `print`/`SIM`/`raise` 是模拟测试脚手架，不是调度逻辑：

```python
@tool
def add(a: int, b: int) -> str:
    init_ledger()
    key = f"add-{a}-{b}"                # 幂等键：稳定由参数生成（动作前）
    SIM["attempts"] += 1
    attempt = SIM["attempts"]           # 只是日志编号

    # 1) 先查账本：若这个 key 已计算/已发送 → 直接返回缓存结果，不再执行后续
    row = SELECT result FROM add_ledger WHERE delivery_key=key
    if row is not None:
        return {"result": row[0], "cached": True, ...}

    # 2) 模拟“暂时超时（账本未写入）”：由 ToolRetryMiddleware 捕获并重试
    if SIM["fail_before_commit"] > 0:
        SIM["fail_before_commit"] -= 1
        time.sleep(0.01)                # 仅模拟慢一点；不是 timeout 控制
        raise TransientTimeout(...)     # 没写账本

    # 3) 真正计算并写幂等账本（事务提交）
    result = a + b
    INSERT OR IGNORE INTO add_ledger(delivery_key,a,b,result,created_at) ...

    # 4) 幂等自检专用：模拟“账本已提交但响应丢失”
    if key in SIM["lose_response_keys"]:
        SIM["lose_response_keys"].remove(key)
        raise TransientTimeout(...)     # 账本已有记录，但调用方收到异常

    # 5) 成功返回给 ToolRetryMiddleware → ToolMessage → 模型
    return json.dumps({"ok": True, "result": result, "cached": False, ...})
```

所以 `add` 这么长主要因为：

- SQLite 连接/建表/查重/插入/计数（幂等账本）；
- 两个故障模拟开关（`fail_before_commit`、`lose_response_keys`）和日志打印；
- 真正业务核心只有 `result = a + b` 这一行；
- **没有重试 `for/while`、没有真正 timeout 计时、没有模型/Agent 控制**——重试在 `ToolRetryMiddleware`。

---

## 3. SQLite 是什么？不是 LangGraph 的

`output/real_add_ledger.sqlite` 表：

```sql
CREATE TABLE add_ledger (
    delivery_key TEXT PRIMARY KEY,   -- "add-123-456"（稳定幂等键）
    a INTEGER NOT NULL,
    b INTEGER NOT NULL,
    result INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
```

用途：

1. **幂等去重**：`add-<a>-<b>` 已存在 → 返回缓存结果（`cached=True`），不再插入/不再重复产生外部副作用；
2. **可持久**：即使换进程/重启，只要账本文件在，同 key 仍命中缓存；
3. **用于测试**：`ledger_count(key)` 验证账本记录数（例如 1 条）；
4. 它不是 M4 的 checkpointer、不是 M5 的 Store、也不是 model 的 memory；只是本示例自己定义的“业务幂等账本”。

（真实发邮件的账本是 `FakeMailGateway.sent_ledger`；真实 SMTP 要把这种账本思想用于 outbox/gateway 去重。）

---

## 4. `--demo` 全流程

### 阶段 A：真实 chat + 两次暂时超时重试

```mermaid
sequenceDiagram
  autonumber
  participant U as 用户/demo
  participant CLI as run_demo()
  participant AG as create_agent 内部图
  participant LLM as qwen4-max
  participant MW as ToolRetryMiddleware
  participant ADD as add(a,b)
  participant DB as SQLite add_ledger

  U->>CLI: --demo
  CLI->>DB: reset_ledger()，新建空账本
  CLI->>CLI: SIM.fail_before_commit=2; SIM.attempts=0
  CLI->>AG: agent.invoke("请用 add 工具计算 123 + 456", cfg)
  AG->>LLM: messages + add 工具 schema
  LLM-->>AG: AIMessage(tool_calls=[add(123,456)])
  AG->>MW: 执行工具调用 add(123,456)
  MW->>ADD: 尝试 #1 (a=123,b=456)
  ADD->>DB: SELECT key=add-123-456 → 无记录
  ADD->>ADD: fail_before_commit 2→1; raise TransientTimeout
  MW-->>MW: 捕获 TransientTimeout，等待 0.01s，重试同一 tool_call
  MW->>ADD: 尝试 #2 (同 a,b)
  ADD->>DB: SELECT → 无记录
  ADD->>ADD: fail_before_commit 1→0; raise TransientTimeout
  MW-->>MW: 捕获，等待 0.01s，重试同一 tool_call
  MW->>ADD: 尝试 #3 (同 a,b)
  ADD->>DB: SELECT → 无记录
  ADD->>ADD: result = 123 + 456 = 579
  ADD->>DB: INSERT add-123-456 / result=579（提交 1 条）
  ADD-->>MW: JSON {"ok":true,"a":123,"b":456,"result":579,"cached":false,"attempt":3}
  MW-->>AG: 把 JSON 包装成 ToolMessage
  AG->>LLM: messages + ToolMessage(579)
  LLM-->>AG: 最终 AIMessage "123 + 456 = 579"
  AG-->>CLI: final State
  CLI->>DB: ledger_count("add-123-456") → 1
  CLI->>U: 打印回答和检查 ✅
```

关键：第 1、2 次 `add` 抛 `TransientTimeout` 时**还没写账本**（`fail_before_commit` 分支发生在 INSERT 前）；第 3 次成功写账本 1 条并返回。模型只看到最终成功的 ToolMessage，并据此回答 579。

### 阶段 B：幂等自检 —— 账本已写入但响应丢失

`--demo` 的 `idempotency_self_test()` 不经过 LLM/中间件，直接调用 `add.invoke(...)` 模拟同一次工具调用的重试：

```text
1) 清理 add-9001-9002 的旧账本记录；SIM.fail_before_commit=0；SIM.lose_response_keys.add("add-9001-9002")

2) 第一次 add.invoke({"a":9001,"b":9002})
   → key=add-9001-9002 查账：无记录
   → 不触发 fail_before_commit（为 0）
   → result = 18003
   → INSERT 账本（COMMIT，一条记录）
   → key 在 lose_response_keys 中 → 移除标记 → 抛 TransientTimeout
   → 日志：第一次抛出 TransientTimeout | ledger_count=1
   （模拟：实际已计算/入账，但调用方没收到响应）

3) 第二次 add.invoke({"a":9001,"b":9002})  ← “同 key 重试”
   → 查账：key 已存在，result=18003
   → 直接返回 {"ok":true,"result":18003,"cached":true,"attempt":5}
   → 不再 INSERT（ledger_count 仍=1）
```

- 第一次的异常是模拟“响应丢失”，账本里已经有 result；
- 第二次同参数/key 复用已有结果，不会重复计算副作用/写入；
- 这就是 M7 实验 3 网关幂等账本在 `add` 上的单文件版本。

### 阶段 C：交互模式

`cmd /c "run.cmd M7 real_add_reliability_chat.py"`：

- 启动 `SIM.fail_before_commit=2`：用户第一个新的 `add(a,b)` 会先超时两次、由 `ToolRetryMiddleware` 重试第 3 次成功；之后正常；
- `/幂等测试`：运行上面的阶段 B 自检；
- `/exit`：退出；
- 相同参数已有账本记录（如再次算 123+456）→ 直接 `cached=True` 返回缓存结果，不重复计算写入。

---

## 5. 读代码的顺序（建议）

1. `SYSTEM_PROMPT`、`SIM`、`TransientTimeout`：规则/故障模拟开关/异常类型；
2. `init_ledger`/`_connect`/`reset_ledger`/`ledger_count`：SQLite 幂等账本的建表/计数；
3. `@tool add(a,b)`：一次工具尝试的业务路径（查账 → 模拟超时 → 算/写账 → 模拟响应丢失 → 返回 JSON）；
4. `build_agent()`：真实 model + `ToolRetryMiddleware(max_retries=2, tools=["add"], retry_on=(TransientTimeout,), ...)` + `create_agent(middleware=[retry], checkpointer=InMemorySaver())`；
5. `idempotency_self_test()`：账本提交后响应丢失 → 同 key 第二次命中缓存；
6. `run_demo()`：reset 账本 → 模拟前两次超时 → 真实模型调用 add → 检查账本/回答 → 调幂等自检；
7. `interactive()`：同样 agent，人工输入加法请求或 `/幂等测试`。

## 6. 一句话总结

**`add` 没有在内部重试；它每次被调用就“查账本→（首次模拟超时）→算并写账→（若模拟响应丢失则抛超时）→返回结果”。`ToolRetryMiddleware` 在工具调用外层捕获 `TransientTimeout`，按 `max_retries=2`、`retry_on`、delay/backoff 自动重试同一个 `add(a,b)` 调用；SQLite `add_ledger` 是我们的幂等账本，用它保证响应丢失/重试/重复调用同 key 时只写一次、后续命中缓存；`InMemorySaver` 只保存 chat 的 messages State，和重试/幂等无关。**
