# LangGraph 实战实验区（M0–M9）

以实验为主的 LangGraph 学习仓库：**中文讲义 + 可运行代码 + 离线测试 + 真实 API 联调日志**。
从环境定位、纯函数 `StateGraph`，到真实云端 LLM 调用真实和风天气工具的 Agent、带上下文记忆的持续对话 chat，再到动态并行、失败隔离、Command/条件边路由与循环控制、Checkpointer 持久化线程记忆与时间旅行、跨 thread 长期记忆 Store、interrupt 人工审批/拒绝/跨进程恢复、重试/超时降级/幂等账本/unknown 对账、M8 的流式输出/离线集成 pytest/本地脱敏日志/真实天气问答评估，以及 M9 的子图与子 Agent（父子 State 边界、checkpointer namespace、工具包装、权限/预算/白名单护栏、真实父子 Agent 天气+空气质量）。

> 当前公开版本包含 **M0–M9** 十个章节；后续章节整理后会继续更新。

---

## 章节导航

### M0 环境与定位

- [笔记.md](M0_环境与定位/笔记.md)：三框架定位、Python 3.11 公共环境、安装踩坑、最小模型请求与能力探测（工具调用/流式/usage/结构化输出）
- [验收.md](M0_环境与定位/验收.md)
- [Quickstart运行逻辑说明.md](M0_环境与定位/Quickstart运行逻辑说明.md)：官方 Quickstart 计算器 Agent 的逐步运行逻辑
- [技术总结_M0与Quickstart.md](M0_环境与定位/技术总结_M0与Quickstart.md)：M0 探针与 Quickstart 的关系、职责边界与易错点
- 代码：[src/quickstart.py](M0_环境与定位/src/quickstart.py)（手写 Quickstart，含中文注释）、`check_env.py`、`smoke_chat.py`、`probe_capabilities.py`

### M1 纯函数 StateGraph

- [笔记.md](M1_纯函数图/笔记.md)：`State` 设计、节点部分更新、`operator.add` reducer、条件分支、Mermaid
- [验收.md](M1_纯函数图/验收.md)
- [技术总结_并行与Reducer.md](M1_纯函数图/技术总结_并行与Reducer.md)：节点绑定、reducer 约定、fan-out/fan-in 与并行思路
- 主实验：[src/pipeline.py](M1_纯函数图/src/pipeline.py)「候选城市跑步判断流水线」——全纯函数、无模型、可重复测试
- 离线测试 25 个，全部通过（约 0.02s）

### M2 模型与工具（真实接入）

- [笔记.md](M2_模型与工具/笔记.md)：真实和风天气工具、手写 Graph 天气 Agent、`create_agent` 高层基线、结构化判断校验、上下文记忆 chat
- [技术总结_M2.md](M2_模型与工具/技术总结_M2.md)：体系化总结
- [调用链路顺序说明.md](M2_模型与工具/调用链路顺序说明.md)：一次提问从用户输入 → 模型 → 工具 → 回答的逐步时序
- [验收.md](M2_模型与工具/验收.md)
- 核心代码：
  - [src/weather_tools.py](M2_模型与工具/src/weather_tools.py)：3 个真实 `@tool`（实况 / 3或7天预报 / 空气质量）
  - [src/weather_agent_graph.py](M2_模型与工具/src/weather_agent_graph.py)：手写 Graph Agent（工具节点防御、`max_llm_calls` 预算）
  - [src/create_agent_baseline.py](M2_模型与工具/src/create_agent_baseline.py)：`create_agent` 高层基线对照
  - [src/structured_judgment.py](M2_模型与工具/src/structured_judgment.py)：真实事实 → Pydantic 结构化判断 → 代码校验
  - [src/chat_memory.py](M2_模型与工具/src/chat_memory.py)：**带上下文记忆的持续对话 chat**（`MemoryChat` + 交互 CLI + `--demo`）
- 离线测试 15 个，全部通过（约 0.05s，FakeModel/假工具/合成事实，不联网）

### M3 并行与动态路由（确定性工作流进阶）

