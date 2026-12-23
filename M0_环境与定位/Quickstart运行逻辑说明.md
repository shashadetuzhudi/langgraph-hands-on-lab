# Quickstart 运行逻辑说明：计算器 Agent 是怎么转起来的

> 对应代码：[src/quickstart.py](src/quickstart.py)（官方 Quickstart 手写版，已加中文注释，逻辑与官方一致）
> 本次实测日志：[output/quickstart.log](output/quickstart.log)
> 官方原文：<https://docs.langchain.com/oss/python/langgraph/quickstart.md>
> 模型：`qwen4-max` @ 自己的 OpenAI 兼容端点（只改了模型初始化，其余照官方）
>
> 读法：§1 看全貌 → §2 对一遍真实输出 → §3 跟一次完整运行 → §4 按代码块看设计 → §5 记牢三组对应关系 → §6 动手实验 → §7 边界 → §8 自测。
> 文中行号均指 [src/quickstart.py](src/quickstart.py) 注释版。

---

## 1. 一分钟看全貌

先把四个角色摆清楚：

| 角色 | 在 Quickstart 里是谁 | 一句话职责 |
|---|---|---|
| **模型** | `qwen4-max`（通过 `model_with_tools` 调用） | 看消息和工具清单，**提议**下一步：调某个工具，或者直接回答 |
| **工具** | `multiply` / `add` / `divide` 三个 `@tool` | **真正干活**的普通 Python 函数（这里是算数） |
| **图** | `StateGraph` 编译出的 `agent` | 规定步骤顺序：调模型 → 要不要执行工具 → 回模型 → … → 结束 |
| **State** | `MessagesState`（`messages` + `llm_calls`） | 一块共享白板：每个节点读它、写回一部分，框架负责合并 |

整张图只有 2 个节点、3 条边：

```mermaid
flowchart TD
    S([START]) --> L["llm_call（模型节点）"]
    L --> C{"should_continue 路由函数<br/>看最后一条消息有没有 tool_calls"}
    C -- "有 tool_calls" --> T["tool_node（工具节点）<br/>执行 add / multiply / divide"]
    T --> L
    C -- "没有 tool_calls<br/>（模型已给出最终回答）" --> E([END])
```

- 实线普通边：`START → llm_call`、`tool_node → llm_call`（最后这条就是**回边**，循环靠它）。
- 虚线条件边：`llm_call` 之后不是固定的下一站，由 `should_continue` 当场判断去 `tool_node` 还是 `END`。
- 所谓"Agent 循环"不是 `while` 语句，而是**回边 + 条件出口**画出来的。

一句话概括运行逻辑：

> 把用户消息交给模型 → 模型说"我要调 add(3, 4)" → 图把这次提议交给工具节点去真正执行 → 结果作为 ToolMessage 追加回消息历史 → 再问模型 → 模型这次说"3 + 4 = 7"（不再提议调工具）→ 路由到 END → 返回最终 State。

---

## 2. 先对一遍真实输出

在项目根目录执行 `cmd /c "run.cmd M0 quickstart.py"`，本次实测（2026-12-23 11:47:22，退出码 0）：

```text
================================ Human Message =================================

Add 3 and 4.
================================== Ai Message ==================================
Tool Calls:
  add (call_2ef0778d326347f18fc769fa)
 Call ID: call_2ef0778d326347f18fc769fa
  Args:
    a: 3
    b: 4
================================= Tool Message =================================

7
================================== Ai Message ==================================

3 + 4 = 7
```

按顺序看四样东西（**这也是你验收 Quickstart 的检查清单**）：

| 顺序 | 消息类型 | 内容 | 它在告诉我们什么 |
|---|---|---|---|
| 1 | `HumanMessage` | `Add 3 and 4.` | 我们传入的用户输入，被放进了初始 State |
| 2 | `AIMessage` | `tool_calls=[add(a=3, b=4)]`，`content` 为空 | 模型第一轮**没有直接回答**，而是提议调用 `add`；`Call ID` 是这次调用在本轮的唯一编号 |
| 3 | `ToolMessage` | `7` | 工具节点真的执行了 `add(3, 4)` 并把结果回灌；内容等于 7 说明工具调用闭环成功 |
| 4 | `AIMessage` | `3 + 4 = 7` | 模型第二次看到工具结果后给出的**最终回答**，不再带 `tool_calls` |

