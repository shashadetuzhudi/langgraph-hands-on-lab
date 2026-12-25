# M7 技术重点：重试边界、工具/节点策略、幂等账本与 unknown

> 2026-12-25。配合 [技术总结_M7.md](技术总结_M7.md)、[笔记.md](笔记.md)、[真实add可靠chat_调用流程.md](真实add可靠chat_调用流程.md)。

---

## 1. `RetryPolicy`（节点）与 `ToolRetryMiddleware`（工具）对比

| | `RetryPolicy` 节点级 | `ToolRetryMiddleware` 工具级 |
|---|---|---|
| 挂载位置 | `StateGraph.add_node(name, fn, retry_policy=RetryPolicy(...))` | `create_agent(..., middleware=[ToolRetryMiddleware(...)])` |
| 重试对象 | 整个节点函数（从头重跑） | 模型发出的某一次工具调用（同参数重新调 tool 函数） |
| 次数参数 | `max_attempts=3`：总尝试（含初次） | `max_retries=2`：初次外的重试次数（总 1+2=3） |
| 异常过滤 | `retry_on=TransientError`（类/列表/谓词） | `retry_on=(TransientTimeout,)`（类元组/谓词） |
| `tools=` 范围 | 不适用（节点全重跑） | `tools=["add"]` 只包指定工具；模型调用另有 ModelRetryMiddleware |
| 耗尽后 | 抛最后异常给 `graph.invoke` 调用方；可另配 `error_handler` 降级（仅 timeout/异常节点） | `on_failure="error"` 抛异常；`"continue"`/自定义 formatter 返回失败消息给模型 |
| 退避参数 | `initial_interval`/`backoff_factor`/`max_interval`/`jitter` | `initial_delay`/`backoff_factor`/`max_delay`/`jitter` |

### 1.1 参数语义

- `max_attempts=3`：attempt#1 初次、attempt#2/#3 重试；全失败抛最后异常。
- `max_retries=2`：初次之外最多再重试 2 次 → 总尝试 3 次；不要与 max_attempts 混。
- 等待：第一次重试前 `initial_interval/initial_delay`；之后乘 `backoff_factor`，封顶 `max_interval/max_delay`；`jitter=True` 加随机抖动避免惊群，教学设 False 让结果确定。
- 本次 `initial_interval=0.01, backoff_factor=1.0, max_interval=0.05` → 每次重试等待 0.01s；观察耗时 ~0.025s = 两次等待+调度开销。
- `retry_on` 只匹配部分异常：`PermanentError` 不在 `retry_on=TransientError` 中 → 一次就抛，不重试。生产中用谓词按 `TimeoutError/ConnectionError/HTTP 5xx/429` vs `400/401/403/404` 分类。

### 1.2 空异常类为何能匹配？

`class TransientTimeout(TimeoutError): pass` 没有任何字段，但 `raise TransientTimeout("...")` 创建的是该类型实例；中间件 `isinstance(exc, TransientTimeout)` → True 就重试。匹配的是**类型/继承**，不是消息字符串或属性；需要按 `status_code` 等判断时传 predicate `(exc)->bool`。

### 1.3 重试边界：从头重跑

- 节点或工具代码会从函数开头重新执行；失败尝试的 State 更新不合并，但外部副作用（写账本/发邮件/文件/计数）不会回滚。
- 所以 interrupt/审批/发信等副作用不能放在无幂等保护的自动重试路径；重试前要先明确它是否幂等/只读。

---

## 2. 超时与降级

- 本机 `langgraph 1.3.6` 节点 `timeout=...` 仅 async 节点支持（sync 无法安全取消）；超时触发 `NodeTimeoutError`，可由 `retry_policy` 决定重试或由 `error_handler` 降级。
- `error_handler` 参数必须写类型注解 `error: NodeError` 才会被注入；外层 `NodeError.node` 是节点名，`NodeError.error` 是内层 `NodeTimeoutError`。我们第一次没写注解时被当普通 State 字段导致 `TypeError: missing 1 required positional argument: 'error'`，修正后才正确降级。
- 降级返回 State 更新（`status=degraded`、`weather=降级…`、`error_type=NodeTimeoutError`）或 `Command` 路由失败分支；真实业务降级要标注数据可能不是实时（避免冒充实时）。
- `ToolRetryMiddleware` 不负责测量墙钟超时：它只捕获异常/退避重试。真实超时由 HTTP client timeout、`asyncio.wait_for`、SDK timeout 抛出 `TimeoutError` 等；若底层永远卡住不抛，重试中间件无法救。

---

## 3. 幂等键与持久账本

