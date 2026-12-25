# 真实邮件 chat：框架图与调用流程（为什么 `agent.invoke(Command(resume=...))` 能接上工具里的 `interrupt`）

> 2026-12-25。对应 [real_mail_chat.py](src/real_mail_chat.py)、[real_mail_tools.py](src/real_mail_tools.py)、[approval_policy.py](src/approval_policy.py)、[real_email_sender.py](src/real_email_sender.py)。相关笔记见 [笔记.md](笔记.md) §12。
> 先记住一句话：**真实邮件版没有叫 `approval_gate` 的顶层节点；审批 `interrupt` 藏在模型工具 `send_email_to_me` 里面，所以暂停时保存的是 `create_agent` 内部图里那个“正在执行的工具任务”的暂停点。恢复时重新进入的是这个工具函数，不是某个手写审批节点。**

---

## 1. 静态组件图：谁和谁相连

```mermaid
flowchart LR
  CLI["CLI 外层循环<br/>real_mail_chat.py: run_chat()"] -->|"普通用户文本<br/>agent.invoke({'messages':[HumanMessage]}, cfg)"| AG
  CLI -->|"/调整审批策略 / /history / /exit<br/>宿主命令，不发给模型"| PS
  CLI -->|"result 有 __interrupt__ 时：展示 payload<br/>读 y / n / A<br/>agent.invoke(Command(resume=resume), cfg)"| AG

  subgraph AG["agent = create_agent(...) 编译出的内部图（LangGraph）"]
    direction TB
    MN["模型节点<br/>qwen4-max + system_prompt<br/>bind tools"]
    TN["工具节点（ToolNode 内部）"]
    MN -->|"AIMessage.tool_calls"| TN
    TN -->|"ToolMessage 结果"| MN
  end

  subgraph TOOLS["模型可调用工具（create_agent tools=[...]）"]
    WT["get_weather_now(city)<br/>真实和风天气只读工具"]
    AT["get_air_quality(city)<br/>真实和风天气只读工具"]
    ST["send_email_to_me(subject, body)<br/>闭包：user_id / policy_store / sender / recipient<br/>内部有 raw = interrupt(payload)"]
  end
  TN --> WT
  TN --> AT
  TN --> ST

  ST --> PS[("ApprovalPolicyStore<br/>SQLite approval_policies.sqlite<br/>按 user_id: ask / always_approve / always_reject")]
  ST --> SND["sender<br/>SMTPSender（真实 QQ SMTP SSL465）<br/>或 LocalFileSender（本地 .eml）"]
  ST --> AUD[("real_mail_audit.jsonl<br/>审计：谁/何时/哪个 draft_hash/发送结果")]

  AG <-->|"checkpointer=SqliteSaver<br/>按 thread_id 读写 State/暂停点"| CKPT[("real_mail_chat.sqlite")]
  CLI --> CFG["cfg = {'configurable': {'thread_id': thread_id}}"]
```

组件与代码位置：

| 组件 | 文件/位置 | 作用 |
|---|---|---|
| CLI 外层循环 | `real_mail_chat.py:122 run_chat()` | 读用户输入、处理命令、调用 `agent.invoke`、发现 `__interrupt__` 后读 y/n/A 再调 `Command(resume=...)` |
| 内部 Agent 图 | `real_mail_chat.py:61 build_real_mail_agent()` → `create_agent(model, tools, system_prompt, checkpointer)` | 自动管理 模型 ↔ 工具 循环；这里没有手写 `approval_gate` 节点 |
| 邮件工具 | `real_mail_tools.py:27 build_send_email_tool()` 内的 `send_email_to_me`（`real_mail_tools.py:33`） | 计算 `current_hash`、读策略、必要时 `raw = interrupt(payload)`（`:68`）、校验恢复值、`sender.send(...)`（`:90`）、写审计、返回 JSON |
| 策略存储 | `approval_policy.py:37 ApprovalPolicyStore` | 独立 SQLite `output/approval_policies.sqlite`，按 user_id 持久化，跨 thread/跨进程 |
| 发件器 | `real_email_sender.py:103 SMTPSender` / `:133 LocalFileSender` | 真实 SMTP_SSL 或本地 `.eml`；收件人固定 `sender.recipient` |
| 聊天 checkpointer | `real_mail_chat.py:145` `SqliteSaver(CHAT_DB)` | 保存 thread 的 `messages` 和内部工具暂停点；与策略/长期数据不同库 |

