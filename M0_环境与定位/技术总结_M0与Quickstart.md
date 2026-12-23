# 技术总结：从 M0 探针到 Quickstart Agent

> 2026-12-23。汇总 M0 环境实验、官方 Quickstart 手写实践，以及后续问答里澄清的边界问题。
> 对应材料：[M0 笔记](笔记.md)｜[M0 验收](验收.md)｜[Quickstart 运行逻辑说明](Quickstart运行逻辑说明.md)｜[quickstart.py](src/quickstart.py)

## 0. 一句话总览

**M0 是"单次模型调用"的能力探针；Quickstart 是在单次调用之上，用 StateGraph 显式搭出"模型提议 → 工具执行 → 再问模型 → 收尾"的循环。** 模型负责认知与提议，工具节点负责真正执行，LangGraph 运行时负责调度、合并状态与控制流向。

---

## 1. 环境与版本事实（实测）

- 公共环境：项目根目录 `.venv`，Python **3.11.9**（LangGraph 要求 ≥3.11）；pip 由 24.0 升级到 **26.3.1**。
- 已安装核心：`langgraph 1.3.6`、`langchain 1.7.1`、`langchain-openai 1.8.11`、`langchain-core 1.9.6`、`langgraph-checkpoint 4.4.2`、`langgraph-prebuilt 1.2.0`、`langgraph-sdk 0.4.17`、`langsmith 0.18.2`、`openai 3.76.1`、`pydantic 2.14.4`（完整见根目录 `requirements-lock.txt`）。与路线图快照一致。
- 模型配置：根目录 `config.toml`（含真实 key，已 `.gitignore`，不入库）；公共模块 `common/labconfig.py` 读取并自动脱敏。
- 模型：`qwen4-max` @ `https://<YOUR_LLM_BASE_URL>`（OpenAI 兼容端点，沿用已有配置）。
- 安装踩坑：阿里云镜像缺 `langgraph 1.3.6`；pip 同时配 `index-url` + `extra-index-url` 会对每个依赖抓两个源、极慢；最终 PyPI 单源 + 升级 pip + 分包安装。另 Windows PowerShell 5.1 默认执行策略禁止直接跑 `.ps1`，统一用 `run.cmd` 包一层。
- 凭据纪律：真实 key 只在 `config.toml`；扫描其余文件均无真实 key，日志里只出现脱敏形态 `<REDACTED>`。

---

## 2. 三者定位：LangChain / LangGraph / Deep Agents

| 名字 | 官方定位 | 一句话理解 |
|---|---|---|
| **LangChain** | Agent framework | 模型、消息、工具、`create_agent` 等高层抽象与集成 |
| **LangGraph** | Low-level orchestration framework and runtime | 把流程写成"共享 State + 节点 + 边"的图；管持久化、流式、人工介入、状态合并 |
| **Deep Agents** | Agent harness | 建在 LangGraph 上的更高层套件（规划、子代理、文件系统工具），**本轮不学** |

- LangGraph 不规定 prompt，也不强制某种 Agent 架构；它给的是运行时原语。
- LangChain 的 `create_agent` **建在 LangGraph 之上**，自动生成类似 Quickstart 的图。
- 旧 `create_react_agent` 已弃用，不抄旧教程。
- 官方文档干净版：网页 URL 末尾加 `.md`（例如 `.../overview.md`）。

---

## 3. M0 做了哪些实验、测出了什么

| 文件 | 做了什么 | 实测结论 |
|---|---|---|
| `check_env.py` | 离线检查 Python/包版本/导入/配置 | Python 3.11.9，10 个关键包版本正确，5 个导入 OK |
| `smoke_chat.py` | `ChatOpenAI.invoke` 与 `init_chat_model(..., model_provider="openai")` 各一次真实请求 | 两条入口都通，后者返回的也是 `ChatOpenAI`；回复 9.02s，usage input 41 / output 699（其中 **reasoning 676**）/ total 740 |
| `probe_capabilities.py` | 独立探针：基础+usage、工具调用、流式、结构化输出 | 四项全部 ✅：工具调用返回 `tool_calls=[get_weather({"city":"北京"})]` 带 `id`、`finish_reason=tool_calls`；流式 18 chunks、TTFT 0.95s、`stream_usage=True` 时末块带 usage；`usage_metadata` 有独立 token 明细；`with_structured_output` 返回 Pydantic 实例 |

