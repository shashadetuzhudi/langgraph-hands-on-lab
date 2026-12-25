# M6 技术重点：interrupt、Command(resume)、工具审批与持久策略

> 2026-12-25。配合 [技术总结_M6.md](技术总结_M6.md)、[笔记.md](笔记.md)、[真实邮件chat_框架与调用流程.md](真实邮件chat_框架与调用流程.md)。
> 集中拆解几个最容易混淆的问题：`interrupt` 到底在哪暂停？谁捕获 `__interrupt__`？为什么 `Command(resume)` 能回到工具内部？手写 StateGraph 与 `create_agent` 有什么不同？工具返回 JSON 框架会解析吗？模型幻觉怎么办？

---

## 1. 核心一句话

**`interrupt(payload)` 在节点/工具函数里发出暂停信号；LangGraph 运行时接住内部 `GraphInterrupt`、由 checkpointer 保存暂停点，并通过 `invoke` 返回值的 `__interrupt__`（或 `get_state(cfg).interrupts`）告诉你“暂停了、待审批内容是什么”。之后你在外层用同 thread 的 `Command(resume=值)` 恢复，运行时重新进入被暂停的节点/工具函数，这次 `interrupt()` 直接返回你传的 `resume` 值；后面的校验、批准、拒绝、发送都是我们的业务代码。**

- 框架负责：**暂停 + 存档 + 恢复入口 + 把 resume 值送回挂起的 `interrupt()`**。
- 我们负责：**payload 内容、resume 协议（action/choice/approved_by/draft_hash…）、校验规则、批准/拒绝后的动作、发送/策略/审计**。
- 没有任何“框架自动确认”或“框架自动发信”。

---

## 2. 暂停是怎么被捕获的

### 2.1 原生 StateGraph（手写图 exp1–3）

`mail_lab.py`：

```python
def approval_gate(state):
    ...
    raw = interrupt(payload)      # 暂停点在这里；恢复时这里返回 resume 值
    # 校验 raw，返回 decision/reason/...
...
builder.add_edge(START, "draft_email")
builder.add_edge("draft_email", "approval_gate")
builder.add_conditional_edges("approval_gate", route_after_approval, ...)
graph = builder.compile(checkpointer=checkpointer)
```

调用方：

```python
result = graph.invoke(init, cfg)
payload = result["__interrupt__"][0].value     # 捕获暂停的方式（之一）
snap = graph.get_state(cfg)
# snap.next == ('approval_gate',)
# snap.interrupts[0].value == payload
```

- 第一次执行到 `interrupt(payload)`：框架内部抛 `GraphInterrupt`；**我们不用写 `try/except`**；运行时接住它、把待执行节点 `approval_gate` 及挂起 interrupt 存入 checkpointer，然后正常 return，结果里有 `__interrupt__`。
- 没有 checkpointer 时不能暂停/恢复（`build_mail_graph(None)` 报错）。
- 暂停时 `next` 指向 `approval_gate`；`draft_email` 已完成；`send_email`/`report_rejected` 尚未执行。
- 恢复时 `graph.invoke(Command(resume=...), cfg)`：运行时按 `cfg.thread_id` 找到暂停快照，**从 `approval_gate` 函数开头重新进入**（不是从 interrupt 下一行）；这次 `interrupt()` 返回 `resume` 值赋给 `raw`；之后 `approval_gate` 的校验代码继续执行。**interrupt 之前的代码会重跑**，所以 interrupt 前不能有发送/写库/扣费等副作用。

### 2.2 `create_agent` 真实邮件版

真实邮件版没有顶层 `approval_gate` 节点；`interrupt(payload)` 写在工具 `send_email_to_me` 内（`real_mail_tools.py`）。`create_agent(model, tools=[天气工具, send_email_to_me], checkpointer=SqliteSaver)` 自动构建模型↔ToolNode 循环。