---

## 2. 一次 `ask` 模式的完整时序（以 y 为例；A 只是多写一条策略）

```mermaid
sequenceDiagram
  autonumber
  participant U as 用户/终端
  participant CLI as run_chat() CLI 外层
  participant AG as create_agent 内部图
  participant LLM as 真实模型 qwen4-max
  participant TOOL as send_email_to_me 工具函数
  participant CK as SqliteSaver checkpointer
  participant PS as ApprovalPolicyStore
  participant SMTP as SMTPSender / LocalFileSender

  U->>CLI: 输入“查上海天气并发邮件到我的邮箱”
  CLI->>AG: agent.invoke({"messages":[HumanMessage]}, cfg)
  AG->>CK: 按 cfg.thread_id 读取该 thread 旧 State（首次为空）
  AG->>LLM: system + messages + tools
  LLM-->>AG: AIMessage(tool_calls=[get_weather_now(city=上海)])
  AG->>AG: 模型节点调度工具节点 ToolNode
  AG->>AG: 执行 get_weather_now("上海")（真实和风 API）
  AG->>CK: 保存工具结果后的 State（ToolMessage）
  AG->>LLM: 再送 messages（含天气 ToolMessage）
  LLM-->>AG: AIMessage(tool_calls=[send_email_to_me(subject,body)])
  AG->>AG: 路由到工具节点，准备执行 send_email_to_me
  AG->>TOOL: 以模型生成的 subject/body 执行工具
  TOOL->>PS: policy_store.get(user_id) → "ask"
  TOOL->>TOOL: current_hash=sha256(to+subject+body)；组装 payload
  TOOL->>TOOL: raw = interrupt(payload) ← 抛 GraphInterrupt 暂停
  AG-->>CK: 保存暂停点：待恢复的是这个工具任务
  AG-->>CLI: agent.invoke 返回 {"messages":[...], "__interrupt__":[Interrupt(payload)]}
  CLI->>CLI: while result.get("__interrupt__") 为真
  CLI->>U: 打印具体待审批邮件（to/subject/body/draft_hash/idempotency_key）
  U-->>CLI: 输入 y（或 A）
  CLI->>CLI: resume={"choice":"y","approved_by":user_id,"draft_hash":payload_hash}
  CLI->>AG: agent.invoke(Command(resume=resume), 同一 cfg)
  AG->>CK: 按 thread_id 找回暂停点；重新进入暂停的 TOOL 调用
  AG->>TOOL: 从头重新执行 send_email_to_me（同 subject/body）
  TOOL->>PS: 重新读 policy（仍是 ask）
  TOOL->>TOOL: 重新计算 current_hash；再次到 interrupt(payload)
  TOOL->>TOOL: 这次 interrupt() 不抛异常，返回 raw=resume 字典
  TOOL->>TOOL: 校验 raw.draft_hash==current_hash、approved_by==user_id、choice∈{y,n,A}
  alt choice == n
    TOOL->>PS: 不改策略
    TOOL->>TOOL: decision=reject, reason=user_rejected, sent=False
  else choice == A
    TOOL->>PS: set(user_id,"always_approve")  ← 持久化
    TOOL->>TOOL: decision=approve, approval_mode=user_always_approve
  else choice == y
    TOOL->>TOOL: decision=approve, approval_mode=user_single_approve
  end
  opt decision == approve
    TOOL->>SMTP: sender.send(subject,body,draft_hash,idempotency_key)
    SMTP-->>TOOL: {"ok":true,"transport":"smtp_ssl"/"local_eml","message_id":...}
  end
  TOOL->>TOOL: 写 real_mail_audit.jsonl（decision/reason/approved_by/policy_before/after/sent/...）
  TOOL-->>AG: 返回 JSON 字符串（status=sent/rejected/send_failed）
  AG->>AG: ToolNode 把结果作为 ToolMessage 追加
  AG->>CK: 保存工具结果后的 State
  AG->>LLM: 再送 messages（含 ToolMessage）
  LLM-->>AG: 最终 AIMessage（根据 status 如实回答）
  AG->>CK: 保存最终 State
  AG-->>CLI: agent.invoke(Command(...)) 返回最终完整 State，没有 __interrupt__
  CLI->>U: 打印 result["messages"][-1].content（助手最终回答）
```