- [笔记.md](M3_并行与动态路由/笔记.md)：Send 动态 fan-out/fan-in、失败分支隔离、`Command` 路由、显式循环上限与 Mermaid
- [技术总结_M3.md](M3_并行与动态路由/技术总结_M3.md)：`Send`+reducer、`results/errors` 双通道、Command vs 显式条件边、三层循环控制、State 快照语义
- [技术重点与难点.md](M3_并行与动态路由/技术重点与难点.md)：10 个易混点逐个拆解（任务清单 vs 结果列表、update/goto/updates、阈值 `<=2` vs `<=3` 等）
- [验收.md](M3_并行与动态路由/验收.md)
- 核心代码（全部纯函数、离线、不调用模型/不联网）：
  - [src/weather_fanout.py](M3_并行与动态路由/src/weather_fanout.py)：`Send` 动态并行取数 + reducer 汇总 + 失败隔离
  - [src/command_router.py](M3_并行与动态路由/src/command_router.py)：`Command(update, goto)` 数据质量路由（齐全/补查/次数用完说明）
  - [src/loop_guard.py](M3_并行与动态路由/src/loop_guard.py)：显式 `max_attempts`、`RemainingSteps` 主动收尾、`recursion_limit` 硬兜底
  - 正式实验 `exp1`–`exp5` + 极简学习版 `exp6`–`exp11`（姓名年龄 +1 的 Send/失败隔离、成绩检查的 Command/显式条件边、循环保护 `wrap` 等）
  - [src/test_workflows.py](M3_并行与动态路由/src/test_workflows.py)：24 个离线 unittest，全部通过（约 0.04s）
  - `output/`：实验日志、报告、3 张 Mermaid 图（Send / Command / Loop）

### M4 持久化与短期记忆（Checkpointer）

- [笔记.md](M4_持久化/笔记.md)：Checkpointer 概念、`InMemorySaver`、SQLite 跨进程恢复、`get_state/history`、replay/fork 与外部副作用，以及两个真实 LLM 接入版本
- [技术总结_M4.md](M4_持久化/技术总结_M4.md)：章节体系化总结
- [技术重点_create_agent与cfg.md](M4_持久化/技术重点_create_agent与cfg.md)：专题讲清 `create_agent` 封装了什么/没封装什么、`cfg` 中 `thread_id`/`checkpoint_id` 如何标识与隔离会话
- [验收.md](M4_持久化/验收.md)
- 核心代码（exp1–exp4 为确定性纯函数/假聊天图，不联网）：
  - [src/memory_graph.py](M4_持久化/src/memory_graph.py)：共享 `messages(add_messages)+turns` 假聊天图
  - [src/exp1_memory_thread.py](M4_持久化/src/exp1_memory_thread.py)：`InMemorySaver` 同 thread 多轮/不同 thread 隔离/`get_state`
  - [src/exp2_sqlite_write.py](M4_持久化/src/exp2_sqlite_write.py) → [src/exp2_sqlite_resume.py](M4_持久化/src/exp2_sqlite_resume.py)：SQLite 跨独立进程写入→恢复继续；对照新 `InMemorySaver` 丢失
  - [src/exp3_state_history.py](M4_持久化/src/exp3_state_history.py)：`get_state_history`（两轮 6 个快照，最新在前）
  - [src/exp4_time_travel.py](M4_持久化/src/exp4_time_travel.py)：旧 checkpoint replay/fork；外部假副作用不回滚
  - [src/test_m4_offline.py](M4_持久化/src/test_m4_offline.py)：10 个离线 unittest，全部通过（约 0.11s）
- 追加的真实 LLM 接入（SQLite checkpointer，每轮只传新 `HumanMessage`）：
  - [src/real_basic_chat.py](M4_持久化/src/real_basic_chat.py)：真实 `qwen4-max` 无工具会话，第2轮记得姓名/颜色
  - [src/real_weather_chat.py](M4_持久化/src/real_weather_chat.py) + [src/m4_weather_tools.py](M4_持久化/src/m4_weather_tools.py)：`create_agent(..., checkpointer=SqliteSaver)` + 真实和风天气工具；第2轮无城市名仍沿用上海查真实空气质量
  - `output/real_basic_chat.log`、`real_weather_chat.log` 留档；SQLite 数据库被 `.gitignore` 排除

### M5 长期记忆 Store（跨 thread 偏好 / 来源确认 / 真实实战）

- [笔记.md](M5_长期记忆Store/笔记.md)：Store vs Checkpointer、命名空间 `(user_id,"preferences"/"candidates")`、来源/确认/删除、真实 LLM + Store + 天气工具实战（§6.5）
- [技术总结_M5.md](M5_长期记忆Store/技术总结_M5.md)：原理、写入规则、核心与真实实验结论、记忆边界
- [技术重点_Store标识与记忆边界.md](M5_长期记忆Store/技术重点_Store标识与记忆边界.md)：`user_id`/namespace 地址、读写可见性、模型/宿主权限边界、Store 适合记什么
- [流程图_四次实验与Store.md](M5_长期记忆Store/流程图_四次实验与Store.md)：四次实验从哪个 thread/user_id 开始、改哪个精确 Store 地址
- [验收.md](M5_长期记忆Store/验收.md)
- 核心代码（exp1–exp3 为确定性纯函数 + `InMemoryStore` + `InMemorySaver`，不联网）：
  - [src/store_lab.py](M5_长期记忆Store/src/store_lab.py)：`save_explicit / stage_external / confirm_candidate / read_preferences / delete_preferences` + `build_store_graph(checkpointer,store)`
  - [src/exp1_cross_thread_preferences.py](M5_长期记忆Store/src/exp1_cross_thread_preferences.py)：同用户新 thread 读回偏好；bob 命名空间隔离；checkpointer State 对比
  - [src/exp2_untrusted_candidate.py](M5_长期记忆Store/src/exp2_untrusted_candidate.py)：外部报告只入未确认候选；用户确认后才升级长期偏好并保留来源链
  - [src/exp3_delete_preferences.py](M5_长期记忆Store/src/exp3_delete_preferences.py)：删除偏好后读取为空
  - [src/test_m5_offline.py](M5_长期记忆Store/src/test_m5_offline.py)：11 个离线 unittest，全部通过（约 0.08s）