- 第 1 次 `agent.invoke({"messages":[HumanMessage(text)]}, cfg)`：模型先调天气工具，再发出 `send_email_to_me(subject,body)` 的 tool_call；ToolNode 执行该工具 → 到 `raw = interrupt(payload)` 暂停。
- 返回值同样有 `result["__interrupt__"]`（payload 是待审批邮件具体内容）；CLI 用 `while result.get("__interrupt__"):` 捕获，读 y/n/A，再 `agent.invoke(Command(resume=resume), cfg)`。
- 恢复时运行时重新进入的是**被暂停的那次工具调用**：`send_email_to_me` 从头执行，`raw = interrupt(payload)` 这次返回 resume 字典；工具校验/策略/发送/审计后返回 JSON 字符串；ToolNode 把它包装为 `ToolMessage` 追加到 messages；模型节点再调用模型生成最终回答，`agent.invoke(Command(...))` 才返回最终 State（没有 `__interrupt__`）。
- 完整组件图/时序图见 [真实邮件chat_框架与调用流程.md](真实邮件chat_框架与调用流程.md)。

**对比：**

| | 手写图 exp1 | 真实邮件 chat / 极简 add chat |
|---|---|---|
| interrupt 所在 | 顶层节点 `approval_gate` | 工具函数 `send_email_to_me` / `add`（由 ToolNode 调用） |
| 暂停任务 | `approval_gate` 节点 | 内部 ToolNode 中的这次工具调用 |
| 第一次 `invoke` 返回 | 含 `__interrupt__`、`next=('approval_gate',)` | 含 `__interrupt__`（消息里有之前工具调用，待恢复工具调用） |
| 恢复后进入 | `approval_gate` 函数开头 | 工具函数开头（同一次调用的参数） |
| 决定发送 | `approval_gate` 返回 decision → 条件边 `route_after_approval` → `send_email` 节点 | 工具内 `decision=="approve"` → 直接 `sender.send(...)`；工具 JSON 成为 ToolMessage 回给模型 |
| 捕获暂停 | `result["__interrupt__"]` 或 `get_state().interrupts` | 同样 `result.get("__interrupt__")` |

---

## 3. `Command(resume=...)` 到底是什么

- 它是**恢复入口**，不是 `update`/`goto`；`Command(resume=值)` 的 `值` 就是挂起 `interrupt()` 这次要返回的东西。
- `resume` 值格式完全自定义：手写版是 `{"action":"approve","approved_by":"alice","draft_hash":...}`；真实邮件/极简 add 版是 `{"choice":"y"/"n"/"A","approved_by":user_id,"draft_hash":...}`（add 只有 `choice`）。框架不解释这些字段。
- 必须用**同一 `thread_id` 的 cfg**：`{"configurable":{"thread_id":"mail-approve"}}`；换 thread 不会恢复旧暂停。错 thread 实测只会新起草停在待审批、不碰原 thread、不外发。
- 恢复的节点/工具会从头重跑；任何 interrupt 之前的代码（重建 payload、重算 hash、读当前策略）会再执行一遍。这也是为什么校验必须在 interrupt 返回后进行、副作用必须放在 interrupt 之后。
- `action`/`choice` 不是 LangGraph 的 goto；手写版真正下一个节点由 `route_after_approval` 根据 `decision` 决定；工具版由工具内部 if/elif 决定。

---

## 4. 审批协议与安全校验（手写实验版）

```python
# payload：给审批人看的具体邮件
{"type":"email_approval_request","to":...,"subject":...,"body":...,"cities":[...],"sources":[...],
 "draft_hash": sha256(canonical_json(to,subject,body)), "idempotency_key":"mail-"+hash[:16]}

# resume 值（自己定义）
{"action":"approve","approved_by":"alice","draft_hash":payload["draft_hash"]}
{"action":"reject","rejected_by":"alice","reason":"正文数据不对"}
```

`approval_gate` 恢复后的校验顺序：