### 对应到实际代码

1. **外层第一次 invoke**（`real_mail_chat.py:172`）：

```python
result = agent.invoke({"messages": [HumanMessage(content=text)]}, cfg)
```

这次运行在 `create_agent` 内部可能已经调用过天气工具；遇到 `send_email_to_me` 工具里的 `interrupt(payload)` 后暂停，`result` 形如：

```python
{
  "messages": [HumanMessage(...), AIMessage(tool_calls=[get_weather...]), ToolMessage(天气...), AIMessage(tool_calls=[send_email_to_me...])],
  "__interrupt__": [Interrupt(value={to, subject, body, draft_hash, idempotency_key, ...}, id="...")],
}
```

此时**还没有最终助手回答**；`__interrupt__` 就是暂停信号。

2. **CLI 外层发现暂停**（`real_mail_chat.py:174-185`）：

```python
while result.get("__interrupt__"):
    pending = result["__interrupt__"][0]
    payload = pending.value
    choice = ask_approval_choice(payload, input_fn=input)  # y/n/A，内部 input()
    resume = {"choice": choice, "approved_by": user_id, "draft_hash": payload.get("draft_hash")}
    result = agent.invoke(Command(resume=resume), cfg)     # ← 就是这里
```

- `payload` 是工具在 `interrupt(payload)` 时给出的值。
- `resume` 的字典格式不是框架规定的，是我们自己约定的（`choice`/`approved_by`/`draft_hash`）。
- 第二次 `invoke` 用的是**同一个 `cfg`（同一 thread_id）**。

3. **为什么恢复进的是工具函数**（`real_mail_tools.py:33-90`）：
   - `send_email_to_me` 是在 `build_send_email_tool` 里定义的闭包，捕获了 `user_id/policy_store/sender/recipient`；
   - `create_agent` 把工具交给内部 ToolNode；ToolNode 执行它时调用了 `interrupt(payload)`；
   - checkpointer 把“这个工具调用正在等恢复”这个暂停任务保存下来；
   - 所以 `Command(resume=...)` 不是直接去调 `SMTPSender.send`，而是恢复这个工具任务：工具函数**从头执行**，再次执行到 `raw = interrupt(payload)` 时，`interrupt()` 返回 resume 字典赋值给 `raw`，然后继续走校验、`sender.send`、审计、返回 JSON 字符串；
   - ToolNode 拿到工具返回的字符串，转成 ToolMessage 放回消息列表，模型节点再运行一次，生成最终回复。

> 这也是为什么真实版看不到手写的 `approval_gate` 函数作为节点：审批逻辑被封装进了模型工具 `send_email_to_me` 的内部；`create_agent` 的内部图只显示模型节点和工具节点，但 ToolNode 内的一次工具调用同样可以被 `interrupt` 挂起并由 checkpointer 恢复。

---

## 3. 不同策略/选择的分支图

