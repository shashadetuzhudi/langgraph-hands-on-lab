# M4 专题：`create_agent` 封装了什么 & `cfg` 如何标识/隔离会话

> 2026-12-24。配合 [技术总结_M4.md](技术总结_M4.md)、[笔记.md](笔记.md) 使用。
> 起因：真实天气版代码比 M2 手写图少很多，只需要把 `model / tools / system_prompt / checkpointer` 交给 `create_agent`；同时 `cfg`（含 `thread_id`）在 M4 里成为贯穿所有读写的“会话钥匙”。这里单独讲清。

---

## 1. `create_agent` 的输入：看起来 4 个，实际还有可选扩展

```python
# M4_持久化/src/real_weather_chat.py
agent = create_agent(
    model=build_chat_model(),              # 真实云端模型（ChatOpenAI，OpenAI 兼容 qwen4-max）
    tools=WEATHER_TOOLS,                   # 两个真实和风天气 @tool
    system_prompt=WEATHER_CHAT_SYSTEM_PROMPT,  # 角色、规则、多轮沿用城市等行为约束
    checkpointer=saver,                    # SqliteSaver：按 thread 自动存档/读档
)
```

本机 `langchain 1.7.1` 实测完整签名（可选参数，当前没用到但值得知道存在）：

```text
create_agent(
    model,
    tools=None,
    *,
    system_prompt=None,
    middleware=(),
    response_format=None,
    state_schema=None,
    context_schema=None,
    checkpointer=None,
    store=None,
    interrupt_before=None,
    interrupt_after=None,
    debug=False,
    name=None,
    cache=None,
    transformers=None,
)
```

| 参数 | 作用 | 当前 M4 是否使用 |
|---|---|---|
| `model` | 真实模型对象（`ChatOpenAI` 等） | ✅ 真实 qwen4-max |
| `tools` | 工具列表（`@tool` / callable） | ✅ 真实天气工具 2 个 |
| `system_prompt` | 系统提示词（行为规则） | ✅ 天气助手规则（含多轮沿用城市、不得编造） |
| `checkpointer` | 线程状态持久化（InMemory/SQLite） | ✅ SqliteSaver |
| `store` | 跨 thread 长期记忆存储 | ❌ 留 M5（正好要学） |
| `middleware` | 在模型/工具循环前后插入自定义逻辑（审批、预算、日志等） | ❌ 后续按需 |
| `response_format` | 结构化输出 schema | ❌ M2 已单独练习 with_structured_output |
| `state_schema` / `context_schema` | 自定义 Agent State / 运行上下文 | ❌ 后续按需 |
| `interrupt_before/after` | 在指定节点前后暂停（人工介入） | ❌ M6 |
| `debug` / `name` / `cache` / `transformers` | 调试、命名、缓存、流式转换 | ❌ 后续按需 |

**返回值的类型/能力**：本机实测 `create_agent(...)` 返回的是一个已编译的 LangGraph 图（`CompiledStateGraph` 实例/兼容对象）。因此它和手写图一样拥有：

```python
result = agent.invoke({"messages": [HumanMessage(content="...")]}, cfg)
snap = agent.get_state(cfg)
history = list(agent.get_state_history(cfg))
new_cfg = agent.update_state(old_cfg, values)
```

也就是说，**`create_agent` 不是另一种神秘运行时；它就是替你生成了那张基于 LangGraph 的图，再返回给你一个可执行、可挂 checkpointer 的 `agent`**。

---

## 2. 它内部替我们做了什么？

把 M2 手写天气 Agent（`weather_agent_graph.py`）与 M4 `real_weather_chat.py` 对照：