1. `raw` 不是 dict → `invalid_resume_format`；
2. `action=="reject"` → 保留 `rejected_by/reason`，`status=rejected`，零外发；
3. `action!="approve"` → `invalid_action`，零外发；
4. **当前草稿重算哈希** `current_hash = sha256(state.to,state.subject,state.body)`；若 `current_hash != state["draft_hash"]` → `draft_modified_after_draft`（防 `update_state` 改了 body 但旧 draft_hash 还在）；
5. 若 `raw["draft_hash"] != current_hash`（旧批准、错哈希、缺失）→ `draft_hash_mismatch`；
6. 全部通过才 `decision=approve, approved_by, approved_hash=current_hash, approved_at`。

然后 `route_after_approval`：approve → `send_email`；其他 → `report_rejected`。`send_email` 再校验 `decision=approve`、`approved_hash=current_hash=state.draft_hash`，并检查 `state.sent` 已 True 则跳过（重复保护），通过才写本地 outbox JSONL 假发送记录（含 idempotency_key/approved_by/approved_at/sent_at/draft_hash/approved_hash…）。

**为什么 `update_state` 篡改能测出来？** `update_state(cfg, {"body": "被改的正文"})` 只合并 body，不会自动重算我们的应用层 `draft_hash`；恢复时重新算 current_hash 与旧 state.draft_hash/旧 resume hash 不同，所以被拒。如果只比较 `raw.draft_hash == state.draft_hash`（旧==旧）会错误通过并发送被篡改内容——这就是必须重算当前字段哈希的原因。

**重复点击/重复 resume**：完成后再次 `Command(resume=...)` 当前状态机不会产生第二封；`send_email` 有 `state.sent` 守卫；但“外部发送成功、checkpoint 尚未写入”的崩溃窗口仍可能重复发送，最终可靠 exactly-once 是 **M7** 的持久幂等/事务 outbox/补偿问题，别把 M6 当作完整生产可靠性。

---

## 5. 真实邮件工具内部审批与持久策略（M6 进阶）

`real_mail_tools.py` 的 `send_email_to_me(subject, body)`：

- **收件人固定**：`recipient = sender.recipient`（来自 `config.toml [email].to_addr`，缺省 `from_addr` 自己）；模型工具 schema 只有 subject/body，不能指定 `to`。
- 工具入口算 `current_hash=sha256(to+subject+body)`、`idempotency_key=mail-hash[:16]`；读 `policy_store.get(user_id)`。
- 策略分支：
  - `ask`：`raw = interrupt(payload)` → 恢复后校验 `raw.draft_hash == current_hash`、`raw.approved_by == user_id`、`choice` 合法。`choice="y"` 本次批准（`user_approved_once/user_single_approve`）；`"n"` 拒绝（`user_rejected`，零发送）；`"A"` 先 `policy_store.set(user_id,"always_approve")` 再批准（`user_always_approve`）；非法值拒绝。
  - `always_approve`：不调用 interrupt，直接 `decision=approve`、`reason=persistent_policy_always_approve`、`approved_by=policy:user`，发送。
  - `always_reject`：不调用 interrupt，直接拒绝，零发送。
- 只有 `decision=="approve"` 才调用 `sender.send(...)`；`send_failed` 如实返回 `status=send_failed,sent=False`；`real_mail_audit.jsonl` 写决策/策略前后/发送结果/时间等（不含正文全文、password）。
- `approval_policies.sqlite` 按 `user_id`（CLI `--user`）保存策略，**不是按 thread_id**；因此 `A` 后同 user 的新 thread/新进程自动同意。`/调整审批策略` 是 CLI 外层命令（`real_mail_chat.py:166`），在调用 `agent.invoke` 前 `continue`，不发给模型；`always_reject` 为便捷附加策略。
- `SMTPSender` 用 `smtplib.SMTP_SSL`（QQ 邮箱 465）或 STARTTLS；真实凭据从本地 gitignored `config.toml [email]` 读取，不打印/不入库；`LocalFileSender` 只写本地 `.eml` 用于演练。

---

## 6. 工具返回 JSON、模型、状态和幻觉

