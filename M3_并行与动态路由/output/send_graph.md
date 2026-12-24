```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	normalize_cities(normalize_cities)
	fetch_city(fetch_city)
	aggregate_results(aggregate_results)
	__end__([<p>__end__</p>]):::last
	__start__ --> normalize_cities;
	fetch_city --> aggregate_results;
	normalize_cities -.-> fetch_city;
	aggregate_results --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```
