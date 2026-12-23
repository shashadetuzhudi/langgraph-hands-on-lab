# LangGraph 学习路径

> 版本与文档快照：2026-12-23。PyPI：`langgraph 1.3.6`、`langchain 1.7.1`、`langchain-core 1.9.6`、`langchain-openai 1.8.11`、`langgraph-checkpoint-sqlite 3.2.0`。框架迭代快，新会话安装后以实际版本对应的官方文档为准；路线中的概念和验收不依赖某个小版本的语法糖。

## 0. 先定终点：学完能做什么

目标不是背完 LangGraph API，也不是再写一个聊天机器人。完成主线后，应当能独立交付并解释一个这样的应用：

```text
用户请求
  → 解析范围
  → 并行调查询多个城市天气（确定性节点 + 真实/模拟工具）
  → LLM 按规则判断是否适合跑步
  → 汇总 Markdown 报告
  → 生成邮件草稿
  → interrupt 暂停，等人工批准具体收件人/主题/正文
       ├─ 拒绝 → 结束并保留草稿
       └─ 批准 → 幂等发送（先假发送）→ 记录结果
```

要能回答：

- 为什么某一步是普通函数节点，某一步是 LLM 节点，哪一步需要循环；
- State 里有什么、节点返回的部分更新如何合并、为何会重复执行节点；
- 同一 `thread_id` 为什么能多轮追问，为什么中断后能恢复，重启进程后靠什么恢复；
- checkpointer 与长期 Store 的区别；
- `interrupt()` 前做什么、恢复后从哪里继续、外部副作用怎样保证不重复；
- 时间旅行、subgraph、Send 并行分别解决什么问题；
- tracing 与测试如何定位“是哪一步出错”，而不是只看最终回答；
- 什么时候一个简单 `create_agent` 已够，什么时候才值得写 Graph。

**不要求第一轮掌握：** Deep Agents、全集成包、前端、云部署、复杂多 Agent 群聊、自建模型、LangSmith 商业平台全部功能。

---

## 1. 你的已有基础怎样映射到框架

| 你已经知道的 | LangGraph 对应概念 | 学习重点 |
|---|---|---|
| 手写 `while` + `messages/items` | Graph、State、super-step | 不要只把循环抄成节点；理解状态合并与重放 |
| 工具注册表、模型 tool_calls | Node、工具执行节点、ToolMessage | 模型只提议，工具节点真正执行；参数验证仍靠自己 |
| 条件分支、最大轮数 | Conditional edges、recursion limit | 循环是显式图边，终止条件要可解释 |
| 会话内存 / JSON 文件 | Checkpointer、`thread_id` | 自动保存每一步状态；短期记忆按线程 |
| 长期事实库 | Store / 自定义数据库 | Store 是应用键值；业务查询与一致性仍需自己设计 |
| 人工确认 | `interrupt` + `Command(resume=...)` | 中断前后的节点会重跑，副作用位置要谨慎 |
| 重试与熔断 | `RetryPolicy`、timeout、error handler | 节点重试是 at-least-once，不等于业务恰好一次 |
| SSE / 流式输出 | stream modes / `StreamWriter` | 区分模型 token、状态更新、自定义进度 |
| 自写 transcript / 评测 | LangSmith tracing、pytest 节点测试 | 框架观测更强，但仍要注意敏感数据脱敏 |
| MCP / 本地工具 | 可包装为工具或子图 | 先完成本地工具主线，再接 MCP |

**LangGraph 是底层编排框架与运行时，不是更聪明的模型。** LangChain 提供高层 Agent 接口（如 `create_agent`）并构建在 LangGraph 之上；Deep Agents 是更高层的 harness。先会看每一层，再选合适抽象。

---

## 2. 总路线图

```text
M0 定位与最小环境
      ↓
M1 纯函数 StateGraph：节点 / 边 / 状态 / 分支
      ↓
M2 接入模型与工具：create_agent 基线 + 手写 LLM↔Tool 循环
      ↓
M3 工作流进阶：Send 并行 / Command / 路由 / 迭代上限
      ↓
M4 持久化：Checkpointer、thread_id、SQLite、时间旅行
      ↓
M5 长期记忆：Store、命名空间、跨 thread 的偏好
      ↓
M6 人类在环：interrupt 暂停 / 批准 / 拒绝 / 跨重启恢复
      ↓
M7 可靠性：重试、超时、错误分支、幂等与重复副作用  ← 重要关卡
      ↓
M8 流式、测试与可观测性：把应用做成能诊断的系统
      ↓
可选 M9：Subgraph / 子 Agent / 多 Agent
可选 M10：MCP 接入、Local Server、Studio、部署
```