```mermaid
flowchart TD
  START["agent.invoke(用户消息, cfg)<br/>模型调用 send_email_to_me(subject, body)"] --> CALC["工具开始：<br/>recipient=sender.recipient（固定）<br/>current_hash=sha256(to+subject+body)<br/>idempotency_key=mail-hash前16<br/>policy=policy_store.get(user_id)"]

  CALC -->|"policy == always_approve"| AUTO_SEND["decision=approve<br/>reason=persistent_policy_always_approve<br/>approved_by=policy:user_id<br/>不调用 interrupt"]
  CALC -->|"policy == always_reject"| AUTO_REJECT["decision=reject<br/>reason=persistent_policy_always_reject<br/>不调用 interrupt"]
  CALC -->|"policy == ask（默认）"| INT["raw = interrupt(payload)<br/>暂停 → 返回 __interrupt__ 给外层 CLI"]

  INT --> PROMPT["CLI 显示具体待审批邮件<br/>读输入 y / n / A"]
  PROMPT -->|"y"| Y["decision=approve<br/>reason=user_approved_once<br/>approval_mode=user_single_approve<br/>不改策略"]
  PROMPT -->|"n"| N["decision=reject<br/>reason=user_rejected<br/>不改策略"]
  PROMPT -->|"A"| A["policy_store.set(user_id, 'always_approve')<br/>decision=approve<br/>reason=user_always_approve<br/>approval_mode=user_always_approve<br/>后续新 thread/新进程自动走 AUTO_SEND"]

  AUTO_SEND --> SEND_CHECK
  Y --> SEND_CHECK
  A --> SEND_CHECK
  N --> REJECT_END["写审计（sent=false, reason=user_rejected）<br/>返回 JSON status=rejected,sent=false<br/>无任何外发"]
  AUTO_REJECT --> REJECT_END

  SEND_CHECK{"恢复值校验：<br/>raw.draft_hash == current_hash ?<br/>raw.approved_by == user_id ?<br/>choice 合法？"}
  SEND_CHECK -->|"通过（approve）"| SEND["sender.send(...)<br/>SMTPSender: 真实 SMTP_SSL<br/>或 LocalFileSender: 本地 .eml"]
  SEND_CHECK -->|"失败"| REJECT_END

  SEND --> SENT["sent=true → 写审计<br/>返回 JSON status=sent,sent=true<br/>ToolMessage 回给模型<br/>模型最终回答“已发送”"]
  SEND -->|"发送失败"| FAIL["sent=false → 写审计 error<br/>返回 JSON status=send_failed,sent=false<br/>模型如实回答失败"]
```

### `y` / `n` / `A` / 策略切换 的区别

| 场景 | 当次是否 interrupt 弹审批 | 当次结果 | 对持久策略 SQLite 的影响 | 新 thread/新进程同 user |
|---|---|---|---|---|
| `policy=ask`，输入 `y` | 是 | 发送 1 次（`user_approved_once`） | 不变，仍 `ask` | 下次仍会弹审批 |
| `policy=ask`，输入 `n` | 是 | 拒绝，零外发（`user_rejected`） | 不变，仍 `ask` | 下次仍会弹审批 |
| `policy=ask`，输入 `A` | 是 | 发送 1 次（`user_always_approve`） | **改为 `always_approve`** | **不再弹审批，工具自动批准发送** |
| `policy=always_approve` | **否** | 直接批准发送（`persistent_policy_always_approve`） | 保持 | 自动发送 |
| `policy=always_reject` | **否** | 直接拒绝零外发（`persistent_policy_always_reject`） | 保持 | 自动拒绝 |
| `/调整审批策略 ask` 等 | 命令在 CLI 外层拦截，不进 `agent.invoke` | 只改策略并打印 | 立即改 SQLite | 下一次请求按新策略走 |

> `A` 的“持久化”发生在工具函数恢复后（`real_mail_tools.py:80 policy_store.set(user_id,"always_approve")`）；策略表按 `user_id`（CLI `--user` 受信参数）保存，**不按 thread_id**，所以新 thread/新进程仍生效。`/调整审批策略` 则在 `run_chat()` 外层处理（`real_mail_chat.py:166-169`），在调用 `agent.invoke` 之前就 `continue` 了。

---

## 4. 对照手写 M6 实验（exp1）和真实邮件版

