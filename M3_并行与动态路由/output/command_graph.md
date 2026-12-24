```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	data_check(data_check)
	retry_fetch_node(retry_fetch_node)
	judge_node(judge_node)
	explain_node(explain_node)
	__end__([<p>__end__</p>]):::last
	__start__ --> data_check;
	data_check -.-> explain_node;
	data_check -.-> judge_node;
	data_check -.-> retry_fetch_node;
	retry_fetch_node --> data_check;
	explain_node --> __end__;
	judge_node --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```