- 追加真实实战（真实 `qwen4-max` + 真实和风天气工具 + `InMemoryStore` + `SqliteSaver`）：
  - [src/real_memory_chat.py](M5_长期记忆Store/src/real_memory_chat.py) + [real_memory_tools.py](M5_长期记忆Store/src/real_memory_tools.py) + [m5_weather_tools.py](M5_长期记忆Store/src/m5_weather_tools.py)：模型只能读偏好/提交未确认候选；宿主受信确认后才写长期偏好；新 thread 读取杭州偏好查真实天气；外部报告诱导不能改长期偏好
  - `output/real_memory_chat.log` 留档；演示 SQLite 被 `.gitignore` 排除；`InMemoryStore` 仅进程内，重启丢长期记忆

### M6 人类在环（interrupt / 审批 / 拒绝 / 跨进程恢复）

- [笔记.md](M6_人类在环/笔记.md)：手写审批图 exp1–3、真实 LLM+天气邮件审批、持久 y/n/A 策略与 `/调整审批策略`、真实 SMTP 实测、极简单文件 `add` 示例
- [技术总结_M6.md](M6_人类在环/技术总结_M6.md)：interrupt/Command(resume)/checkpointer 原理、三层实现、真实 SMTP 与测试结果
- [技术重点_interrupt与审批协议.md](M6_人类在环/技术重点_interrupt与审批协议.md)：暂停捕获、节点/工具重入、恢复协议、哈希/篡改/错 thread/重复保护、工具 JSON 与模型幻觉边界
- [真实邮件chat_框架与调用流程.md](M6_人类在环/真实邮件chat_框架与调用流程.md)：真实版组件图与时序，解释工具内 `interrupt` 如何接 `agent.invoke(Command(resume=...))`
- [验收.md](M6_人类在环/验收.md)
- 核心代码（手写 StateGraph + 本地假邮件 outbox；确定性离线）：
  - [src/mail_lab.py](M6_人类在环/src/mail_lab.py)：`draft_email`、`approval_gate`（`interrupt(payload)`）、`route_after_approval`、假 `send_email`、`report_rejected`、`build_mail_graph(checkpointer,outbox_path)`、`canonical_draft_hash`
  - [src/exp1_pause_resume_approve_reject.py](M6_人类在环/src/exp1_pause_resume_approve_reject.py)：InMemorySaver 暂停/批准/拒绝/坏恢复值/错哈希
  - [src/exp2_sqlite_pause.py](M6_人类在环/src/exp2_sqlite_pause.py) → [src/exp2_sqlite_resume.py](M6_人类在环/src/exp2_sqlite_resume.py)：SqliteSaver 暂停→进程退出→新进程恢复同一草稿并批准
  - [src/exp3_tamper_duplicate_wrong_thread.py](M6_人类在环/src/exp3_tamper_duplicate_wrong_thread.py)：update_state 篡改草稿/错 thread/重复批准
  - [src/test_m6_offline.py](M6_人类在环/src/test_m6_offline.py)：11 个离线 unittest，全部通过（约 0.12s）
- 真实接入（使用本地 `config.toml` 的 `[llm]`/`[qweather]`，真实邮件用 gitignored `[email]`，未入库）：
  - [src/real_mail_chat.py](M6_人类在环/src/real_mail_chat.py) + [real_mail_tools.py](M6_人类在环/src/real_mail_tools.py) + [approval_policy.py](M6_人类在环/src/approval_policy.py) + [real_email_sender.py](M6_人类在环/src/real_email_sender.py)：真实模型+真实天气+邮件工具内 `interrupt`；`y/n/A`、`/调整审批策略`、持久策略；支持 `--local-sender` 演练；真实 SMTP_SSL 实测外发成功
  - [src/real_add_approval_chat.py](M6_人类在环/src/real_add_approval_chat.py)：单文件极小示例：真实模型+唯一工具 `add(a,b)`+工具内 `interrupt` 权限审批 `y/n`
  - [src/test_real_mail_offline.py](M6_人类在环/src/test_real_mail_offline.py)：11 个离线测试（策略/SMTP mock/本地 eml/工具策略分支），全部通过（约 0.21s）
  - `output/`：核心日志、真实邮件演练/真实发送审计（含个人邮箱地址的审计、`.eml`、真实邮件 SQLite 均被 `.gitignore` 排除，不入库）