> 另跑一次诊断脚本读取最终 State：`llm_calls = 2`，`len(messages) = 4`，State 只有 `messages` 和 `llm_calls` 两个键；
> 诊断那次的调用 id 是 `call_019a82d7c1bb479a95a738d0`，与上面日志不同——**id 每次调用由服务端生成**，我们只关心"同一次运行内 AI 提议的 id 与 ToolMessage 回填的 id 相等"。
> 最终回答的措辞每次可能略有不同（例如 `3 + 4 = 7` 或 `3 加 4 等于 7`），但工具结果 `7` 必须出现。

---

## 3. 跟一次完整运行：State 白板上每一步写了什么

节点函数只返回"要改的字段"，框架按 State 的规则合并。下面这张表是这次运行的全过程，建议对照 §4 的代码一起看：

| 时刻 | 谁在执行 | 读到什么 / 做了什么 | 节点返回（部分更新） | 合并后 State | 接下来 |
|---|---|---|---|---|---|
| 0 | 你调用 `agent.invoke({...})` | 初始状态只有一条 HumanMessage | — | `messages=[Human]`；`llm_calls` 尚未设置 | `START → llm_call` |
| 1 | 节点 `llm_call`（第 1 次） | 发 `[System] + [Human]` 给 `model_with_tools`；模型回复的 AIMessage 带 `tool_calls=[add(a=3,b=4)]`、正文为空 | `{"messages": [AIMessage#1], "llm_calls": 1}` | `[Human, AI#1]`；`llm_calls=1` | 条件边调用 `should_continue` |
| 1.5 | 路由函数 `should_continue` | 看最后一条 `AI#1`：它有 `tool_calls`（非空列表） | 返回字符串 `"tool_node"` | 不变 | → `tool_node` |
| 2 | 节点 `tool_node` | 遍历最后一条消息的 `tool_calls`：按 `name="add"` 查表，`tool.invoke({"a":3,"b":4})` 得 `7`；包成 ToolMessage | `{"messages": [ToolMessage("7", tool_call_id=…)]}` | `[Human, AI#1, Tool#2]`；`llm_calls` 仍是 1 | 普通边 `tool_node → llm_call` |
| 3 | 节点 `llm_call`（第 2 次） | 这次发 `[System] + [Human, AI#1, Tool#2]`；模型看到 `7` 后给出正文 `3 + 4 = 7`，**没有** `tool_calls` | `{"messages": [AIMessage#3], "llm_calls": 2}` | `[Human, AI#1, Tool#2, AI#3]`；`llm_calls=2` | 条件边调用 `should_continue` |
| 3.5 | 路由函数 `should_continue` | 看最后一条 `AI#3`：`tool_calls` 为空 | 返回 `END` | 不变 | 图结束，`invoke` 返回最终 State |

要点：

1. **一共只执行了 3 次节点**：`llm_call` → `tool_node` → `llm_call`。`should_continue` 不是节点，不算一步。
2. **模型被调用了 2 次**。所以 `llm_calls` 是 2：第一次提议工具，第二次根据工具结果总结回答。
3. **消息只增不减**：3 次更新各写入新消息，`messages` 从 1 条长到 4 条。第二、三次调模型时，历史里所有消息都会一起发过去。
4. **`llm_calls` 只看最后一次写入的值**：第一次节点返回 1 覆盖了"未设置"，第二次返回 2 覆盖了 1。
5. **`SystemMessage` 不在 State 里**：它是在 `llm_call` 内部临时拼进请求的，所以最终 4 条消息里看不到它。

---

## 4. 按代码从上到下：每块在干什么、为什么这么写

### 4.1 读配置与连模型（第 48 行 `init_chat_model`）