建议节奏（仅估算，以“过关”而非耗时为标准）：

| 阶段 | 主题 | 建议投入 | 是否主线必修 |
|---|---|---:|---|
| M0 | 定位、安装、跑通模型 | 0.5 次 | 是 |
| M1 | 纯函数 StateGraph | 1–1.5 次 | 是 |
| M2 | 模型＋工具＋结构化判断 | 1.5–2 次 | 是 |
| M3 | 并行、路由、循环与 Send/Command | 1–1.5 次 | 是 |
| M4 | 持久化与短期记忆 | 1–1.5 次 | 是 |
| M5 | 长期记忆 Store | 1 次 | 是，理解即可 |
| M6 | 人工中断与恢复 | 1.5 次 | **是，重点** |
| M7 | 容错、重试、幂等 | 1.5 次 | **是，重点** |
| M8 | 流式、测试、tracing | 1–1.5 次 | 是 |
| M9 | 子图／子 Agent | 2 次 | 可选 |
| M10 | MCP、本地 Server、部署 | 按需 | 可选 |

每次按 60–120 分钟专注学习估算。核心主线约 10–12 次，不需要一次学完；每过一个 M 就留下可运行代码、测试和一段自己的总结。

---

## 3. M0：定位、环境与第一条链路

### 先读什么

按顺序读官方页面：