### M7 可靠性（重试 / 超时降级 / 幂等账本 / unknown 对账）

- [笔记.md](M7_可靠性/笔记.md)：RetryPolicy、timeout/error_handler、幂等网关账本、unknown 对账、真实单文件示例
- [技术总结_M7.md](M7_可靠性/技术总结_M7.md)：章节体系化总结
- [技术重点_重试幂等与unknown.md](M7_可靠性/技术重点_重试幂等与unknown.md)：节点/工具重试语义、`max_attempts` vs `max_retries`、空异常类匹配、幂等键时机、unknown 与 failed 等
- [真实add可靠chat_调用流程.md](M7_可靠性/真实add可靠chat_调用流程.md)：`ToolRetryMiddleware` + SQLite 幂等账本的调用流程图
- [验收.md](M7_可靠性/验收.md)
- 核心离线代码（确定性本地函数 + SQLite 假网关账本，不联网/无 key）：
  - [src/gateway.py](M7_可靠性/src/gateway.py)：`FakeMailGateway`（幂等/非幂等发送账本、`GatewayResponseLost`、`lookup`）
  - [src/exp1_retry_transient_permanent.py](M7_可靠性/src/exp1_retry_transient_permanent.py)：暂时错误重试3次成功 / 永久错误不重试
  - [src/exp2_timeout_fallback.py](M7_可靠性/src/exp2_timeout_fallback.py)：异步节点 timeout + `error_handler` 降级
  - [src/exp3_idempotent_retry.py](M7_可靠性/src/exp3_idempotent_retry.py)：非幂等重试账本2条 vs 幂等网关账本1条
  - [src/exp4_reconcile_unknown.py](M7_可靠性/src/exp4_reconcile_unknown.py)：响应丢失→unknown→lookup 查账→sent/not_sent_confirmed
  - [src/test_m7_offline.py](M7_可靠性/src/test_m7_offline.py)：9 个离线 unittest，全部通过（约 0.18s）
- 真实模型单文件示例（需本地 `[llm]`/`[qweather]`，不入库）：
  - [src/real_add_reliability_chat.py](M7_可靠性/src/real_add_reliability_chat.py)：真实 qwen4-max + `add(a,b)` + `ToolRetryMiddleware` + SQLite `add_ledger`（含幂等模拟）；`--demo` 自动演示超时重试与 `/幂等测试` 逻辑
  - [src/real_add_retry_simple.py](M7_可靠性/src/real_add_retry_simple.py)：极简纯 add 重试（`FAIL_LEFT=2`，无数据库/幂等）
  - [src/real_weather_retry_simple.py](M7_可靠性/src/real_weather_retry_simple.py)：真实 qwen4-max + 真实和风天气工具 + `time.sleep(0.05)` 模拟超时重试

### M8 流式、测试与可观测性