```python
cfg = load_config()
model = init_chat_model(
    cfg.llm.model, model_provider="openai", base_url=cfg.llm.base_url,
    api_key=cfg.llm.api_key, timeout=cfg.llm.timeout, temperature=0,
)
```

- 官方原版是 Anthropic 示例；我们换成自己的端点，关键是 `model_provider="openai"`（走 OpenAI 兼容协议）和带 `/v1` 的 `base_url`。
- 这一步只是**造出一个模型对象**，还没有发请求。真正发请求发生在节点里调用 `.invoke(...)` 时。
- `api_key` 从 `config.toml` 读，代码和日志里都没有真实 key。

### 4.2 定义三个工具（第 74–101 行）

```python
@tool
def add(a: int, b: int) -> int:
    """Adds `a` and `b`. ..."""
    return a + b
```

- `@tool` 把普通函数变成 Tool：**函数名 = 工具名**，**参数类型注解 = 参数 Schema**，**docstring = 给模型看的工具说明**。
- 所以英文 docstring 不是普通注释，它是模型决定"哪个工具、填什么参数"的依据；官方原文保留不动。
- 三个函数都是纯函数、确定性、没有副作用——这是最适合当第一个实验工具的原因。
- 此时模型还看不到它们，只是 Python 里有了三个 Tool 对象。

### 4.3 绑定工具与准备查表字典（第 114–116 行）

```python
tools = [add, multiply, divide]
tools_by_name = {tool.name: tool for tool in tools}
model_with_tools = model.bind_tools(tools)
```

- `model.bind_tools(tools)`：返回一个**附带工具 Schema 的模型包装**。之后每次用它 `.invoke()`，请求里都会带上"你可调用这些工具及其参数格式"。
- 它**不调用模型、不执行工具、不循环**。后面所有流程控制都是你自己在图里定义的——这正是手写 Graph API 与高层 `create_agent` 的区别：高层把循环藏起来了，这里每一段都摊开给你看。
- `tools_by_name` 是给工具节点用的：模型只会返回工具**名字字符串**，Host 需要按名字找到真实函数来执行。

### 4.4 定义 State（第 134–136 行）

```python
class MessagesState(TypedDict):
    messages: Annotated[list[AnyMessage], operator.add]
    llm_calls: int
```

- `TypedDict` 只是一份"State 字段说明书"，不需要实例化。
- `Annotated[..., operator.add]` 是 **reducer（合并规则）**：节点返回 `{"messages": [新消息]}` 时，框架执行 `旧列表 + 新列表`，即**追加**。
- `llm_calls: int` 没有 reducer，所以框架直接用返回值**覆盖**旧值。
- 对比记忆：**有 reducer 的追加，没 reducer 的覆盖**。如果 `messages` 没有 `operator.add`，第一次节点返回的一条 AIMessage 就会把 HumanMessage 冲掉，第二次请求里模型连用户问了什么都不知道。

### 4.5 模型节点 `llm_call`（第 156–171 行）

```python
def llm_call(state: dict):
    return {
        "messages": [
            model_with_tools.invoke(
                [SystemMessage(content="...")] + state["messages"]
            )
        ],
        "llm_calls": state.get('llm_calls', 0) + 1
    }
```

- 入参 `state` 是当前 State；返回值是**部分更新**，只写 `messages` 和 `llm_calls` 两个键。
- `[SystemMessage] + state["messages"]`：每次现场拼一个列表作为本次请求的消息；`SystemMessage` 不会写进 State。注意这里是列表相加（产生新列表），不是修改原列表。
- 返回的 `messages` 是**只有一条**的列表：`[本次模型的 AIMessage]`。框架用 reducer 把它接到旧列表尾部。
- `state.get('llm_calls', 0) + 1`：第一次进节点时 State 里还没有 `llm_calls`（初始输入只给了 messages），用 0 兜底；若直接写 `state['llm_calls'] + 1` 会在第一轮 `KeyError`。
- 这一节点眼里没有"有没有工具调用"的判断——模型返回什么就放进 State 什么，判断交给后面的路由函数。这是**单一职责**。