### 6.1 `add` 的返回值谁解析？

```python
@tool
def add(a:int, b:int) -> str:
    payload = {"type":"add_permission_request","tool":"add","a":a,"b":b}
    raw = interrupt(payload)
    if raw.get("choice") == "y":
        return json.dumps({"status":"approved","a":a,"b":b,"result":a+b})
    return json.dumps({"status":"denied","reason":"user_denied"})
```

- 框架**不解析** `"result"`；它把整个 JSON 字符串包装为 `ToolMessage(content='{"status":"approved",...,"result":579}', name="add", tool_call_id=...)` 放进 `messages`。
- `create_agent` 的模型节点再次调用 LLM，把完整 messages（含 ToolMessage 文本）交给模型；**模型自己理解 JSON**，结合 system prompt/工具描述生成最终 `AIMessage`。`main` 里 `result["messages"][-1].content` 是最后这条 AIMessage 的自然语言内容，不是工具 JSON 的直接字段。
- `"result"` 只是我们自定义的 JSON 键名；叫 `"sum"` 也可以。宿主若要用工具值，可自己 `json.loads(tool_message.content)["result"]`，或用 `response_format="content_and_artifact"` 把给模型看的和给程序用的分开。
- `main()` 里的 `result = agent.invoke(...)` 只是局部变量名；`agent.invoke` 返回整份 Agent State（主要是 `messages`）；没有框架固定 `result` 字段。`MailState` 只是手写 `mail_lab.py` 的 State；`create_agent` 用内置 AgentState（主要是 `messages`），极简 `add` 不需要自定义 State。

### 6.2 模型不会幻觉吗？

会。工具结果能降低幻觉，不能消灭幻觉：模型可能抄错数字、把 `denied` 读成已完成、忽略 status、在长上下文/提示注入下出错。工程上分层：

1. **确定性代码负责关键事实/权限/副作用**：`a+b` 由 Python 算；是否批准由 `interrupt` + 校验 + 策略决定；是否发送由 `sender.send` 实际结果决定；审计记录是独立事实源；
2. **Prompt/工具描述只做引导**，不是安全边界；
3. **校验/结构化输出/程序渲染**：关键结果可由宿主直接展示或校验最终回答与 ToolMessage/审计是否一致；
4. **测试/观测**：打 ToolMessage 与最终回答，离线 FakeModel 测分支，检查“宣称动作 vs 审计 sent/status”一致性。

在 `add` 示例里：`y` 时 Python 算出的 `result=579` 是权威值，模型只转述；`n` 时根本没有执行 `a+b`，审计/工具返回 `denied`，模型只是被提示要求如实回答。即使模型嘴硬说“已算完”，也不能改变 `ToolMessage`/实际发送/审计事实。M6 核心边界是**模型管表达，代码管事实、权限和副作用**。

---

## 7. 三种实现方式怎么选

| 需求 | 推荐写法 |
|---|---|
| 学习 interrupt/校验/状态/cp 细节，或需要精确自定义审批节点与分支 | 原生 `StateGraph` 手写 `approval_gate` 节点（exp1–3） |
| 真实 LLM + 多工具自动循环，某个工具执行前需人工审批 | `create_agent` 把审批放进该工具函数内（真实邮件版）；CLI 外层捕获 `__interrupt__` |
| 想看最小工具审批效果 / 教原理 | 单文件 `create_agent` + 唯一工具 `add`，`interrupt` 在工具内，`y/n` 恢复（§13） |
| 审批策略跨会话、`A` 始终同意/可调整 | 在工具外接应用自己的持久策略存储（`ApprovalPolicyStore` SQLite），不要放进可被模型调用的工具/State |
| 跨进程暂停恢复 | compile 时用 `SqliteSaver` + 同一 thread_id；InMemorySaver 仅当前进程 |

一句话：**手写图让你看到所有控制流与校验；`create_agent` + 工具内 `interrupt` 适合标准 Agent；持久策略/身份/审计放在工具外的受信存储与宿主代码里。**
