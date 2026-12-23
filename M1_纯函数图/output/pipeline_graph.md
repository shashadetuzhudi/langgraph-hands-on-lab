```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	normalize_cities(normalize_cities)
	fetch_weather(fetch_weather)
	judge_running(judge_running)
	outdoor_advice(outdoor_advice)
	indoor_advice(indoor_advice)
	__end__([<p>__end__</p>]):::last
	__start__ --> normalize_cities;
	fetch_weather --> judge_running;
	judge_running -.-> indoor_advice;
	judge_running -.-> outdoor_advice;
	normalize_cities --> fetch_weather;
	indoor_advice --> __end__;
	outdoor_advice --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```