- [笔记.md](M8_流式测试与可观测/笔记.md)：custom/updates/values/messages 流式、pytest、本地结构化日志脱敏、故障 trace、30 条真实天气问答测试评估
- [技术总结_M8.md](M8_流式测试与可观测/技术总结_M8.md)：章节体系化总结
- [技术重点_流式测试与可观测.md](M8_流式测试与可观测/技术重点_流式测试与可观测.md)：stream_mode 语义、测试断言分层、真实评估漂移边界、脱敏/可观测边界
- [调用流程_流式与真实验证.md](M8_流式测试与可观测/调用流程_流式与真实验证.md)：流式观察链 + 测试集→真实 chat 日志→对比报告数据流
- [真实天气问答测试_数据与结果.md](M8_流式测试与可观测/真实天气问答测试_数据与结果.md)：30 条三档测试集、期望快照、实际日志、对比验证结果（30/30）
- [验收.md](M8_流式测试与可观测/验收.md)
- 代码：
  - [src/stream_pipeline.py](M8_流式测试与可观测/src/stream_pipeline.py)、[src/exp1_stream_progress.py](M8_流式测试与可观测/src/exp1_stream_progress.py)、[src/exp2_messages_stream_real.py](M8_流式测试与可观测/src/exp2_messages_stream_real.py)：流式四模式、custom 进度、真实 token 流
  - [src/observability.py](M8_流式测试与可观测/src/observability.py)、[src/exp3_fault_trace.py](M8_流式测试与可观测/src/exp3_fault_trace.py)：本地 JSONL 脱敏日志、节点 I/O 故障定位
  - [src/weather_rules.py](M8_流式测试与可观测/src/weather_rules.py)、[src/test_m8_stream_and_observability.py](M8_流式测试与可观测/src/test_m8_stream_and_observability.py)、[src/test_m8_integration_pytest.py](M8_流式测试与可观测/src/test_m8_integration_pytest.py)：`pytest 14 passed`（流式/脱敏 6 + 跨章集成 8）
  - [src/build_weather_dataset.py](M8_流式测试与可观测/src/build_weather_dataset.py)、[src/real_weather_qa_chat.py](M8_流式测试与可观测/src/real_weather_qa_chat.py)、[src/analyze_weather_logs.py](M8_流式测试与可观测/src/analyze_weather_logs.py)：30 条真实天气问答生成/执行/对比
  - 数据：[data/weather_test_cases.jsonl](M8_流式测试与可观测/data/weather_test_cases.jsonl)、[data/weather_expected_results.jsonl](M8_流式测试与可观测/data/weather_expected_results.jsonl)；结果：[output/weather_chat_actual.jsonl](M8_流式测试与可观测/output/weather_chat_actual.jsonl)、[output/weather_eval_report.json](M8_流式测试与可观测/output/weather_eval_report.json)

### M9 子图与子 Agent

- [实验背景.md](M9_子图与子Agent/实验背景.md)：为什么要做子图/子 Agent 模拟、离线假空气数据对应真实生产的什么、先离线后真实的实验设计理由
- [笔记.md](M9_子图与子Agent/笔记.md)：阶段1离线子图节点/checkpointer/工具包装/委派护栏 + 阶段2真实父子 Agent 9条
- [技术总结_M9.md](M9_子图与子Agent/技术总结_M9.md)：章节体系化总结
- [技术重点_子图与权限.md](M9_子图与子Agent/技术重点_子图与权限.md)：State 边界、checkpoint namespace、权限/预算/不可信结果/Store 隔离
- [结果校验与信任边界.md](M9_子图与子Agent/结果校验与信任边界.md)：add 重算特例、天气来源一致/快照、情感无唯一真值、副作用查账本；当前真实天气 wrapper 只做白名单/结构校验的局限
- [调用流程_父子Agent.md](M9_子图与子Agent/调用流程_父子Agent.md)：真实父→子（空气质量）→综合回答调用流程
- [验收.md](M9_子图与子Agent/验收.md)
- 阶段1离线代码/测试：`src/m9_common.py`、`exp1_subgraph_as_node.py`、`exp2_subgraph_checkpoint.py`、`exp3_subagent_as_tool_offline.py`、`exp4_delegation_guardrails.py`、`test_m9_offline.py`（pytest 9 passed）
- 阶段2真实父子：`src/build_air_quality_dataset.py`、`src/real_parent_child_agent.py`、`src/analyze_parent_child_logs.py`；数据 `data/air_quality_cases.jsonl`、`data/air_quality_expected.jsonl`（9条三档各3）；实际日志 `output/parent_child_actual.jsonl`、报告 `output/parent_child_eval_report.json`（passed=9/9）
- 手动 add 父子教具：`src/simple_parent_child_add_chat.py`（极简：父 `delegate_add` → 子 `add`）；`src/guarded_parent_child_add_chat.py`（权限缩小+SharedBudget(3)+子 JSON 解析/白名单/自洽校验+错误 fallback，手动 `/模拟失败` `/reset` `/exit`）；`src/simple_add_chat.py` 仅单 Agent 对照（非父子）

### M9 进阶：动态路由与工程化（发动机课堂演示 + 模块编排 Agent）