**注意：** `probe_tools` 里的 `bound.invoke("查北京天气")` 只发了一次请求，返回了模型"想调用 get_weather"的提议；`get_weather` 函数**从未被执行**，也没有第二次模型调用。所以它是能力探针，不是 Agent。

---

## 4. 调用层级：谁包着谁，谁负责循环

| 层次 | 对象 | 一次 `.invoke()` 做了什么 | 真正执行工具？ | 自己循环？ |
|---|---|---|---|---|
| 单次对话 | `llm`（`ChatOpenAI`） | 发一次请求，拿一条回复 | 否 | 否 |
| 绑定工具的单次调用 | `bound` = `llm.bind_tools(tools)`；Quickstart 里的 `model_with_tools` 同款 | 发一次带工具 Schema 的请求，返回可能含 `tool_calls` 的 `AIMessage` | **否** | **否** |
| 节点内的单步 | `llm_call(state)` / `tool_node(state)` | 普通 Python 函数，读 State、做事、返回部分更新 | 工具节点才执行 | 否 |
| 编译后的图 | `agent = agent_builder.compile()` 的结果 | `agent.invoke(...)` 从 START 跑到 END：按边/条件边依次执行节点、合并 State | **会**（经 `tool_node`） | **会**（回边） |
| 高层封装 | `create_agent(model, tools, system_prompt)` | 自动生成并管理类似循环 | 会 | 会（框架管） |

关键结论：

1. `model_with_tools`（bound）**不是循环**。它只带工具清单问模型一次，拿到 `AIMessage` 就返回。
2. 循环是**图里显式画出来的**：`llm_call → should_continue → tool_node → llm_call → … → END`。`agent.invoke` 只是让 LangGraph 运行时转这个圈。
3. `agent_builder` 只是构建器；真正可执行的是 `compile()` 后的 `agent`。
4. `create_agent` 是官方替你把这类循环图搭好了；Quickstart 是手写版，所以每个控制点都看得见。

### 三类工作分工

| 角色 | 在 Quickstart 里 | 职责 |
|---|---|---|
| 模型（认知/提议） | `model_with_tools.invoke(...)` | 理解意图、选工具、填参数、看工具结果、组织最终回答；**只提议，不执行** |
| 工具/Host（执行/副作用） | `tool_node` 里 `tool.invoke(args)` | 真正算 `add(3,4)=7`；将来是查库、发请求、发邮件 |
| 图运行时（编排/控制流） | `StateGraph` 编译的 `agent` + `should_continue` | 调度下一节点、合并 State、决定继续或结束 |

模型本身**无状态**：第二轮 `llm_call` 能"记得"第一轮的工具调用，是因为节点每次把完整 `state["messages"]` 重新发给它，不是模型自己记住了。

---

## 5. Quickstart 九段结构速查