| | 手写 Graph exp1（`mail_lab.py` + `exp1_...py`） | 真实邮件 chat（`real_mail_chat.py` + `real_mail_tools.py`） |
|---|---|---|
| 顶层图 | 自己写 `START→draft_email→approval_gate→send_email/report_rejected→END` | `create_agent` 自动生成模型节点 ↔ ToolNode 的内部图 |
| interrupt 在哪 | `approval_gate` 节点函数里：`raw = interrupt(payload)` | **工具 `send_email_to_me` 函数里**：`raw = interrupt(payload)` |
| 暂停时待恢复任务是什么 | 顶层节点 `approval_gate`（`snapshot.next=('approval_gate',)`） | Agent 内部 ToolNode 中正在执行的这次工具调用；对 CLI 表现为 `result["__interrupt__"]`，内部 checkpointer 保存了暂停点 |
| 谁调用 `Command(resume=...)` | `exp1` 脚本直接 `graph.invoke(Command(resume=...), cfg("mail-approve"))` | `run_chat()` 的 while 循环里 `agent.invoke(Command(resume=resume), cfg)`（同一线程） |
| 恢复值谁定义/谁消费 | 我们定义 `approve_resume`；`approval_gate` 消费 `raw` 并校验 | 我们定义 `resume={"choice":..., "approved_by":..., "draft_hash":...}`；`send_email_to_me` 工具消费 `raw` 并校验 |
| 谁决定去发送 | `approval_gate` 返回 `decision` → 条件边 `route_after_approval` → `send_email` 节点 | 工具函数内部 `decision=="approve"` → 直接 `sender.send(...)`；工具返回 JSON → ToolNode → 模型再出最终回答 |
| 审批策略 | 无持久策略；每次固定 interrupt | `ApprovalPolicyStore`（SQLite）按 user 持久 `ask/always_approve/always_reject`，支持 `A` 自动同意、`/调整审批策略` |

**共同点**：都是 `interrupt(payload)` 暂停 → 同一 `thread_id` 的 `Command(resume=值)` 恢复 → 原被暂停的代码重新进入执行并拿到 `resume` 值 → 校验自己的哈希/身份 → 才做发送；`resume` 的字段含义和后续处置全是业务代码写的。

---

## 5. 你可以在代码里按这个顺序读

1. `real_mail_chat.py:61-69`：`build_real_mail_agent` 创建 `send_tool = build_send_email_tool(...)`，`create_agent(model, tools=[*WEATHER_TOOLS, send_tool], system_prompt, checkpointer)`。
2. `real_mail_tools.py:33-90`：工具函数主体；重点 `policy = policy_store.get(user_id)` → `raw = interrupt(payload)` → 校验 `raw` → `sender.send(...)`。
3. `real_mail_chat.py:172`：用户普通输入第一次 `agent.invoke({"messages":[HumanMessage(text)]}, cfg)`。
4. `real_mail_chat.py:174-185`：发现 `__interrupt__` → 取 `pending.value` → `ask_approval_choice` 读 y/n/A → 组 `resume` → `agent.invoke(Command(resume=resume), cfg)`。
5. `real_mail_chat.py:186-189`：最终 `result["messages"][-1].content` 是模型在工具结果后的最终回答；`set_always` 时打印策略保存提示。
6. `approval_policy.py:37-65` / `real_email_sender.py:103-131`：策略持久化与真实 SMTP 发送细节（和 interrupt 恢复无直接关系，分别是存储和投递实现）。

### 一句话总结

**`interrupt(payload)` 在 `send_email_to_me` 工具函数里把 create_agent 内部图暂停；`agent.invoke(Command(resume=resume), cfg)` 用同一 `thread_id` 找回暂停的那个工具调用，重新进入 `send_email_to_me` 函数，`interrupt()` 这次返回 `resume` 字典；工具自己校验 `choice / draft_hash / approved_by`，按策略决定发送/拒绝，返回 JSON 给 ToolNode→模型→最终回答。**