- [M9进阶_动态路由与工程化/实验背景.md](M9进阶_动态路由与工程化/实验背景.md)：为什么从固定父子委派走向动态路由/工程化、发动机课堂演示任务与模块工具模拟的真实生产含义
- [M9进阶_动态路由与工程化/README.md](M9进阶_动态路由与工程化/README.md)
- **课堂演示成品**：[demo/index.html](M9进阶_动态路由与工程化/demo/index.html)（Chrome/Edge 双击离线打开）：单缸 + 直列四缸四冲程运动学动态演示；点火顺序 1-3-4-2、间隔 180°、曲轴/活塞/气门/火花；播放/暂停/±10°单步/角度滑条0-720/转速2-120RPM/单四缸切换；无 CDN/无构建
- 核心纯函数：[demo/src/engine_core.js](M9进阶_动态路由与工程化/demo/src/engine_core.js)；Canvas 渲染/交互：[render.js](M9进阶_动态路由与工程化/demo/src/render.js)、[app.js](M9进阶_动态路由与工程化/demo/src/app.js)；Node 测试：[engine_core.test.mjs](M9进阶_动态路由与工程化/demo/tests/engine_core.test.mjs)（6/6 PASS）
- **模块编排 Agent**：[src/classroom_engine_agent.py](M9进阶_动态路由与工程化/src/classroom_engine_agent.py) 真实 `qwen4-max` 按需路由；[src/module_tools.py](M9进阶_动态路由与工程化/src/module_tools.py) 5 个薄模块工具（`inspect_spec`/`single_cylinder`/`four_cylinder`/`run_demo_qa`/`get_demo_info`，内部直接调成品核心/测试/文件信息，只返回结果）；路由实测 5/5
- 数据/契约：[data/module_registry.json](M9进阶_动态路由与工程化/data/module_registry.json)、[data/golden_cases.json](M9进阶_动态路由与工程化/data/golden_cases.json)、[data/routing_cases.jsonl](M9进阶_动态路由与工程化/data/routing_cases.jsonl)
- 文档：[docs/工作流程与模块拆解.md](M9进阶_动态路由与工程化/docs/工作流程与模块拆解.md)、[docs/验收标准与测试报告.md](M9进阶_动态路由与工程化/docs/验收标准与测试报告.md)、[docs/教师使用说明.md](M9进阶_动态路由与工程化/docs/教师使用说明.md)

### 公共资源

- [LangGraph学习路径.md](LangGraph学习路径.md)：分阶段学习路线图
- [来源与版本核对.md](来源与版本核对.md)：官方入口与版本快照
- [common/labconfig.py](common/labconfig.py)：读取本地配置 `[llm]` / `[qweather]`，凭据输出自动脱敏
- [common/qweather.py](common/qweather.py)：真实和风天气只读 HTTP 客户端
- [config.example.toml](config.example.toml)：配置模板（无真实 key）
- [requirements.txt](requirements.txt) / [requirements-lock.txt](requirements-lock.txt)

---

## 快速开始

环境：Windows + Python 3.11+（本项目在 Python 3.11.9 上验证），核心依赖 `langgraph 1.3.6`、`langchain 1.7.1`、`langchain-openai 1.8.11`。