| # | 模块 | 代码要点 | 常见改动 / 注意 |
|---|---|---|---|
| 1 | 创建模型 | `init_chat_model(cfg.llm.model, model_provider="openai", base_url=..., api_key=..., timeout=..., temperature=0)` | 官方是 Anthropic；我们换成 OpenAI 兼容协议；`base_url` 以 `/v1` 结尾；key 从 `config.toml` 读不落代码；构造时不发请求 |
| 2 | 工具定义 | `@tool def multiply/add/divide(...)` | 函数名→工具名，类型注解→参数 Schema，**docstring→模型可见的说明书**（保留英文原文）；此时只是定义 |
| 3 | 绑定给模型 | `tools_by_name = {tool.name: tool ...}`；`model_with_tools = model.bind_tools(tools)` | 不调模型、不执行工具；`tools_by_name` 给工具节点查表用；模型只见到 Schema，见不到函数体 |
| 4 | 定义 State | `class MessagesState(TypedDict): messages: Annotated[list[AnyMessage], operator.add]; llm_calls: int` | 自己写的 schema（LangGraph 也有同名简化版）；字段必须与节点读写的键一致；`messages` 追加、`llm_calls` 覆盖 |
| 5 | 模型节点 `llm_call` | 发 `[SystemMessage(...)] + state["messages"]` 给 `model_with_tools`；返回 `{"messages":[AIMessage], "llm_calls": state.get('llm_calls',0)+1}` | 常改 SystemMessage；也遵守返回契约；**不放副作用**；`.get(...,0)` 兜底第一次没有该键；SystemMessage 不进 State |
| 6 | 工具节点 `tool_node` | 遍历最后一条 AIMessage 的 `tool_calls`；按 `name` 查表；`tool.invoke(args)`；包成 `ToolMessage(content=obs, tool_call_id=id)` 返回 `{"messages": result}` | 算术示例一字不用改；真实工具要改：**执行前**未知工具校验、参数校验、权限/审批、幂等；**执行后**异常捕获、脱敏/截断、来源标记 |
| 7 | 路由函数 `should_continue` | 看最后一条消息：有 `tool_calls` → `"tool_node"`，否则 → `END` | **只在 `llm_call` 之后被调用**；看不到 ToolMessage；纯判断不做事；当前图下不能在这里校验工具结果，除非新增节点/改边 |
| 8 | 拼图并编译 | `StateGraph(MessagesState)` → `add_node`×2 → `add_edge(START,"llm_call")` → `add_conditional_edges("llm_call", should_continue, ["tool_node", END])` → `add_edge("tool_node","llm_call")` → `compile()` | 没有专门 loop 语法；回边 + 条件出口即循环；第三个参数是允许目的地；只受框架默认 `recursion_limit` 兜底（本机 1.3.6 实测默认 10007），无友好降级 |
| 9 | 调用与读取结果 | `result = agent.invoke({"messages":[HumanMessage("Add 3 and 4.")]})`；`result["messages"][-1]` 是最终 AIMessage，`.content` 是文本 | `invoke` 返回最终完整 State（dict），含 messages 列表和 `llm_calls`；无 checkpointer 时每次 invoke 历史从零开始 |

---

## 6. State：贯穿所有节点的数据契约

- `TypedDict` 只是 schema 声明，不是模板代码；它规定哪些键可以被节点读写和保存。
- 节点函数入参是当前 State，返回值是**部分更新**：只写要修改的字段，框架合并。
- **有 reducer → 合并（如 `operator.add` 追加列表）；无 reducer → 新值覆盖旧值。**
- 若 `messages` 没有 `operator.add`：第一次 `llm_call` 返回的单条 AIMessage 会冲掉 HumanMessage，第二轮模型连问题都看不到。
- `llm_calls` 没有 reducer：第一次 0+1=1（由 `.get` 兜底），第二次 1+1=2；本示例只计数，不限制循环。
- `SystemMessage` 在 `llm_call` 内临时拼入请求，不在最终 State 的 4 条消息里。

### 本轮实际 State 轨迹（Add 3 and 4.）

| 时刻 | 节点 | 返回的部分更新 | 合并后 messages | llm_calls | 去向 |
|---|---|---|---|---|---|
| 0 | `invoke` 初始输入 | — | `[Human]` | 未设置 | START→llm_call |
| 1 | `llm_call` #1 | `messages=[AIMessage#1(tool_calls=[add(a=3,b=4)])]`，`llm_calls=1` | `[Human, AI#1]` | 1 | should_continue 见 tool_calls → tool_node |
| 2 | `tool_node` | `messages=[ToolMessage("7", tool_call_id=…)]` | `[Human, AI#1, Tool#2]` | 1 | 普通边→llm_call |
| 3 | `llm_call` #2 | `messages=[AIMessage("3 + 4 = 7")]`，`llm_calls=2` | `[Human, AI#1, Tool#2, AI#3]` | 2 | should_continue 见无 tool_calls → END |

执行统计：`llm_call` 2 次、`tool_node` 1 次、`should_continue` 2 次（不是节点）、模型请求 2 次；最终 `llm_calls=2`、消息 4 条。实测 `Call ID` 每次运行不同；关键是一次运行内 `AIMessage.tool_calls[i]["id"] == ToolMessage.tool_call_id`。

---

## 7. 路由的真相与工具结果的校验位置

