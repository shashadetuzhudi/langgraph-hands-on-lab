# 技术总结：节点绑定、Reducer 与并行 fan-out / fan-in

> 2026-12-23。整理自 M1 实验 3（[exp3_reducer_lab.py](src/exp3_reducer_lab.py)）及后续问答。
> 对应日志：[output/exp3_reducer_lab.log](output/exp3_reducer_lab.log)。
> 一句话：**`add_node` 注册工人，边只写名字负责派活；并行分支各自交回部分结果；State 字段上的 reducer 负责收货合并。**

---

## 1. 处理函数写在哪？边里为什么只有名字？

```python
builder.add_node("left", make_logger("left"))     # 名字 → 函数：在这里绑定
builder.add_node("right", make_logger("right"))   # 名字 → 函数：在这里绑定

builder.add_edge(START, "left")                   # 边只写节点名字
builder.add_edge(START, "right")
builder.add_edge("left", END)
builder.add_edge("right", END)
```

- `add_node("left", 函数)` 是**节点注册**：把节点名字和要执行的函数绑定。`make_logger("left")` 返回一个闭包函数，函数体只做 `return {"log": ["left"]}`。
- `add_edge` / `add_conditional_edges` 只是连线，用**字符串名字**引用已经注册的节点；边不关心函数体、也不携带业务逻辑。
- Quickstart 同理：`add_node("llm_call", llm_call)` 注册函数，`add_edge(START, "llm_call")`、`should_continue` 返回 `"tool_node"` 都只用名字。
- 路由函数（如 `should_continue`、`route_advice`）同样只是通过 `add_conditional_edges` 关联到节点名，不是节点本身。

---

## 2. Reducer：声明在 State 字段上的"合并规则"

```python
class AddState(TypedDict):
    log: Annotated[list[str], operator.add]
```

- `Annotated[实际类型, 合并函数]` 是 LangGraph 的 State 约定：**`Annotated` 的元数据部分若是一个可调用对象，就被当作该字段的 reducer**。
- `Annotated` 本身是 Python 类型系统的通用机制，可放任意元数据；LangGraph 赋予它 reducer 语义。点进文档看到多种用法是正常的。
- `operator.add` 是 Python 标准库函数，对两个列表执行 `旧列表 + 新列表`（返回新列表，不原地修改旧列表）；对数字是相加、对字符串是拼接。
- 其他可选 reducer（官方 State 文档中有）：
  - `add_messages`：处理消息列表的添加/更新/删除（按消息 id 等）；Quickstart 手写示例用的是更简单的 `operator.add`。
  - `operator.add`：简单累积列表、字符串、数字。
  - **自定义函数** `def merge(old, new): return 合并结果`：比如合并两个 dict `{**old, **new}`、按 key 去重排序等。
  - 特殊标记 `Overwrite`：绕过 reducer 强制覆盖（本章未用）。
- **节点完全不知道 reducer 的存在**：`left` 只返回 `{"log": ["left"]}`，`right` 只返回 `{"log": ["right"]}`；合并发生在框架层，按 State schema 里该字段的声明处理。换一个带 reducer 的 schema，同一对节点函数行为就从"覆盖/冲突"变成"追加合并"。
- **没有 reducer**：默认覆盖，且同一 super-step 内多个节点写同一字段会冲突报错。

---

## 3. exp3 实测结果回顾

| 实验 | `log` 写法 | 图结构 | 实际结果 |
|---|---|---|---|
| 1 顺序·无 reducer | `log: list[str]` | `START→first(A)→second(B)→END` | 初始 `['初始']` → `['A']` → **最终 `['B']`**（初始和 A 被覆盖） |
| 2 顺序·有 reducer | `Annotated[list[str], operator.add]` | 同上 | **最终 `['初始', 'A', 'B']`** |
| 3a 并行·无 reducer | `log: list[str]` | `START` 同时连 `left`、`right`，两者都到 `END` | 抛 `langgraph.errors.InvalidUpdateError`：`At key 'log': Can receive only one value per step. Use an Annotated key to handle multiple values.` |
| 3b 并行·有 reducer | `Annotated[list[str], operator.add]` | 同上 | **最终 `['初始', 'left', 'right']`**（框架本次打印顺序；顺序不保证） |

### 为什么会冲突

- LangGraph 按 **super-step（超步）**执行：同一步可并行跑多个节点，全部结束后才进入下一步。
- 没有 reducer 的通道规定"每一步只能收到一个值"。顺序图一步只有一个节点写它，所以后写覆盖先写；并行图里 `left`、`right` 在**同一个 super-step** 各自独立返回 `{"log": [...]}`，框架无法裁决保留哪个，于是直接拒绝并抛 `InvalidUpdateError`，而不是随便挑一个。
- 有 `operator.add` 时：旧列表先与第一个更新拼接，再与第二个更新拼接，两个都在。**并行更新到达 reducer 的先后顺序不保证**，所以 3b 的核对用 `sorted(...)` 按内容检查，不依赖 `left` 在 `right` 前。
- 在 M1 主流水线中，`errors: Annotated[list[str], operator.add]` 就是唯一 reducer：normalize 的空名错误与 fetch 的缺失错误来自不同节点，靠它都保留；若去掉 reducer，fetch 返回的列表覆盖 normalize 的返回，只剩后写的错误。