### 4.6 工具节点 `tool_node`（第 189–197 行）

```python
def tool_node(state: dict):
    result = []
    for tool_call in state["messages"][-1].tool_calls:
        tool = tools_by_name[tool_call["name"]]
        observation = tool.invoke(tool_call["args"])
        result.append(ToolMessage(content=observation, tool_call_id=tool_call["id"]))
    return {"messages": result}
```

- 它假设"最后一条消息是模型刚返回的 AIMessage"——因为只有 `llm_call` 有边连到它，这个前提由图的连边保证。
- `tool_call` 是一个 dict：`{"name": "add", "args": {"a": 3, "b": 4}, "id": "call_xxx", "type": "tool_call"}`。
- `tools_by_name[tool_call["name"]]`：模型说名字，Host 查表找到**真实函数**；这一步就是"模型只提议，Host 才执行"。
- `tool.invoke(tool_call["args"])`：真正调用 `add(3, 4)`，得到 `7`。
- `ToolMessage(content=observation, tool_call_id=tool_call["id"])`：把结果包成工具消息，**必须带上模型给的调用 id**。我们实测这个 id 是随机生成的，本次日志为 `call_2ef0778d326347f18fc769fa`，两次运行都不一样；关键是一次运行内前后的 id 对得上。
- 用 `for` 循环而不是只取 `[0]`：模型一次可能同时提议多个工具调用，每个都要执行并各自回一条 ToolMessage。
- 返回 `{"messages": result}`，由 reducer 追加到 State；这个节点不碰 `llm_calls`。

### 4.7 路由函数 `should_continue`（第 211–222 行）

```python
def should_continue(state: MessagesState) -> Literal["tool_node", END]:
    last_message = state["messages"][-1]
    if last_message.tool_calls:
        return "tool_node"
    return END
```

- 纯函数，只读 State 的最后一个字段值，不调模型、不执行工具、不修改 State。
- `AIMessage.tool_calls` 是一个列表：有提议时非空（真值），最终回答时为空列表 `[]`（假值）。
- 返回的 `"tool_node"` 必须与 `add_node("tool_node", ...)` 注册的名字**逐字一致**；返回 `END` 就是结束。
- 因为判断依据是"最后一条消息"，所以这个路由对两轮 `llm_call` 都适用：第一轮返回 `"tool_node"`，第二轮返回 `END`——同一个函数，两个分支都走到了。

### 4.8 拼图并编译（第 241–257 行）

```python
agent_builder = StateGraph(MessagesState)
agent_builder.add_node("llm_call", llm_call)
agent_builder.add_node("tool_node", tool_node)
agent_builder.add_edge(START, "llm_call")
agent_builder.add_conditional_edges("llm_call", should_continue, ["tool_node", END])
agent_builder.add_edge("tool_node", "llm_call")
agent = agent_builder.compile()
```

- `StateGraph(MessagesState)`：告诉框架用哪套 State schema 和 reducer。
- `add_node`：把名字和函数绑定；之后边和路由里都用名字引用节点。
- `add_edge(START, "llm_call")`：每次 `invoke` 的固定入口。
- `add_conditional_edges("llm_call", should_continue, ["tool_node", END])`：`llm_call` 跑完后调用 `should_continue`，按返回字符串选目的地；第三个列表声明可能的目的地（让框架校验、也让画图能画出分支）。
- `add_edge("tool_node", "llm_call")`：形成回边，这就是循环发生的位置。
- `compile()`：校验并生成可执行对象 `agent`（一个 Runnable）。后面可以反复 `invoke`；`compile` 本身不调模型。
- 注意这里**没有显式写循环次数上限**；如果模型一直返回 `tool_calls`，会一直转下去，直到撞上 LangGraph 的递归上限（`recursion_limit`）报错。本机 `langgraph 1.3.6` 实测默认值是 **10007**（可用环境变量 `LANGGRAPH_DEFAULT_RECURSION_LIMIT` 或调用时的 config 显式指定；不要依赖默认值）。显式预算/上限是 M3、M7 的内容。