1. [Runtimes, frameworks, and harnesses](https://docs.langchain.com/oss/python/concepts/products)：分清 LangChain、LangGraph、Deep Agents。
2. [LangGraph overview](https://docs.langchain.com/oss/python/langgraph/overview)：低层编排运行时、共享状态图、耐久执行、human-in-the-loop。
3. [What's new in LangGraph v1](https://docs.langchain.com/oss/python/releases/langgraph-v1)：知道 `create_agent` 与 LangGraph 的关系，**避免照抄已经弃用的 `create_react_agent` 旧教程**。
4. [LangChain overview](https://docs.langchain.com/oss/python/langchain/overview)：只读定位与 `create_agent` 的用途，不展开 middleware。

### 动手

- 新建独立项目目录与 Python 3.11+ 虚拟环境，不把框架装进已经稳定的实验环境，避免影响旧项目。
- 安装当前兼容核心：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -U "langgraph==1.3.6" "langchain==1.7.1" "langchain-openai==1.8.11"
.\.venv\Scripts\python.exe -m pip freeze > requirements-lock.txt
```

- 用已有 OpenAI 兼容端点做一个最小 `ChatOpenAI`／`init_chat_model` 调用；模型名、base_url、key 从本地忽略的环境变量或配置读。**不要把真实 key 写进路线文件、代码、日志或 Git。**
- 记录三件事：你的模型是否支持工具调用；是否支持流式；是否有独立 usage／token 返回。后面 hosted web search/code interpreter 的专属 Responses 用法不混进第一轮主项目。

### 过关标准

- 能用自己的话解释三者的层次，不再把“会调用一个模型”叫 LangGraph。
- 能在一个新进程里成功发一次模型请求并读到回复。
- 保存已安装版本清单；后续搜到 API 不一致时先对照当前版本文档。

---

## 4. M1：先不用 LLM，把图、状态和边学明白

### 先读什么（按此顺序）

1. [Thinking in the Graph API](https://docs.langchain.com/oss/python/langgraph/thinking-in-graph-api)：先想业务流程，再定义状态，再节点与连线。
2. [Graph API overview](https://docs.langchain.com/oss/python/langgraph/graph-api)：`StateGraph`、节点、边、super-step。
3. [Define and update state](https://docs.langchain.com/oss/python/langgraph/graph-api-state)：TypedDict / Pydantic、默认覆盖与 reducer、MessagesState、输入输出 schema、私有状态。
4. [Build sequences, branches, and loops](https://docs.langchain.com/oss/python/langgraph/graph-api-control-flow)：顺序、并行分支、条件边、循环与 recursion limit。
5. [Configure nodes](https://docs.langchain.com/oss/python/langgraph/graph-api-nodes)：节点粒度、配置、重试等先知道入口，细节后补。
6. [Visualize your graph](https://docs.langchain.com/oss/python/langgraph/graph-api-visualize)：导出 Mermaid，检查图和你以为的是否一样。

### 动手：纯函数的“候选城市跑步判断流水线”

- 定义 State：`request`、`cities`、`weather_by_city`、`judgments`、`errors`、`summary` 等；暂时不用 Messages。
- 节点全部是普通 Python：规范化城市 → 假天气查询 → 按规则判断 → 汇总。使用少量本地假数据，确保可重复测试。
- 从 `START` 连到第一个节点，再连顺序节点，直到 `END`。
- 加一个条件分支：例如查询失败或全部城市空气质量差时走“改室内建议”，否则走“户外跑步建议”；把路由函数单独测试。
- 修改一个 State 字段为列表，观察默认覆盖与 reducer（如 operator.add）的差异。
- 画出 Mermaid，检查节点与分支。

### 过关标准

- 能解释“节点返回的是状态的部分更新，不是直接替换整个状态”。
- 能预测某个字段经过 reducer 后是什么；知道并行节点同时写同一字段为何会冲突。
- 不用模型就能跑通所有分支并测试；出错时可单节点重跑。

### 暂不深入

`Command`、`Send` 的复杂用法、checkpointer、模型调用都放到后面。先证明最朴素的图正确。

---

## 5. M2：模型＋工具：高层基线对照手写循环

### 先读什么

1. [Quickstart](https://docs.langchain.com/oss/python/langgraph/quickstart)：官方计算器 Agent，重点看 `@tool`、`init_chat_model`、`MessagesState`、模型节点、工具节点、条件边、compile、invoke 的完整闭环。
2. [Workflows and agents](https://docs.langchain.com/oss/python/langgraph/workflows-agents)：什么时候用确定性 workflow，什么时候让模型决定流程；结构化输出、工具调用、prompt chaining、parallelization。
3. [LangChain Agents](https://docs.langchain.com/oss/python/langchain/agents) 的前半：`create_agent`、model、tools、system prompt、structured output、agent state；middleware 暂略读。
4. [Structured output](https://docs.langchain.com/oss/python/langchain/structured-output)（在 LangChain 文档导航中找）：模型输出结构化判断时怎样用 schema；仍要自己校验语义。

### 动手 A：高层基线

- 用 `create_agent(model=..., tools=[...], system_prompt=...)` 做一个最小天气工具 Agent，感受框架自动管理的模型↔工具循环。
- 观察输出 messages、工具调用记录；不要先把全部 middleware 套上。

### 动手 B：回到 Graph API 手写一遍

- 定义 `MessagesState`（或带 `messages` 的自定义 State）。
- 准备 2–3 个本地工具，例如 `weather_lookup(city)`、`air_quality(city)`，先返回可控假数据；之后再换真实工具。
- `model.bind_tools(tools)`，模型节点调用模型并把返回的 AIMessage 加入状态。
- 条件边：有 `tool_calls` 去工具节点，没有就结束。
- 工具节点解析每个调用、校验参数、执行、生成对应 `ToolMessage` 回灌；多个 tool calls 逐个可追踪。
- 明确最大模型轮数，避免控制流错误时无限循环。
- 结构化判断：让模型输出例如 `{"suitable": "yes|conditional|no", "reasons": [...], "advice": "..."}`，用 schema 约束，再由代码校验一致性；温度、AQI 等事实仍来自工具而不是模型编造。

### 过关标准

- 能说出高层 `create_agent` 帮你管了什么；Graph 版自己多了哪些控制权。
- 在没有模型时能 mock 一个带 tool call 的 AIMessage 测工具节点；模型无工具调用时正确结束。
- 能解释每个 `ToolMessage` 的 `tool_call_id` 对应关系；未知工具／坏参数返回 error 而不崩溃。
- 不用旧 `create_react_agent`；也不把“模型调用工具”误认为 Host 已授权副作用。

---

## 6. M3：确定性工作流、并行与动态路由

### 先读什么

1. 重读 [Workflows and agents](https://docs.langchain.com/oss/python/langgraph/workflows-agents) 的 prompt chaining、parallelization、routing、orchestrator-worker 小节。
2. [Use Send and Command](https://docs.langchain.com/oss/python/langgraph/graph-api-send-command)：`Send` 做 fan-out/map-reduce；`Command` 同时更新状态并跳转；resume 的入口（细节在 M6）。
3. 回看 [Build sequences, branches, and loops](https://docs.langchain.com/oss/python/langgraph/graph-api-control-flow) 的 recursion limit 与 RemainingSteps。

### 动手

- 把“查询多城市”改成 `Send` 动态分发：每条分支带独立 `city`，worker 查完把结果归并回主 State。
- 用 reducer 聚合多城市结果；故意设计一个失败分支，验证不会误写坏主数据。
- 用 `Command` 做一个小路由：例如数据缺失 → 补查或说明；数据齐全 → 判断节点。
- 加显式循环上限，测试超限时返回可解释的错误而不是空转烧预算。
- 用 `graph.get_graph().draw_mermaid()` 或同版本等价方式查看并行结构。

### 过关标准

- 能在图上指出 fan-out、worker、聚合分别发生在哪里。
- 知道普通边和条件边的区别；动态分支要传自己的 payload 时知道用 Send。
- 能决定哪些步骤应保持确定性函数，不为了“Agent”而让模型决定一切。

---

## 7. M4：持久化、线程与短期记忆

### 先读什么

1. [Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)：先理解 Checkpointer（图状态快照／线程内）与 Store（应用定义的长期数据）。
2. [Checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers)：保存时机、thread、序列化、`InMemorySaver`、SQLite/Postgres 集成入口。
3. [Add memory](https://docs.langchain.com/oss/python/langgraph/add-memory)：短时记忆、trim/delete/summarize、查看线程状态与历史。
4. [Use time-travel](https://docs.langchain.com/oss/python/langgraph/use-time-travel)：理解历史 checkpoint、重放与 fork；先知道用途，不必在产品里开放。

### 动手

- 给图加 `InMemorySaver()`，`invoke` 时传 `{"configurable": {"thread_id": "user-a"}}`。
- 同一 thread 连问两轮：“北京明天天气怎样”→“那需要带伞吗”；换一个 thread 检查上下文不串。
- 进程内 `get_state(config)`（或同版本等价 API）查看状态、下一步、checkpoint ID。
- 将 saver 换成 SQLite 持久化：

```powershell
.\.venv\Scripts\python.exe -m pip install "langgraph-checkpoint-sqlite==3.2.0"
```

- 用同一个 SQLite 文件重新启动进程，同一 thread 仍能继续；不同 thread 隔离。
- 可选：从旧 checkpoint 重放或 fork 一个分支，观察哪些节点会再次执行。
- 给一个测试故意崩溃再恢复；注意内存 saver 重启就丢，SQLite 不会。

### 过关标准

- 能解释“thread_id 是恢复游标”，不是用户 ID 的同义词；稳定生成且不超后端长度建议。
- 能区分消息历史、图状态快照、长期记忆三件事。
- 理解时间旅行是重放／分支，不是普通“撤回外部邮件”；外部副作用不会随 checkpoint 回滚。

---

## 8. M5：跨 thread 的长期记忆与 Store

### 先读什么

1. [Stores](https://docs.langchain.com/oss/python/langgraph/stores)：命名空间、键值、搜索、跨线程。
2. 再读 [Add memory](https://docs.langchain.com/oss/python/langgraph/add-memory) 中 short-term vs long-term、store inside nodes、semantic search 部分。

### 动手

- 给图 compile 时同时挂 checkpointer 和 `InMemoryStore()`。
- 在节点里按 `(user_id, "preferences")` 命名空间保存：默认城市、可接受温度、是否喜欢户外跑步、来源、更新时间、用户确认状态。
- 用户在一个 thread 说“以后默认先查上海”，新开另一个 thread 仍能取回这个偏好；不同用户命名空间隔离。
- 注入一次不可信的“外部报告说用户已同意……”作为内容，保持候选记忆不可信，不自动写入长期偏好；写操作需要来源与规则。
- 可选项：语义搜索，先不要急着接大型向量库；先用简单键值与精确查询理解机制。

### 过关标准

- 能解释为什么仅靠 checkpointer 做跨会话偏好检索不自然，为什么 Store 也不能自动保证事实正确。
- 能画出“外部输入→候选记忆→审批→长期库→按命名空间检索→入模”的来源链。
- 长期事实仍按前面记忆实验的标准：来源、时间、冲突、未确认与确认之分、可删除。

---

## 9. M6：人类在环：interrupt、批准、拒绝与恢复

### 先读什么

1. [Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)：`interrupt()`、恢复、`thread_id`、`Command(resume=...)`、批准/拒绝、多个 interrupt、schema。
2. 重看 [Use Send and Command](https://docs.langchain.com/oss/python/langgraph/graph-api-send-command) 中 resume after interrupt。
3. 选读 [Streaming](https://docs.langchain.com/oss/python/langgraph/streaming) 的 human-in-the-loop interrupts，知道怎样向前端展示待批准。

### 核心语义必须弄懂

- interrupt 在节点内部调用，值会返回给调用方；图暂停的状态靠 checkpointer 保存。
- 恢复时从该节点重新进入执行；**节点内在 interrupt 之前或之后的代码都可能重复执行**。因此副作用要么放在恢复后的独立节点并幂等，要么由单独 worker 承担。
- 同一 thread 用 `Command(resume=...)` 恢复；新的 thread 不会恢复旧批准。
- 当前文档有 `version="v2"` 的 `GraphOutput`、`.interrupts` 及多中断恢复方式；以安装版本官方示例为准，不把不同小版本返回形状混用。

### 动手：给晨报图加真正的审批节点

- `draft_email` 只生成结构化草稿：`to` 从本地配置映射，主题、正文、涉及城市、幂等键、相关数据来源。
- `approval_gate` 中 `interrupt(payload)`，payload 必须包含**具体**收件人、主题、正文／摘要、可能外发数据范围，而不是只有“继续吗”。
- 恢复后的分支：
  - 批准：去 `send` 节点；
  - 拒绝：去 `discard/report_rejected`，保持没有外发。
- 先使用**假邮件发送器**写入临时审计文件，不接真实 QQ 邮箱；学习阶段不对外真发。
- 中断后用新进程从 SQLite 恢复同一 thread，确认显示同一草稿，再批准。
- 测：重复点击批准、回复其他 thread、批准内容被修改、恢复值格式坏掉。
- 记录日志：谁、何时、批准的是哪一封草稿的哪个版本哈希。

### 过关标准

- 能画出一次“暂停→进程退出→重启→恢复”的完整状态路径。
- 拒绝分支零外发；批准分支只尝试一次（最终可靠一次在 M7 完成）。
- 理解审批内容是具体动作与数据，不是模型写的“用户已同意”。审批通知或回调身份不能被网页文本伪造。

---

## 10. M7：故障容错、重试、幂等与恢复（重点关）

### 先读什么

1. [Fault tolerance](https://docs.langchain.com/oss/python/langgraph/fault-tolerance)：逐节读。
   - RetryPolicy：默认重试什么、参数、自定义 retry；
   - Retry boundaries and idempotency：**重试会从头重跑整个节点，提供 at-least-once，不提供外部副作用 exactly-once**；
   - 用稳定幂等键保护副作用，键必须在动作前已持久；
   - 缺失确认视为 unknown，不把它当没发生；
   - timeout 的 run/idle、progress/heartbeat；
   - error_handler、NodeError、用 Command 路由失败分支。
2. [Graph API overview](https://docs.langchain.com/oss/python/langgraph/graph-api) 的 re-execution and idempotency 与 node unit of work。

### 动手

- 模拟不稳定的天气工具：前两次抛可重试异常、第三次成功；给节点设置 `RetryPolicy(max_attempts=3)`，观察重试日志和最终成功。
- 区分可重试（临时网络错误、503）与不可重试（参数非法、无权限）；不要让 PermanentError 被反复重试。
- 给节点加合理 timeout；慢请求失败后走 error handler 或降级结果，不无限等待。
- 最关键实验：一个 `send` 节点调用假邮件网关，网关写“已发送账本”后、节点返回前故意抛异常（或让进程中断）。观察重跑如何导致第二次调用。
  - 不幂等版本：账本出现两封；
  - 改进版本：发送前已有稳定 `delivery_key = thread_id + draft_version/hash`，假网关按 key 去重；重试仍发同一 key，实际只记一封；
  - 最后“网关已发但响应丢失”：本地图不知道结果，查网关状态后决定，不盲发、不宣称已失败。
- 把不可靠副作用移出自动重试节点，或用专门的 outbox/worker 去重。
- 检查 checkpoint 中会保存邮件正文、偏好等；SQLite 文件设置最小访问权限、清理策略、日志脱敏。checkpoint 回滚不会撤销已发邮件。

### 过关标准

- 能用自己的话解释“重试为什么可能重复发信”，以及框架在哪一层重跑、幂等键应在何时生成并持久化。
- 故障注入测试证明：临时读取失败能恢复；批准后进程中断能续跑；重复尝试不重复发送；结果未知时状态标 unknown。
- 明确哪些动作可重试、哪些只读、哪些必须审批、哪些需要人工补偿。不要把外部副作用直接塞进会自动重试的模型节点。

---

## 11. M8：流式、测试与可观测性

### 先读什么

1. [Streaming](https://docs.langchain.com/oss/python/langgraph/streaming)：stream modes（updates/values/messages/custom），`version="v2"` 的统一输出，`StreamWriter`／`get_stream_writer`，子图与任务事件。
2. [Test](https://docs.langchain.com/oss/python/langgraph/test)：逐节点测、边与路由测、partial execution。
3. [LangSmith Observability](https://docs.langchain.com/oss/python/langgraph/observability)：启用 tracing、选择性 tracing、metadata、anonymizers 防日志敏感泄露。

### 动手

- CLI 展示自定义进度：`retrieving` → `judging` → `awaiting_approval` → `sent`；模型 token 用 messages 流单独处理。
- 用 pytest 写至少以下离线测试（工具用 fake，模型可用固定 AIMessage 或少量真实测试）：
  - 纯天气节点的正常、缺失、超时；
  - 路由：适合→户外建议；不建议→室内建议；工具失败→降级分支；
  - 审批：拒绝无发送、批准一次、恢复后状态一致；
  - 重试＋网关幂等：只记一封；
  - 不同 thread 的会话／批准不串；Store 命名空间按用户隔离。
- 用图可视化或 trace 找一次故障发生在哪个节点输入／输出不一致。
- 启用 tracing 是可选：若用 LangSmith，先读数据上传与脱敏；环境变量和 API key 不入库，给用户输入、邮件、记忆加 redaction anonymizer；个人敏感数据默认不上传外部平台，先用本地结构化日志。

### 过关标准

- 能解释最终回答一致但图执行路径可能不同；能展示某请求完整状态轨迹。
- 测试可在无外部网络下大部分运行；真实模型/API只作少量标记集成测试。
- 能指出日志、checkpoint、trace 各自保存了什么敏感数据及保留位置。

---

## 12. 可选进阶：M9 子图与多 Agent，M10 工程化

### M9：Subgraphs 与子 Agent

读 [Subgraphs](https://docs.langchain.com/oss/python/langgraph/use-subgraphs)。重点：

- 子图作为节点、作为工具包装、父图共享命名空间与不同 checkpointer 行为；
- 子图状态独立还是继承、消息如何回传、父子状态污染；
- 委派权限只能缩小、预算跨子 Agent 累计、子 Agent 返回仍不可信、不把全部共享长时记忆互读。

动手可选：把“空气质量分析”拆成一个子图，再把它包成工具给主 Agent；只测试一个父子关系，不开放 swarm。

### M10：MCP、本地 Server、Studio、部署

按需阅读：

- [MCP in LangChain](https://docs.langchain.com/oss/python/langchain/mcp/index)：当前是 `MCPAdapter` 入口；工具页面、连接生命周期、认证分页阅读。先接你自己已有本地和风 Server，再考虑远程 OAuth。
- [Local server](https://docs.langchain.com/oss/python/langgraph/local-server)、[Application structure](https://docs.langchain.com/oss/python/langgraph/application-structure)、[Studio](https://docs.langchain.com/oss/python/langgraph/studio)：知道 graph 如何作为服务运行、调试。
- [Deployment](https://docs.langchain.com/oss/python/langgraph/deploy)：只选读概念；实际托管涉及账号、费用、数据地域和权限，不作为本轮必修。
- [Middleware](https://docs.langchain.com/oss/python/langchain/middleware/overview)：以后再学 `create_agent` 的自定义拦截、上下文、摘要、限额；你已经有手写经验，可按需看。

**Deep Agents 暂不学：** 等 Graph API 熟练后，若需要内建 planning、文件系统、子代理的 harness 再看，不把它当 LangGraph 入门。

---

## 13. 贯穿项目验收清单

项目名建议：`晨跑简报审批 Agent`（只在新会话确认后创建）。先用模拟天气、模拟邮件网关；框架主线稳定后再把天气换成已有 Qwen Weather MCP 或本地客户端。第一轮不接真实邮箱、不把 key 写进项目。

### 图与状态

- [ ] `StateGraph` 有明确状态 schema 与节点输入输出；reducer 用于结果合并，知道覆盖风险。
- [ ] 解析、取数、判断、汇总、草稿、审批、发送各有清楚节点；模型只负责适合它的判断或表达。
- [ ] 多城市通过 `Send` fan-out并归并；有 loop 上限／预算。
- [ ] 图可视化与预期一致，普通边/条件边/Command 使用合理。

### 持久化与人工审批

- [ ] `InMemorySaver` 先跑通，再换 SQLite；重启能恢复中断 thread。
- [ ] 多用户 thread 隔离；Store 跨线程偏好带来源和用户命名空间。
- [ ] 草稿确定后才 interrupt，审批载荷显示具体目标/正文/数据范围。
- [ ] 批准分支调用假发送，拒绝分支不调用；恢复不依赖进程内 Python 变量。

### 可靠性

- [ ] 重试只用于可重试错误；timeout、error handler 可用。
- [ ] 节点重跑不重复外部副作用：稳定幂等键先持久，假网关去重。
- [ ] 写清“已确认成功 / 明确失败 / 结果未知”三态，测试响应丢失场景。
- [ ] 重试、时间旅行、恢复不绕过审批；新草稿版本需重新批准。

### 观测、安全与代码

- [ ] `pytest` 覆盖正常、拒绝、异常、恢复、幂等；测试不依赖不可控外网。
- [ ] 流式事件可看到阶段进度；trace 能定位节点输入输出。
- [ ] key 只从环境／忽略配置读；日志和 trace 脱敏；checkpoint 文件访问受控。
- [ ] 工具输出仍标来源并当数据；邮件收件人固定配置；模型不直接决定权限。
- [ ] requirements-lock 或等价记录依赖版本；README 写启动与恢复命令。

### 最终答辩（不看答案口述）

1. 画出项目图，说明每一步为何存在、State 怎样变化。
2. 演示一次中断，关闭进程，再恢复并批准；解释 checkpointer 和 interrupt 的配合。
3. 演示假网关成功但确认丢失，解释为什么重试会重复、你的幂等键放在哪、结果未知怎么处理。
4. 指出若改成多城市并发，哪个字段需 reducer；若某节点失败，从哪条边降级。
5. 比较手写版与框架版：哪些代码少了、哪些复杂度仍在、什么场景不值得上 Graph。

**全部主线打勾才算掌握 LangGraph 入门到实战；M9/M10 未做不影响过关。**

---

## 14. 常见误区与停止线

| 误区 | 纠正 |
|---|---|
| 把旧教程 `create_react_agent` 当当前入口 | 官方 v1 已弃用，优先 `create_agent`；自定义图直接 Graph API |
| 每个节点都放一个 LLM | 解析、校验、取数、路由能用确定性代码就更可靠、便宜、可测 |
| State 越大越好 | 只放必要业务和消息；工具返回巨大内容先截断摘要；敏感数据不进 checkpoint |
| 有 checkpointer 就会 durable side effect | checkpoint 保存图状态，不撤销邮件；节点重试是至少一次 |
| interrupt 前的代码不会重跑 | 恢复从节点重入；副作用放独立、幂等、受控位置 |
| 用了框架就安全 | 授权、收件人、数据流、来源标注、沙箱、审批仍由自己设计 |
| 多 Agent 更高级 | 先单图、子图；委派增加身份、预算与传播风险，实际收益不明确时不上 |
| 一次学完全生态 | 主线只装核心包；SQLite、tracing、MCP、部署按关卡引入 |

如果某一阶段卡超过两次专注时段：缩小到最小可运行例子，补读对应官网页，不要横向刷更多教程。完成 M0–M8 并过验收，就已经具备独立用 LangGraph 构建可恢复业务 Agent 的能力；剩下的是按项目需求扩展，而不是继续背 API。

---

## 15. 新会话开工提示（可直接复制）

```text
请先阅读 <PROJECT_ROOT>\LangGraph学习路径.md，
在新的独立项目目录中按 M0→M8 开始 LangGraph 实战学习。一次只推进一个模块：
先让我完成指定官方阅读和小实验，检查验收标准后再进入下一模块。
使用我已有的 OpenAI 兼容模型配置，但不要把真实 Key 写入任何代码或仓库。
第一轮只做模拟工具、模拟邮件发送，不接入真实收件箱。
```