```powershell
# 1. 创建并激活虚拟环境
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. 复制配置模板，填入你自己的模型与（可选）和风天气配置
Copy-Item config.example.toml config.toml
# [llm]     ：OpenAI 兼容端点、api_key、model（M0/M2 需要）
# [qweather]：和风天气专属 api_host、api_key（M2 的真实天气工具需要；M1 不需要）

# 3. 运行实验（输出会同时写入该章 output/*.log）
cmd /c "run.cmd M0 smoke_chat.py"
cmd /c "run.cmd M1 exp2_pipeline_demo.py" # M1 主流水线演示；其余实验见 M1 笔记
cmd /c "run.cmd M1 test_pipeline.py"
cmd /c "run.cmd M2 demo_real_tools.py"
cmd /c "run.cmd M2 weather_agent_graph.py"
cmd /c "run.cmd M2 create_agent_baseline.py"
cmd /c "run.cmd M2 structured_judgment.py"
cmd /c "run.cmd M2 chat_memory.py --demo"
cmd /c "run.cmd M2 chat_memory.py"       # 进入交互式持续对话
cmd /c "run.cmd M2 test_m2_offline.py"
cmd /c "run.cmd M3 exp1_send_dynamic_fanout.py"  # Send 动态 fan-out；其余正式/极简实验见 M3 笔记
cmd /c "run.cmd M3 exp6_simple_send.py"          # 极简版：三个人年龄各 +1
cmd /c "run.cmd M3 test_workflows.py"            # M3 离线测试
cmd /c "run.cmd M4 exp1_memory_thread.py"        # InMemorySaver 线程记忆；其余 exp2–exp4 见 M4 笔记
cmd /c "run.cmd M4 test_m4_offline.py"          # M4 离线测试
cmd /c "run.cmd M4 real_basic_chat.py --demo"   # 真实 LLM 基础会话（需配置 [llm]）
cmd /c "run.cmd M4 real_weather_chat.py --demo" # 真实 LLM + 真实天气工具（需 [llm] + [qweather]）
cmd /c "run.cmd M5 exp1_cross_thread_preferences.py"  # Store 跨 thread 偏好；其余 exp2/exp3 见 M5 笔记
cmd /c "run.cmd M5 test_m5_offline.py"               # M5 离线测试
cmd /c "run.cmd M5 real_memory_chat.py --demo"       # 真实 LLM + Store + 真实天气工具实战
cmd /c "run.cmd M6 exp1_pause_resume_approve_reject.py"  # 核心 interrupt 审批/拒绝/坏值；其余 exp2/exp3 见 M6 笔记
cmd /c "run.cmd M6 test_m6_offline.py"                    # M6 核心离线测试
cmd /c "run.cmd M6 test_real_mail_offline.py"             # M6 真实邮件扩展离线测试
cmd /c "run.cmd M6 real_add_approval_chat.py"             # 单文件真实 LLM + add 工具权限审批
cmd /c "run.cmd M6 real_mail_chat.py --local-sender"      # 真实 LLM+天气邮件审批演练（不真实外发）
cmd /c "run.cmd M6 real_mail_chat.py --user alice"        # 真实 SMTP 发到自己的邮箱（需本地 [email] 配置）
cmd /c "run.cmd M7 exp1_retry_transient_permanent.py"     # 暂时错误重试/永久错误不重试；exp2–4 见 M7 笔记
cmd /c "run.cmd M7 test_m7_offline.py"                    # M7 核心离线测试
cmd /c "run.cmd M7 real_add_reliability_chat.py --demo"   # 真实 LLM + add + 超时重试 + SQLite 幂等自检
cmd /c "run.cmd M7 real_add_retry_simple.py --demo"       # 极简真实 LLM + add + FAIL_LEFT=2 模拟超时重试
cmd /c "run.cmd M7 real_weather_retry_simple.py --demo"   # 真实 LLM + 真实天气 + time.sleep 模拟超时重试
cmd /c "run.cmd M8 exp1_stream_progress.py"               # custom/updates/values 流式
cmd /c "run.cmd M8 exp2_messages_stream_real.py"          # 真实 token messages 流
cmd /c "run.cmd M8 exp3_fault_trace.py"                   # 故障节点 trace 定位
.\.venv\Scripts\python.exe -m pytest "M8_流式测试与可观测\src" -q   # 14 passed（pytest）
cmd /c "run.cmd M8 real_weather_qa_chat.py"               # 30条真实天气问答，写实际日志
cmd /c "run.cmd M8 analyze_weather_logs.py"               # 对比测试集/期望/实际日志→报告
cmd /c "run.cmd M9 exp1_subgraph_as_node.py"              # 子图作为父图节点 + subgraphs namespace
cmd /c "run.cmd M9 exp2_subgraph_checkpoint.py"           # 父子 checkpointer/namespace 实测
cmd /c "run.cmd M9 exp3_subagent_as_tool_offline.py"      # 子图包装成工具 JSON 边界
cmd /c "run.cmd M9 exp4_delegation_guardrails.py"         # 权限/预算/白名单/Store 隔离
.\.venv\Scripts\python.exe -m pytest "M9_子图与子Agent\src\test_m9_offline.py" -q   # 9 passed
cmd /c "run.cmd M9 simple_parent_child_add_chat.py --demo"      # 极简真实父子 add
cmd /c "run.cmd M9 guarded_parent_child_add_chat.py"            # 带护栏真实父子 add（手动 /模拟失败 /reset /exit）
cmd /c "run.cmd M9 real_parent_child_agent.py"            # 真实父子 qwen4-max + 和风天气/空气质量 9条
cmd /c "run.cmd M9 analyze_parent_child_logs.py"          # 对比报告
node "M9进阶_动态路由与工程化\demo\tests\engine_core.test.mjs"   # 发动机核心 Node 测试 6/6
cmd /c "run.cmd M9进阶 classroom_engine_agent.py --demo"           # 真实 qwen4-max 模块路由 5/5
cmd /c "run.cmd M9进阶 classroom_engine_agent.py"                  # 手动与课堂演示编排 Agent 对话
```