### 4.9 调用并打印（第 275–280 行）

```python
messages = [HumanMessage(content="Add 3 and 4.")]
messages = agent.invoke({"messages": messages})
for m in messages["messages"]:
    m.pretty_print()
```

- `invoke` 的入参是**初始 State 的一部分**：只给 `{"messages": [HumanMessage(...)]}` 即可，缺的 `llm_calls` 由节点里的 `.get` 兜底。
- `agent.invoke(...)` 是同步调用，会一直跑到 END 才返回。
- 官方示例把 `messages` 这个变量名复用了：第 277 行它是 list，第 278 行之后 `messages` 变成了**最终完整 State 的 dict**，所以要写 `messages["messages"]` 取消息列表。读代码时别被这个重名绕晕（也可以自己把返回值改名叫 `final_state`）。
- 最终 State 里除 `messages` 还有 `llm_calls = 2`，`pretty_print()` 只打印消息，不打印这个计数。想看它，在最后加一行 `print(messages["llm_calls"])` 即可。

---

## 5. 三组"名字/编号必须对上"的对应关系

这是 Quickstart 里最容易看漏、但以后自己写 Agent 一定会用到的三组对应：

```text
① 名字路由：
   add_node("llm_call", llm_call)  ←──── 返回 "llm_call" 的地方：add_edge(START, "llm_call")、add_edge("tool_node", "llm_call")
   add_node("tool_node", tool_node)←──── 返回 "tool_node" 的地方：should_continue、add_conditional_edges 的目标列表

② 工具名：
   AIMessage.tool_calls[0]["name"] == "add"
        └─查表──▶ tools_by_name["add"] ──▶ @tool def add(...) 的"函数名 add"

③ 调用编号 id：
   AIMessage.tool_calls[0]["id"] == "call_xxx"
        └─回填─▶ ToolMessage.tool_call_id == "call_xxx"
   模型下一轮靠这个 id 把"工具结果 7"和"我上轮提议的 add(3,4)"配对。
```

可以用一个具体例子串起来：

```text
AI#1.tool_calls[0] = {"name": "add", "args": {"a": 3, "b": 4}, "id": "call_2ef0778d..."}
        │ name 查 tools_by_name        │ args 作为入参            │ id 回填
        ▼                              ▼                          ▼
   @tool def add(a, b)   ◀────   tool.invoke({"a":3,"b":4}) → 7
        │                                                       │
        └────────────── ToolMessage(content="7", tool_call_id="call_2ef0778d...")
```

> 小实验（不必改文件）：在最后加一行打印，自己确认 id 匹配——
> 只是查看，不需要再调用模型：
> ```python
> ai1, tool_msg = messages["messages"][1], messages["messages"][2]
> print(ai1.tool_calls[0]["id"] == tool_msg.tool_call_id)   # True
> ```

---

## 6. 动手小实验（建议在副本上改，改完预测再运行）

都在 `src/quickstart.py` 的副本上做，每做一个先写下你的预测，再运行验证。

