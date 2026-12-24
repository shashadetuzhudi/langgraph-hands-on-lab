```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	work(work)
	report_success(report_success)
	stop_max_attempts(stop_max_attempts)
	wrap_up_remaining(wrap_up_remaining)
	__end__([<p>__end__</p>]):::last
	__start__ --> work;
	work -.-> report_success;
	work -.-> stop_max_attempts;
	work -.-> wrap_up_remaining;
	report_success --> __end__;
	stop_max_attempts --> __end__;
	wrap_up_remaining --> __end__;
	work -.-> work;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```