- 幂等：同一业务请求执行多次，外部效果与执行一次相同。纯 `add(a,b)` 天然幂等（无副作用）；发邮件/扣费/写库不幂等，需外部去重。
- **幂等键动作前生成并持久化**：`delivery_key = thread_id + draft_hash/version` 或请求 ID；重试复用同 key，不能每次随机。我们的 `add-<a>-<b>` 仅演示内容键，真实邮件用 draft hash/业务流水。
- 去重由**外部持久账本原子执行**：数据库 PRIMARY KEY/UNIQUE、事务查重插、网关/outbox；内存 set 跨进程/多实例无效。
- `FakeMailGateway`：`sent_ledger(id, delivery_key, subject, body, sent_at)`；`idempotent=True` 先查 key 存在则不再 INSERT 返回 `duplicate_request=True`；`lose_first_response=True` 在 COMMIT 后第一次抛 `GatewayResponseLost`（已发但响应丢）。
- `add_ledger(delivery_key PRIMARY KEY, a,b,result,created_at)`：`add` 先查 key，存在直接返回 `cached=True`（跳过 `a+b` 和 INSERT）；不存在才计算/插入。第一版 `real_add_reliability_chat.py` 把纯 add 人为包装成有副作用操作以演示该账本；第二版 `real_add_retry_simple.py` 证明纯 add 无需账本。

### 3.1 exp3 关键对比

| 场景 | 节点调用 | send 接口调用 | 账本条数 | 最终 State |
|---|---|---|---|---|
| 非幂等网关 + 响应丢失 + 重试一次 | 2 | 2 | **2**（重复发） | status=sent |
| 幂等网关 + 响应丢失 + 重试一次 | 2 | 2 | **1**（第二次 duplicate_request=True） | status=sent |

**接口调用次数 ≠ 实际外部效果次数**：幂等网关第二次命中账本返回已有记录，实际只发送一次。`test_idempotency_persists_across_gateway_instances` 验证新网关实例重开同一 SQLite 账本仍去重。

---

## 4. unknown 不是 failed

- 响应丢失/超时且不确定动作是否发生 → 状态应为 `unknown`，不能当 failed 重发，也不能宣称成功；先只读查外部状态 `gateway.lookup(delivery_key)`。
- found → `sent`（exp4：send 仅1次、账本1条、`resolution=gateway_lookup_found`）；lookup None 且确认事务未提交 → `not_sent_confirmed`，才可按同 key 安全重试；查询本身不可用/最终一致不确定 → 保持 unknown 后台/人工对账。
- unknown 与 failed 的区别：failed 是明确没有发生副作用（可重试）；unknown 是不知道是否发生（不能盲重试，先查账）。

---

## 5. 三个真实/极简单文件示例的分工

| 文件 | 是否用数据库 | 用途 | 实测 |
|---|---|---|---|
| `real_add_reliability_chat.py` | ✅ SQLite `real_add_ledger.sqlite` | 真实 qwen4-max + add + `ToolRetryMiddleware` + 模拟幂等账本；演示超时重试与响应丢失幂等自检 | add(123,456) 前两次超时→第三次成功579/账本1条；add(9001,9002) 第一次写账本18003后抛超时→同 key 第二次 cached=True/账本1→1；✅ |
| `real_add_retry_simple.py` | ❌ | 极简真实模型 + 纯 add + `FAIL_LEFT=2`；看超时重试调用链 | 123+456 两次 FAIL_LEFT 1→0 后第三次成功579；再算7+8直接15；✅ |
| `real_weather_retry_simple.py` | ❌ | 真实 qwen4-max + 真实和风天气 `get_weather_now(city)` + `FAIL_LEFT=2`；前两次 `time.sleep(0.05)` 后抛 `TransientTimeout`（不访问 API），第三次真查天气 | 上海两次模拟超时，第三次真实和风 霾7℃/体感3℃/湿度49%/南风2级10km/h，模型引用真实数据；✅ |

注意：

- 第一版 `add` 里面没有重试循环/真正 timeout；`FAIL_LEFT`/`SIM` 是全局故障注入脚手架，生产应删除。重试由 `ToolRetryMiddleware` 包装工具调用，`max_retries=2` 对每次工具调用独立生效（不是全局只重试两次）。
- 第二版 `FAIL_LEFT` 全局计数消耗完就不再注入故障；这不是“中间件关闭”，后续若真实抛 `TransientTimeout` 仍会重试。
- 第三版有真实只读天气 API，重试安全；但生产仍需真实 HTTP timeout/异常分类/退避抖动/日志脱敏，不应保留 `time.sleep`、`FAIL_LEFT`。
- 生产模型/天气凭据来自本地 `config.toml [llm]/[qweather]`，不打印/不入库；M7 核心离线测试不联网。

---

## 6. 生产注意事项

1. 只读/纯计算可重试；有副作用必须幂等键+持久账本/outbox/worker；不可撤销副作用需人工补偿/对账。
2. 重试要设合理 max + 指数退避 + jitter + max interval；不要无上限重试或固定 0 延迟狂刷。
3. `retry_on` 只包含暂时错误；永久错误直接报，别重试。HTTP 5xx/429/连接超时可重试，4xx 参数/权限不重试。
4. 真实 client timeout 必须设置；中间件不测超时；sync 节点 timeout 限制、async/HTTP 客户端层处理。
5. 响应丢失 → unknown 查账；查不到且确认未提交才可重试；幂等键重试前后稳定。
6. 记录重试/最终状态/耗时/idempotency key/关联请求 id，日志脱敏（不要打印密码/真实邮箱正文/敏感数据）；SQLite 权限最小化/清理。
7. checkpoint 回滚不撤销外部副作用；不要让会重试的模型节点直接执行发邮件/扣费，副作用应放审批后的独立幂等步骤/worker（M6+M7 组合）。