| # | 改什么 | 预测 / 观察点 | 想让你体会什么 |
|---|---|---|---|
| 1 | 把 `HumanMessage(content="Add 3 and 4.")` 改成 `"Multiply 6 and 7."` | 第一轮 `tool_calls` 变成 `multiply(a=6, b=7)`，`ToolMessage` 为 `42`，最终回答含 42；`llm_calls` 仍为 2 | 工具选择由模型决定，同一张图换任务不用改流程 |
| 2 | 把问题改成 `"Say hello in Chinese."` | 模型可能不调工具直接回答：消息只有 Human + 最终 AI 两条，`llm_calls = 1`，`should_continue` 直接走 `END` | 条件边的**另一条分支**也是真实存在的；`llm_calls` 会随路径变化 |
| 3 | 在 `llm_call` 第一行加 `print("[llm_call] 进入:", len(state["messages"]), "条消息, llm_calls =", state.get("llm_calls", 0))`；在 `tool_node` 的 for 循环里加 `print("[tool_node] 执行", tool_call["name"], tool_call["args"])` | 先打印"进入 1 条"再打印"进入 3 条"；模型节点被穿行两次、工具节点一次；`tool_node` 打印的是模型填的参数 | 把隐藏的"执行轨迹"显性化，和 §3 的表逐行对上 |
| 4 | 把最后改成 `print(len(messages["messages"]), messages["llm_calls"])` | 输出 `4 2`（本次实测值） | 检查最终 State 不只看消息 |
| 5（进阶） | 把问题改成 `"Add 3 and 4, then multiply the result by 5."` | 如果模型按工具执行：会先 `add(3,4)` 得 7，再 `multiply(7,5)` 得 35，回边多转一轮，`llm_calls` 可能变成 3；如果模型选择心算直接答 35，则是合法的不调工具路径 | 感受"循环可以转不止一轮"，也理解路径由模型提议决定、不保证固定 |
| 6（观察 reducer，做完记得还原） | 在副本里把 `Annotated[list[AnyMessage], operator.add]` 改成普通的 `list[AnyMessage]` | 第二轮调模型时消息历史只剩被覆盖的最后一条，很可能报错或答非所问 | 没有 reducer 就是"覆盖"；理解为什么 messages 必须追加。完整的 reducer 对照实验放在 M1 |

> 改任何一处前先想：这会改变 State 的合并方式、路由条件，还是仅仅换输入？大多数时候只需要改输入（实验 1、2、5），图结构一行不用动——这就是这套编排的价值。

---

## 7. 边界：Quickstart 故意没做的事（后面章节会补）

Quickstart 的目标是让你看懂最小闭环，所以它有意省略了很多生产能力。读完后你要清楚它**现在还不能做什么**：

| 没做的事 | 现在的表现 | 会在哪里学 |
|---|---|---|
| 持久化 / 记忆 | 没有 checkpointer；每次 `invoke` 都是全新的 State（`llm_calls` 从 0 重新数），进程退出全丢 | M4 Checkpointer / thread_id |
| 跨会话长期偏好 | 完全没涉及 | M5 Store |
| 人工审批 / 中断 | 模型提议就执行，中间没有人确认 | M6 `interrupt` |
| 重试、超时策略、错误分支 | 只有模型请求的普通超时（配置里的 120s）；节点失败没有 `RetryPolicy`，没有降级边 | M7 可靠性 |
| 工具调用防御 | `tools_by_name[tool_call["name"]]` 若模型幻觉出未知工具名会 `KeyError`；参数类型不对、`divide` 除零也没专门处理；这段假定参数一定是合法的 | M2 验收要求"未知工具/坏参数返回 error 而不崩" |
| 显式循环上限 / 成本预算 | 没写；只受框架默认 `recursion_limit` 兜底（本机 1.3.6 实测默认 10007），超了直接报错而不是友好降级 | M3 迭代上限、M7 |
| 流式、trace、测试 | 只同步 `invoke` + `pretty_print`；没 pytest，没开 LangSmith（我们也没设 `LANGSMITH_*`，无外部上传） | M8 |
| 副作用安全 | 这里工具只是算术纯函数，所以重跑无害；将来换成发邮件/写库就完全不同 | M6 审批 + M7 幂等 |

一句话：**Quickstart 是一张"能跑的最小图"，不是生产模板。** 你现在能解释它每一步为什么转，就已经拿到了后面所有章节要扩展的骨架。

---

## 8. 读完自测（先不看下面参考答案，用自己的话说）

