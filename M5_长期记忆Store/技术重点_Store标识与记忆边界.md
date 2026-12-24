# M5 技术重点：Store 标识、读写边界与“适合记什么”的记忆边界

> 2026-12-24。配合 [技术总结_M5.md](技术总结_M5.md)、[笔记.md](笔记.md)、[流程图_四次实验与Store.md](流程图_四次实验与Store.md) 使用。
> 集中回答几个最容易混的问题：`user_id` 怎么和 Store 关联？Store/Checkpointer 怎么分工？读写在图里是否透明？模型能改什么？为什么它适合用户/Agent 配置而不适合直接承载长项目内容？

---

## 1. `user_id` 只是字符串，`store.put/get/delete` 才把它变成地址

```python
store.put((user_id, "preferences"), "profile", profile)   # 写/覆盖
store.get((user_id, "preferences"), "profile")            # 读
store.delete((user_id, "preferences"), "profile")         # 删
```

- 地址 = `(namespace_tuple, key)`；`user_id` 只是 namespace 第一段。**单在 State 声明 `user_id: str` 不会产生共享记忆**。
- 同一 Store 实例/后端 + 相同 namespace/key 才命中同一格；换 `user_id` 就是另一个命名空间；换新空 `InMemoryStore` 或进程退出则没有旧数据。
- `put` 是 upsert：同地址再次 `put` 覆盖旧值；本章偏好 `profile` 一条覆盖、候选用独立 candidate_id key。
- `thread_id` 不参与 Store 地址；它只决定 checkpointer 的 State 槽位。

**四个条件共同完成跨会话共享：** ① 用 user_id 拼 namespace 写入；② 其它 thread 用相同 namespace/key 读取；③ 同一个 Store 实例/持久后端；④ 相同 user_id（真实应用来自受信认证会话，不能让模型/外部文本随便指定）。

---

## 2. Checkpointer vs Store：两个独立存储

| | Checkpointer（M4） | Store（M5） |
|---|---|---|
| 索引键 | `cfg.configurable.thread_id` | 应用定义 namespace + key，如 `(user_id,"preferences")/"profile"` |
| 保存内容 | 图 State 快照：messages、turns、工具调用/结果、执行状态 | 跨 thread 的应用长期数据/偏好/候选 |
| 写入 | 框架自动每个 super-step 保存 | 节点/工具/宿主显式 `put/delete` |
| 读取 | `invoke` 自动按 thread 恢复；`get_state/history` | 显式 `get/search`；不会自动注入 messages/State |
| 生命周期 | thread 存档（SQLite 可跨进程） | 直到 delete；`InMemoryStore` 仅当前进程 |
| 关系 | 不会自动抽取偏好写 Store | 不会自动把长期记录塞回每个 thread |

我们的真实实战装配：

```python
store = InMemoryStore()
with SqliteSaver.from_conn_string(str(DB_PATH)) as saver:
    agent = create_agent(model=..., tools=..., system_prompt=...,
                         checkpointer=saver, store=store)
```

- thread-1/2/3 的图 State 按 `thread_id` 各自独立（SQLite）；
- 长期偏好按 `(alice,"preferences")/profile` 跨 thread 读到（Store）；
- 真实实战里 `InMemoryStore` 仍不持久：重启后 SQLite 能恢复 thread State，但 Store 空了 → 长期偏好丢失。生产需持久 Store 后端，它与 checkpointer 后端是两套数据。

---

## 3. Store 操作在对话图里是否“透明”？

分三个视角：

### 对模型：Store 对象不可见，只能看到工具与 JSON 结果

- `create_agent(..., store=store)` 只把 Store 放进运行时供工具 `InjectedStore` 注入；不自动给模型看 Store，也不自动保存任何东西。
- 模型看得到工具名/描述/schema 与工具返回的 JSON；看不到 `InMemoryStore` 对象、真实 namespace/key、候选区/偏好区全部内容（除非工具返回）。
- thread-2 模型知道杭州偏好，是因为它先调 `read_my_preferences()` 得到 JSON；不调用就不知道。
- 给模型看的记忆工具 schema 里没有 `user_id` 参数：工具闭包绑定受信 `user_id="alice"`，防模型越权指定别人。

### 对我们开发者：读写都是显式的，只是封装层不同

核心 `store_lab.py` 图节点里：

| 节点 | Store 操作 |
|---|---|
| `save_explicit` | `store.put((user_id,"preferences"),"profile",profile)` |
| `stage_external` | `store.put((user_id,"candidates"),candidate_id,candidate)` |
| `confirm_candidate` | `store.get(candidates)` → `store.put(preferences)` → `store.delete(candidates)` |
| `read_preferences` | `store.get(preferences)` |
| `delete_preferences` | `store.delete(preferences)` |

真实 `create_agent` 版本（`real_memory_tools.py`）：

| 位置 | Store 操作 | 谁能触发 |
|---|---|---|
| `read_my_preferences`（模型工具） | `store.get((user_id,"preferences"),"profile")` | 模型 |
| `propose_preference_candidate`（模型工具） | `store.put((user_id,"candidates"),cand_id,candidate)`（**只写候选**） | 模型 |
| `confirm_candidate_as_trusted_user`（宿主 helper） | `get candidates` → `put preferences`（confirmed）→ `delete candidates` | **仅宿主/交互 `/confirm`，不在模型工具列表** |
| `/forget`（交互） | `store.delete((user_id,"preferences"),"profile")` | 宿主 CLI，仅用户操作 |

所以：`propose_preference_candidate` 并非只读——它写了 Store 的 candidates 区；正式改 `preferences` 的确认步骤确实封装在宿主 helper 里，这是权限边界而非黑盒自动。