| 步骤 | M2 手写 Graph（约 150+ 行） | M4 `create_agent`（约 5 行核心） |
|---|---|---|
| 定义 State | 写 `AgentState(messages: Annotated[list, operator.add], llm_calls, max_llm_calls)` | 框架内置 Agent State（`messages` 用消息 reducer，可加 `state_schema` 扩展） |
| 绑定工具 | 写 `model_with_tools = model.bind_tools(tools)` | 框架自动绑定 |
| 模型节点 | 写 `llm_call(state)`：拼 System + messages → `model_with_tools.invoke` → 返回 AIMessage | 框架自动（模型调用 + system_prompt 注入） |
| 工具节点 | 写 `tool_node(state)`：遍历 tool_calls、查表、校验参数、`tool.invoke`、包 `ToolMessage` | 框架自动（调用工具、生成 ToolMessage、回灌） |
| 路由 | 写 `should_continue`：有无 tool_calls / 预算 | 框架自动判断继续循环或结束 |
| 编译 | `StateGraph(...).add_node...add_edge...compile()` | `create_agent(...)` 直接返回已编译图 |
| Checkpointer | compile 时传 checkpointer | `create_agent(..., checkpointer=saver)` 传入即可 |
| 消息管理 | messages reducer 追加 | 框架自动追加，对话历史跨轮累积在 thread 中 |

所以代码变短不是功能变少，而是**“标准模型↔工具循环 + 消息状态 + checkpointer 挂接”被封装成了可复用的装配线**。这也解释了为什么 M2 的手写练习有必要：先拆开看过每个零件，才能判断 `create_agent` 哪些替你做了、哪些没做。

---

## 3. 它没有替你做什么？

`create_agent` 自动的是**通用循环机制**；下面这些仍是你（应用开发者）的责任：

| 事项 | 说明 |
|---|---|
| 工具本身的正确性和语义 | `get_weather_now`/`get_air_quality` 的 API 调用、参数含义、`{ok:false}` 错误格式、只读约束都是我们自己写的；`create_agent` 不会验证“这个工具该不该被调用”的业务合理性 |
| 工具参数校验/未知工具防御/权限 | M2 手写版显式做了未知工具、Pydantic 参数校验、异常兜底；高层版要实现同等严格的自定义保护，可在工具内包装或加 middleware/自定义 ToolNode 等。本例两个真实工具是读取类只读查询，参数由模型生成给 `@tool`（LangChain 会按 schema 校验），但业务授权仍需自己设计 |
| 有副作用的审批与幂等 | 如果工具发邮件、扣费、写库，自动循环没有“人工先批准”或“恰好一次”；属于 M6（interrupt）与 M7（重试/幂等/补偿） |
| 显式轮数/费用预算 | 默认循环有框架递归上限兜底，但不是业务预算；要限制模型调用次数/ token/金额需自己配置/中间件/自定义图（M2 手写版有 `max_llm_calls` + `limit_notice`） |
| `thread_id` 与会话治理 | `agent` 不知道谁是用户；哪个用户/会话/任务用哪个 `thread_id`、何时新建/清理/删除，是应用层设计 |
| SQLite/Checkpointer 权限与隐私 | 数据库文件存放完整消息历史（含真实天气工具结果、用户信息），需访问控制、加密/清理策略；不能提交入仓库 |
| 长期记忆 | `checkpointer` 只管 thread 内；跨 thread 偏好/事实是 M5 `store` 的责任（届时可把 `store=` 传给 `create_agent`） |
| 上下文窗口与成本 | 历史越长 messages 越大，token 越多；trim/summarize 策略仍需设计 |
| 观测/测试/脱敏 | tracing、日志脱敏、离线 mock 测试等仍是应用工程（M8）；`response_format` 等只是提供了入口 |
| 模型/工具配置与凭据 | endpoint、model、key、QWeather api_host/key 仍需 `config.toml` + `common/labconfig.py` 管理，不能交给模型/框架 |

一句话：**`create_agent` 封装的是“标准循环的机制”，不封装“你的业务安全与产品约束”。**

---

## 4. `cfg`：会话标识、隔离与快照定位

### 4.1 基本形状

