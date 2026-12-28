# M9 调用流程：真实父 Agent → 子 Agent（空气质量）→ 综合回答

> 配合 [技术总结_M9.md](技术总结_M9.md)、[笔记.md](笔记.md) §8。

```mermaid
flowchart TD
  C["data/air_quality_cases.jsonl<br/>9条输入问题<br/>省会/地级/县级各3"] --> RUN["real_parent_child_agent.py"]
  RUN --> P1["父 Agent qwen4-max<br/>system: 先查天气+空气子Agent再综合"]
  P1 -->|"tool_call get_today_forecast(city)"| W["真实和风 weather_forecast(days=3)<br/>forecast[0] 今日条目"]
  W -->|"ToolMessage JSON {ok,data}"| P1
  P1 -->|"tool_call analyze_air_quality(city)"| B["SharedBudget limit=3：<br/>parent.analyze_air_quality 扣1"]
  B -->|"创建/调用"| CH["子 Agent qwen4-max<br/>tools 仅 get_air_quality"]
  CH -->|"tool_call get_air_quality(city)"| A["真实和风 air_quality(city)<br/>AQI/category/primary_pollutant/index/source"]
  A -->|"ToolMessage JSON {ok,data}"| CH
  B -->|"子内部工具调用时<br/>child.get_air_quality 扣1"| A
  CH -->|"子最终文本 JSON<br/>(可能 ```json 包裹)"| PARSER["parse_json_object + trust_only_air_fields<br/>白名单 city/aqi/category/...<br/>丢弃额外字段/恶意note；缺字段→ok:false"]
  PARSER -->|"ToolMessage {ok:true,data:白名单}"| P1
  P1 -->|"父最终回答"| LOG["output/parent_child_actual.jsonl<br/>parent_final_answer / parent_tool_calls<br/>weather_tool_result / child_tool_result<br/>child_trace/child_rounds / budget"]
  LOG --> AN["analyze_parent_child_logs.py<br/>读 cases+expected+actual"]
  E["data/air_quality_expected.jsonl<br/>18:07真实快照 weather+air"] --> AN
  AN --> REP["output/parent_child_eval_report.json<br/>passed=9/9 weather_match=9/9 air_match=9/9"]
```

## 关键边界

- `child_trace/child_rounds` 是 wrapper 闭包采集的审计记录，**不回传给父模型**；父只收到白名单 JSON ToolMessage。
- 子权限：`tools=[get_air_quality]` 物理上无 `get_today_forecast`/`analyze_air_quality`/发邮件。
- 预算：同一 `SharedBudget(3)` 实例；父 wrapper 调用 +1、子工具 +1；实测每条 used=2，history 与 used 一致。
- 校验：子 JSON 必须含 city/aqi/category 等；白名单只保留 `city,aqi,category,primary_pollutant,index_code,index_name,source`；解析失败/工具失败 → `{"ok":false,"error":...}`，父应如实 fallback。
- 结果：9/9 OK，耗时 7.756~13.165s/条（总 93.9s）；父工具序列每条均为 `get_today_forecast → analyze_air_quality`；子工具仅 `get_air_quality`；报告 9/9 通过。

## 补充：add 教学版对应关系（2026-12-28）

```text
真实天气版                          手动 add 教学版
父 qwen4-max                        父 qwen4-max
  get_today_forecast（父自己的天气）  （略；add 教学版只有委派）
  analyze_air_quality（wrapper）  ↔  delegate_add（wrapper）
       │ 闭包持有 child_agent           │ 闭包持有 child_agent
子 qwen4-max                        子 qwen4-max
  get_air_quality（真实和风空气）  ↔  add(a,b)
  → 白名单 JSON 返回父             → 白名单 {ok:true,a,b,result} 返回父
```

- 极简父子：[simple_parent_child_add_chat.py](src/simple_parent_child_add_chat.py)（父只有 `delegate_add`，子只有 `add`；`--demo` / 手动 `/exit`）；
- 带护栏：[guarded_parent_child_add_chat.py](src/guarded_parent_child_add_chat.py)（SharedBudget(3)、子 JSON 解析、白名单+`result==a+b`、错误 fallback；手动 `/模拟失败` `/reset` `/exit`）；
- 单 Agent 对照：[simple_add_chat.py](src/simple_add_chat.py)（不是父子，仅过简对照）。