- `should_continue` 只在 `add_conditional_edges("llm_call", ...)` 处被调用；`tool_node → llm_call` 是普通边，**ToolMessage 产生后不经过路由函数**，直接进入下一次 `llm_call`。
- 所以"在路由函数里处理 `last_message`"看到的永远是模型刚返回的 AIMessage：第一次带 tool_calls，第二次是最终回答。
- 工具结果校验/净化的位置：
  1. **工具节点内部**（最直接）：执行前白名单、参数校验、权限/审批、幂等；执行后异常处理、脱敏截断、来源标记。
  2. **独立校验节点**：`tool_node → validate → llm_call`。
  3. **路由函数做准入判断**：看 AIMessage 的 `tool_calls` 是否包含未授权工具，不放行去 `tool_node`，改去 `reject`/`human_review` 新节点（需要注册节点并更新目的地）。
- `ToolMessage` 是结果信封，不是安全边界；副作用一旦发生，事后校验不能撤销。工具输出回到模型上下文后仍是不可信数据（提示注入风险），需要来源/信任级别控制。

### 三组必须对上的名字/编号

```text
节点名： add_node("tool_node", ...)  ↔ should_continue 返回 "tool_node" ↔ add_conditional_edges 目的地列表
工具名： AIMessage.tool_calls[i]["name"] == "add" ↔ tools_by_name 的键 ↔ @tool 函数名
调用号： AIMessage.tool_calls[i]["id"] ↔ 工具节点新建的 ToolMessage.tool_call_id
```

---

## 8. 调用结果、记忆与当前局限

- `agent.invoke({"messages":[HumanMessage(...)]})` 返回最终完整 State dict；建议用 `result` 命名，避免覆盖输入变量。
- 在本图里 `result["messages"][-1]` 一定是最终 AIMessage（因为只有无 tool_calls 才走到 END），文本是 `.content`；其余消息与 `llm_calls` 都在 State 里。
- 简单的是消息/工具 Schema 的序列化已经被封装；仍需自己构造 `HumanMessage`、节点里的 `SystemMessage`、工具节点的 `ToolMessage`。
- **无 checkpointer**：每次 `invoke` 全新 State，历史不跨调用保留；下一次只传新 HumanMessage 模型不记得上一轮。跨进程/多轮持久化是 M4。
- **无显式循环上限**：只受框架默认 `recursion_limit` 兜底（本机 `langgraph 1.3.6` 实测默认 **10007**，可被环境变量覆盖，不要写死假设），撞到会报 GraphRecursionError，不是业务友好的降级；M3/M7 补预算与错误处理。
- **无重试/超时策略/错误分支**：只有模型 HTTP 超时配置；节点失败无 RetryPolicy；M7 补。
- **无人工审批**：模型提议即执行；M6 用 `interrupt` + 假发送器补。
- **工具节点未防御**：未知工具名 → KeyError；坏参数 → 校验异常；除零 → ZeroDivisionError。真实工具需加固，M2-B 会做。
- **无 tracing 上传**：未设 `LANGSMITH_*`；M8 再讨论脱敏与可选 tracing。
- Quickstart 是"能跑的最小图"，不是生产模板。

---

## 9. 易错点清单（自测前扫一眼）

1. 把 `bound.invoke` 当成会执行工具、会循环 → 错：它只返回一次模型消息。
2. 以为 `should_continue` 会处理工具节点的返回值 → 错：它只在 `llm_call` 后被调用。
3. 以为 `ToolMessage` 能当安全防线 → 错：执行前校验/授权才是关键。
4. 以为 `invoke` 返回消息列表 → 错：返回最终 State dict。
5. 以为 `messages` 没有 reducer 也能累积 → 错：会被覆盖。
6. 以为无 checkpointer 也能跨调用记得上一轮 → 错：每次从头开始。
7. 把英文 docstring 当普通注释随意删 → 错：它是工具描述，模型看得到。
8. 把 `SystemMessage` 当作会被保存到 State 的消息 → 错：它只在当次请求临时拼入。

---

## 10. 与 M1 的衔接

Quickstart 你已经看到"图 + 节点 + 边 + 条件分支 + reducer"在带模型时的样子。M1 把模型和工具**拿掉**，只留纯 Python 的确定性流程，专门练：

1. 按业务设计 State 字段，节点只返回部分更新；
2. 列表字段默认覆盖 vs `operator.add` 追加的实测对比；
3. 多个分支的条件路由与路由函数单独测试（`unittest`，不引入 pytest）；
4. Mermaid 可视化核对图结构；
5. 并行节点同一步写同一个无 reducer 字段为什么会冲突。

下一站：[M1 纯函数图笔记](../M1_纯函数图/笔记.md)。