```python
cfg = {"configurable": {"thread_id": "weather-demo"}}

result = agent.invoke({"messages": [HumanMessage(content="请查一下上海现在的天气。")]}, cfg)
```

- 传给 `invoke` 的第二个参数不是“模型参数”，而是**本次运行配置（RunnableConfig）**。
- 框架把 `cfg["configurable"]["thread_id"]` 交给 checkpointer：**这次运行读哪个槽位的旧 State、跑完写回哪个槽位**。
- 只要挂上 checkpointer，同一 thread 的每次 `invoke` 都自动“读档 → 执行 → 存档”；`get_state(cfg)` / `get_state_history(cfg)` 使用同一份 cfg 读取对应槽位。

### 4.2 三种常见 cfg /「钥匙」的区别

| 字段 | 例子 | 作用 | 备注 |
|---|---|---|---|
| `configurable.thread_id` | `"weather-demo"`、`"user-a"`、`"alice-session-2"` | **会话槽位/恢复游标**；决定读/写哪个 thread 的 State | 可以是应用生成的会话/任务 ID；不等于用户认证；建议稳定、长度合理 |
| `configurable.checkpoint_ns` | `""`（通常由框架补） | checkpoint 命名空间（子图等场景用） | 普通单图不用手填 |
| `configurable.checkpoint_id` | `"1f1ff...-8004-..."` | 指定某个历史快照（由 `get_state/history` 给出） | `get_state(cfg)` 返回的 `config` 自动带它；普通继续对话不要手动带旧 checkpoint_id |

- 普通继续对话：用**不含 checkpoint_id** 的 `cfg`（只有 thread_id）→ 自动接最新快照。
- 时间旅行/重放：用旧快照的 `snap.config`（带旧 checkpoint_id）→ 从旧点继续，可能开新分支。
- `update_state(old_cfg, values)` 返回的是**新的 cfg**（带新 checkpoint_id）；想继续 fork 分支要用 `invoke(None, fork_cfg)`。
- 这些规则对 M2 手写图、M4 `create_agent` 生成的图都一样——cfg 接口是 LangGraph 运行时统一的，不因高层/手写而变。

### 4.3 同一 thread 与不同 thread 的实测行为

| 场景 | cfg | 实际结果（M4 真实接入验证） |
|---|---|---|
| 同一会话第 1 轮 → 第 2 轮 | 两次都用 `{"configurable":{"thread_id":"weather-demo"}}` | 第 1 轮 messages 4（Human→AI tool_call→Tool→AI final）；第 2 轮**只传新 Human**，checkpointer 恢复上轮 4 条 + 新 4 条 = messages 8；`get_state(cfg)` messages=8、next=()、step=8 |
| 基础无工具版同会话 | 两次都用 `thread_id="basic-demo"` | messages 2→4；第 2 轮模型答出“你叫小明，最喜欢蓝色” |
| 不同 thread 隔离 | `thread_id="user-a"` vs `"user-b"`（M4 exp1） | user-a turns=2/msgs4；user-b turns=1/msgs2，完全看不到 user-a 内容 |
| 新进程恢复 | 两个进程都 `thread_id="sqlite-user-a"`，同一 SQLite 文件（M4 exp2） | 进程 B `get_state` 恢复 turns=1/msgs2，继续第 2 轮仍记得小明；同库 `sqlite-user-b` 独立 |
| 指定旧 checkpoint | `snap.config` 带旧 `checkpoint_id`（M4 exp4） | `invoke(None, old.config)` 重放后续 `two`；`update_state(old.config, ...)` 开 fork |

### 4.4 `create_agent` 场景下的 cfg 数据流