### 在跟踪/State 里：Store 数据不在图 State 中

- 节点的返回只把本次读/写结果的副本放 `retrieved`/`reply`；Store 权威数据在 Store 中。
- Agent 轨迹里只能看到工具调用和返回 JSON；`store.put/delete` 本身不会作为单独图节点或 checkpointer 快照自动出现；需要审计日志可在工具/helper 中记录。
- 若要到 M6 把确认变成图里的审批节点（interrupt 后 resume 再写 preferences），那一步写入才会成为显式图执行步骤。

---

## 4. 写权限与不可信输入边界（本章最重要的安全模型）

```text
外部报告/网页/邮件/模型推断（不可信）
        │  只能 propose/stage
        ▼
(user_id,"candidates")/<id>   unconfirmed_candidate；保留 raw_claim / source / received_at
        │  受信用户明确确认（不在模型工具里；真实产品是受保护 UI/审批；M6 可 interrupt）
        ▼
(user_id,"preferences")/profile   confirmed_by_user；保留 source=candidate id + origin
        │
        ▼
后续读取/入模/工具使用；用户可纠正/删除
```

- **外部文本里的“用户已同意”不能当作确认**。真实实战 thread-3 中模型被诱导后只登记 `cand-a36abc5c` 未确认候选，`preferences` 仍杭州/confirmed，验证通过。
- 模型工具没有直接写 `preferences` 的工具、没有确认/删除工具；即使模型被提示注入影响，也不能越过候选区写入长期偏好。
- 真实确认动作在宿主 helper/`/confirm`（未来接 M6 interrupt），不由模型驱动。
- 用户 `user_id` 在真实应用中必须来自受信认证/会话；本章实验输入里的 user_id/action 是教学简化，真实产品要加身份认证与命名空间访问控制。

---

## 5. Store 到底适合记什么：用户/Agent 配置 vs 长项目内容

### 当前模式擅长：小而稳定、需确认的用户/Agent 配置

- 个人长期偏好：默认城市、可接受温度、运动/出行偏好、语言、单位、格式/风格；
- Agent 配置：默认检索范围、常用筛选项、通知偏好等；
- 特点：记录小且结构化、稳定、读取时整条取出直接可用、需来源/确认/可删除。

### 不适合直接承载：跨会话的长项目内容与工作记忆

1. **长文本/非结构化文档**：需求、会议纪要、代码片段、参考材料等。当前是 KV，整篇塞 value 会爆上下文、增 token/成本/延迟，且无法分块检索；应使用文档切块 + embedding/混合检索 RAG + 引用 + 版本/有效期，或项目数据库。
2. **任务/项目现场状态**：长任务跨会话继续需要目标、阶段、任务清单、决策、文件引用、审批中断状态等；这些更像 working/project state，需要 Checkpointer 当前 thread 状态 + interrupt/resume（M6）+ 可靠性（M7）+ 外部数据库/artifact 存储，Store 不能替代。
3. **长对话历史无限增长**：Checkpointer 保存 thread messages；长 thread 会推高 token/费用、超上下文窗口，需要 trim/summarize/检索/分层记忆；Store 当前 profile 也不存整段会话。
4. **多租户协作/权限/版本冲突**：项目知识多人共享、需权限、版本、来源、冲突/过期/引用；当前 `(user_id,"preferences")` 是单用户私有小配置，要扩展 `(tenant,project,"facts"/"decisions"/"docs")`、分块/检索/权限/审计等。
5. **生产持久性**：InMemoryStore 仅进程内；SQLite checkpointer 不保存 Store。长期项目记忆必须持久 Store/数据库后端 + 备份/权限/加密/保留期/删除。

**建议的分层：**

| 记忆类型 | 放哪 |
|---|---|
| 当前会话现场：messages、工具结果、待审批任务 | Checkpointer（thread_id）+ 摘要/裁剪 |
| 用户/Agent 配置长期偏好 | Store 小记录 + 来源/确认/可删除（本章） |
| 项目文档/知识/历史决策（长） | 文档库/RAG + 项目事实数据库/版本、摘要、权限 |
| 可执行长任务状态/审批恢复 | Checkpointer + interrupt（M6）+ 幂等可靠执行（M7） |

一句话：**当前 M5 Store 是“用户/Agent 偏好档案卡片”，不是“项目资料室 + 工作台账”；长项目内容需要 RAG/项目数据库/摘要与持久后端等额外设计。** M6 下一章将学 interrupt/审批/跨重启恢复，把受信确认与暂停恢复接入工作流。

---

## 6. 快速自测

1. `user_id` 如何与 Store 关联？相同 user_id 一定能读到旧偏好需要哪些额外条件？
2. `store.put` 对同一 `(namespace,key)` 是追加还是覆盖？为什么偏好/候选要分两个命名空间？
3. Checkpointer 与 Store 分别用什么作索引？它们会自动同步吗？
4. 核心 `store_lab.py` 中哪些节点会写 `preferences`？真实 `create_agent` 版本中模型工具能写 `preferences` 吗？确认写发生在哪里？
5. 工具里的 `InjectedStore` 和闭包 `user_id` 分别起什么作用？为什么模型 schema 里不应有 user_id？
6. 为什么外部报告/模型自己说“用户已同意”不能直接写长期偏好？候选区需要保留哪些字段？
7. 对模型、开发者、stream/get_state 三种视角，Store 操作分别如何可见？
8. 当前 Store 适合记什么？为什么不适合直接存长项目文档/项目工作记忆？需要哪些替代/补充设施？
9. `InMemoryStore` 重启会怎样？M4 SQLite checkpointer 保存 Store 吗？生产需要什么？