1. 为什么 `agent.invoke({"messages": [...]})` 不传 `llm_calls` 也能跑？`llm_calls` 第一次从几变成几？
2. 第一轮 `llm_call` 返回的 `AIMessage` 正文可能是空的。图靠这个消息的什么字段决定下一步？谁决定去 `tool_node`？
3. `messages` 和 `llm_calls` 两个字段，一个是追加、一个是覆盖，分别因为什么？如果把 `operator.add` 去掉会怎样？
4. `ToolMessage.tool_call_id` 的值从哪里来？为什么必须对得上？
5. 图里的"循环"由哪条边构成？本轮运行一共执行了几次 `llm_call`、几次 `tool_node`？一共用了几次模型请求？
6. 如果模型某轮回复里 `tool_calls` 为空，`should_continue` 返回什么？`invoke` 这时候返回的消息列表长什么样？
7. 为什么说"模型只提议、Host 才执行"？在这个文件里，真正执行 `add(3,4)` 的是哪一行？
8. `SystemMessage` 为什么没出现在最终 State 的 4 条消息里？

<details>
<summary>参考答案（自己答完再展开）</summary>

1. 初始输入可以只给部分 State；第一次进 `llm_call` 时 `llm_calls` 还不存在，`state.get('llm_calls', 0) + 1` 兜底为 0+1，所以返回 1；第二次读到 1 返回 2。
2. 靠 `AIMessage.tool_calls` 这个列表是否非空。决定下一步的是路由函数 `should_continue`（由条件边 `add_conditional_edges("llm_call", should_continue, ...)` 调用），不是模型直接跳节点。
3. `messages` 的 `Annotated[list, operator.add]` 告诉框架把节点返回的新列表加到旧列表后面；`llm_calls` 是普通 `int`，没有 reducer，框架用新值替换旧值。去掉 `operator.add` 后 `messages` 也变成覆盖：第一次返回的一条 AIMessage 会把 HumanMessage 冲掉，第二次请求只带最后一条，模型无法正常回答（可能报错）。
4. 来自上一轮模型返回的 `AIMessage.tool_calls[i]["id"]`；工具节点执行后把它原样填入 `ToolMessage.tool_call_id`。模型据此判断这条工具结果是回复它哪一个提议的；对不上它就不知道结果属于哪次调用（协议还可能直接报错）。
5. 由普通边 `tool_node → llm_call` 加上 `should_continue` 到 `END` 的出口构成。本轮执行 `llm_call` 2 次、`tool_node` 1 次；模型请求 2 次（`llm_calls=2`）。
6. 返回常量 `END`；`invoke` 返回最终 State：`messages` 是 `[HumanMessage, AIMessage(tool_calls), ToolMessage("7"), AIMessage(最终回答)]`，`llm_calls=2`。若第一轮就没调工具，则只有 `[HumanMessage, AIMessage]`，`llm_calls=1`。
7. 模型返回的只是 `tool_calls` 数据（名字+参数+id），它本身不能运行本地代码；真正执行的是 `tool_node` 里的 `tool.invoke(tool_call["args"])`（`tool` 是从 `tools_by_name["add"]` 查到的 Tool 对象），以及 `llm_call` 里的 `model_with_tools.invoke` 才会发网络请求。
8. `SystemMessage` 只在 `llm_call` 内部构造请求列表 `[SystemMessage(...)] + state["messages"]` 时临时使用；节点返回的 `{"messages": [AIMessage]}` 里只有模型回复，所以框架只追加了 AIMessage，SystemMessage 从未进入 State。

</details>

---

## 9. 下一步看什么

- 想巩固"State/reducer/边/分支"：进入路线图的 **M1 纯函数 StateGraph**（不用模型，专练同一套 `StateGraph`、`add_edge`、`add_conditional_edges`、reducer）。
- 想继续跟官方：Quickstart 末尾 "Next steps" 推荐 [Thinking in the Graph API](https://docs.langchain.com/oss/python/langgraph/thinking-in-graph-api) 与 [Graph API overview](https://docs.langchain.com/oss/python/langgraph/graph-api)，对应 M1 的阅读列表。
- 本文档对应的脚本目前在 `M0_环境与定位/src/` 下（按你实际保存的位置）；它练的是 **M2** 的内容。后面正式开 M2 时，可把它作为 Quickstart 基线保留，再对照 `create_agent` 高层写法看差异。