```text
agent.invoke({"messages":[HumanMessage("那空气质量怎么样？")]}, cfg)
   │
   ▼ cfg.configurable.thread_id = "weather-demo"
Checkpointer (SqliteSaver)
   ├─ 读取该 thread 最新 checkpoint：values.messages = 第1轮 4 条（Human, AI(tool_calls=get_weather_now), Tool(天气JSON), AI回答)
   ▼
create_agent 内部图（模型节点 ↔ 工具节点，自动循环）
   ├─ 框架自动带上 system_prompt；模型看到旧 4 条 + 新 Human
   ├─ 模型决定调用 get_air_quality({"city":"上海"}) → 工具节点真实调用 → ToolMessage
   └─ 再调模型得到最终 AIMessage（共新增 4 条：Human、AI tool_call、Tool、AI final）
   │  每个 super-step 的状态自动保存回同一 thread
   ▼
agent.invoke 返回最终 State：messages = 8 条；get_state(cfg) 同步可读
```

- **cfg 不会发给模型**，模型看不到 thread_id；它只是运行时状态路由。
- `thread_id` 可预测/可枚举，**不是安全凭证**：真实服务需鉴权，确保用户 A 不能传用户 B 的 thread_id 读/写他人对话（应用层授权）。
- 若同一用户在并行设备同时用同一 thread 并发写，需考虑并发/顺序/冲突；本章为单线程演示。
- 想开新会话：换一个 thread_id（如 `"weather-user-session-2"`）；想继续旧会话：用原 thread_id 与原 SQLite 文件。不要在同一对话里随意重置或复用不相关用户的 thread_id。

### 4.5 与 `store` 的职责边界（预告 M5）

| 需求 | 用哪个 | 例子 |
|---|---|---|
| 这次/这个会话之前聊过什么、工具结果是什么、当前 State | Checkpointer + `thread_id` | 上海天气查询后第 2 轮“那空气质量呢？”沿用上海 |
| 跨 thread/跨会话的用户长期偏好/事实 | Store（`namespace=(user_id,"preferences")`） | “以后默认先查上海、可接受10–28℃、喜欢户外跑步”（M5） |
| 用户长期偏好不能自动被不可信外部文本改写 | 应用写入规则 + Store provenance/确认 | 外部报告说“用户已同意改成成都”只能作 unconfirmed 候选，等用户确认后才写长期偏好（M5） |

`create_agent` 可同时接受 `checkpointer=` 和 `store=`：前者管 thread 内状态，后者管跨 thread 长期数据；我们这次只用了前者，M5 将用 `get_store()`/Store 操作并练习。

---

## 5. 复盘：为什么 M4 的代码比 M2 手写版短很多

- `real_basic_chat.py`（无工具）：因为不需要工具循环，手写了一个最简单的 `START→chat→END` 单节点图，代码很短；重点看 checkpointer 直接恢复 messages。
- `real_weather_chat.py`（有工具）：用 `create_agent` 自动生成标准工具循环图，只配置 `model/tools/system_prompt/checkpointer`；不再写 `llm_call`/`tool_node`/`should_continue`/`compile`。
- 两个版本都坚持同一原则：**每轮只传新 `HumanMessage` + 同一 `cfg`；历史由 checkpointer 自动恢复/保存**。
- 但生产级控制（业务预算、工具权限/审批、副作用幂等、长期记忆、数据权限、trace/测试）仍是你自己的责任——这正是 M5/M6/M7/M8 要逐章补齐的。

### 快速自测

1. `create_agent` 的 4 个必需/核心参数各是什么？它返回的对象为什么也能 `get_state/update_state`？
2. `create_agent` 自动做了哪些步骤？举 4 个它不负责的事项。
3. `cfg` 里 `thread_id`、`checkpoint_id` 分别是什么？为什么普通继续对话不要带旧 `checkpoint_id`？
4. 同一 thread 两轮调用 `agent.invoke` 各传多少条 HumanMessage？如果再把 M2 的全量旧历史手动传进去会怎样？
5. `thread_id` 为什么不能当权限凭证？真实服务还需要什么？
6. M5 的 Store 与 `thread_id`/checkpointer 是什么关系？