> `run.cmd` 只是用 `-ExecutionPolicy Bypass` 调 `run.ps1`，在 Windows PowerShell 5.1 下也能直接运行；也可手动 `\.venv\Scripts\python.exe M2_模型与工具\src\weather_agent_graph.py`。
> M2 的真实脚本会消耗少量云端模型与天气 API 配额，返回数值随实际时间变化；离线测试不联网。
> M3 全部是确定性纯函数实验，可任意重复运行、不消耗 API 配额。
> M4 的 exp1–exp4 与离线测试是确定性实验；两个 `real_*` 演示脚本会调用真实云端模型/和风天气 API，SQLite 文件（`output/*.sqlite`）保存本地对话状态，已被忽略不入库。
> M5 的 exp1–exp3 与离线测试是确定性实验；`real_memory_chat.py` 会调用真实模型/和风 API，长期记忆用 `InMemoryStore`（仅当前进程，重启丢失，生产需持久 Store 后端）；演示 SQLite 同样不入库。
> M6 的核心 exp1–3 与两个离线测试不联网/不需要模型 key；`real_add_approval_chat.py`、`real_mail_chat.py` 会调用真实云端 LLM/天气工具；真实发件需在本地 gitignored `config.toml` 填 `[email]`（`config.example.toml` 有通用模板），真实邮箱地址/授权码/含地址审计绝不入库。
> M7 的 exp1–4 与 `test_m7_offline.py` 全部离线、不联网/无 key；三个 `real_*` 单文件示例会调用真实模型/天气 API，属于演示/集成脚本，`FAIL_LEFT`/SQLite 账本为本地示例，SQLite 文件均不入库。
> M8 的流式/脱敏/集成 pytest 14 个离线、无网络/key；`exp2_messages_stream_real.py`、`real_weather_qa_chat.py` 与 `build_weather_dataset.py` 会调用真实 qwen4-max/和风天气 API（消耗少量配额）；测试临时目录固定 `.pytest_tmp`（已忽略），不生成带系统用户名的 pytest 临时目录。
> M9 阶段1 全部离线、无 LLM/网络/key；阶段2 的 `build_air_quality_dataset.py` 与 `real_parent_child_agent.py` 会调用真实 qwen4-max/和风天气/空气质量 API（9条分层用例）；预算/权限/白名单由工具配置和包装代码实现；日志/data 不含凭据。
> 仓库中的实测日志是 2026-12-23/24 的快照，仅作学习记录。

---

## 隐私与凭据

- 真实配置只放本地 `config.toml`，**已被 `.gitignore` 排除**；仓库只保留无真实值的 `config.example.toml`。
- 仓库中的日志、笔记与结果均为脱敏版本：模型端点/本地绝对路径用占位符表示，凭据统一显示为 `<REDACTED>`。
- 不要把自己的 `config.toml`、`.venv/` 或 IDE 目录提交到版本库。
- M2 的三个天气工具与 M6 的真实天气工具全部是只读 GET 查询；M6 真实邮件 chat 仅向本地 gitignored `[email]` 配置的本人邮箱发送（真实地址/授权码/含地址审计不写入文档或仓库）；其他写操作或支付类工具不在本仓库范围内。

---

## 测试与验证

| 模块 | 测试 | 说明 |
|---|---|---|
| M1 | `M1_纯函数图/src/test_pipeline.py` | 25 个离线 unittest，纯函数流水线、reducer、并行写冲突、分支路由 |
| M2 | `M2_模型与工具/src/test_m2_offline.py` | 15 个离线 unittest，FakeModel 驱动手写图所有分支、工具节点防御、预算、结构化校验、记忆历史 |
| M3 | `M3_并行与动态路由/src/test_workflows.py` | 24 个离线 unittest，Send 动态 fan-out、失败隔离、Command 路由、RemainingSteps/递归上限 |
| M4 | `M4_持久化/src/test_m4_offline.py` | 10 个离线 unittest，InMemorySaver 线程记忆、SQLite 跨连接恢复、状态历史、replay/fork（SQLite 文件自动临时清理） |
| M5 | `M5_长期记忆Store/src/test_m5_offline.py` | 11 个离线 unittest，跨 thread 偏好、命名空间隔离、不可信候选不污染、用户确认升级、删除 |
| M6 | `M6_人类在环/src/test_m6_offline.py` + `test_real_mail_offline.py` | 22 个离线 unittest：interrupt 暂停/恢复/拒绝/坏值/篡改/错 thread/重复、SQLite 重开；审批策略持久化、SMTP mock、本地 `.eml`、工具策略 |
| M7 | `M7_可靠性/src/test_m7_offline.py` | 9 个离线 unittest：RetryPolicy 暂时/永久/耗尽、async timeout 降级、非幂等重复/幂等去重/跨实例持久账本、unknown found/not_found |
| M8 | `M8_流式测试与可观测/src/test_m8_*.py` | 14 个 pytest：流式 custom/updates/values、脱敏/JSONL；跨章集成天气正常/缺失/超时、路由、审批、重试幂等、thread/Store 隔离；另有 30 条真实天气问答对比 30/30 |
| M9 | `M9_子图与子Agent/src/test_m9_offline.py` | 9 个 pytest：子图节点/namespace/checkpointer/工具包装/权限/预算/白名单/Store隔离；阶段2 真实父子天气+空气质量 9/9 |

M0/M2/M4/M5/M6/M7/M8/M9 的真实 API 联调日志保存在各自 `output/`，用于证明真实链路跑通；M3–M9 的确定性实验日志也保存在各自 `output/`；离线测试用于持续回归。