---

## 4. 并行 fan-out / fan-in 就是 map-reduce

```mermaid
flowchart LR
    S[上游 State] --> A["分支 A：节点 / 子图 / 子 Agent"]
    S --> B["分支 B：节点 / 子图 / 子 Agent"]
    A --> R["reducer 汇总（fan-in）"]
    B --> R
    R --> D[下游节点看到合并后的 State]
```

| 说法 | 对应概念 | 说明 |
|---|---|---|
| 一个入口同时派给多路 | **fan-out** / 并行分支 | `START`（或任意节点）有多条出边，或条件边返回多个 `Send`，多个目标在同一个 super-step 被调度 |
| 每路各干各的 | map / worker | 每个分支可以是纯函数节点、LLM 节点，也可以是编译好的子图；对父图来说子图/子 Agent 只是一个节点，仍遵守父图的 State、边和 reducer 规则 |
| 分别回收结果 | **fan-in** / reduce | 各分支返回部分更新写入共享 State；同一字段靠 reducer 合并，不同字段互不干扰 |
| 等所有路完成再继续 | super-step 屏障 | 下一步的节点看到的是本步所有分支合并后的 State |

### 并行分支的三条重要事实

1. **同一 super-step 的分支看到的是同一份"上一步结束时"的 State**。`left` 执行时看不到 `right` 同一步刚写的更新。有依赖的步骤必须放到下一步（加边/加节点），不能指望并行分支互相读取中间结果。
2. **写不同字段不需要 reducer**：`left` 写 `weather`、`right` 写 `aqi`，两个通道互不干扰，不会冲突。**都写同一字段就必须有 reducer**。
3. **dict 字段默认是覆盖，不是合并**：如果多城市结果放 `dict[city, weather]`，要么写自定义合并 reducer（如 `{**old, **new}`），要么让每个 worker 把一条记录追加到列表（`Annotated[list[dict], operator.add]`），再由下游节点整理成按城市索引的字典。

### 静态并行 vs 动态并行（`Send`）

- **静态并行**（exp3）：节点数量和名字写死在图里，`START` 两条普通边连 `left`、`right`。适合固定角色分工，例如"天气查询员 + 空气质量员"两个固定分支。
- **动态并行（`Send`，M3 正式学）**：输入列表长度不定时，条件边返回 `[Send("fetch_city", {"city": c}) for c in cities]`，为每个数据项动态派发独立 payload 的 worker；worker 完成后由 reducer 汇总。这是多城市并行查询的正式写法，exp3 是它的手工预演。

---

## 5. 对"多个子 Agent 并行做事、分布回收"的判断

**理解正确。** 可以让多个子 Agent（或子图、工具节点）并行做互不依赖的任务，再用 reducer 把各自产出汇总到 State。例如晨跑简报项目以后可以并行查多个城市的天气/空气质量，再汇总结论。

工程上要额外记住：

- 分支要**无依赖、可合并、可独立重试**才适合并行；有前后依赖的步骤不能靠并行"边算边读"。
- 并行 LLM 子 Agent 会同时消耗多次调用预算；要考虑成本、限流、超时与合并顺序不保证。
- 真实副作用（发邮件、写库）不能仅靠并行调度保证"恰好一次"；重试/重复写入需要幂等键与审批（M6/M7）。
- 不要让模型决定一切：城市规范化、结果排序/校验、路由条件能写成确定性纯函数就更可靠、可测、便宜；模型只负责需要判断或表达的部分。

---

## 6. 自测

1. `add_node` 和 `add_edge` 各自接收什么？为什么边只需要名字？路由函数又是怎么和节点名对上的？
2. `Annotated[list[str], operator.add]` 写在哪里？节点知道它吗？去掉后 exp3 的并行图会发生什么？
3. 两个并行分支各自读到的 State 包含对方本步刚写的字段吗？下游节点什么时候能看到合并结果？
4. 如果 `left` 写 `weather`、`right` 写 `aqi`，需要 reducer 吗？若都写 `results` 列表呢？若都写 `weather_by_city` 字典呢？
5. 为什么 exp3 中 3b 的最终顺序不能当作保证？你会如何设计验证或需要固定顺序时怎么处理？
6. 把 exp3 的静态并行变成"城市列表不定长的多城查询"，应该用什么？worker 的输入 payload 怎么带自己的 `city`？

> 下一步 M3 会实际用 `Send` 跑动态 fan-out、用 reducer 分布回收、用 `Command` 做路由、用显式计数器与 `recursion_limit` 控制循环。
