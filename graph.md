```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	route_by_state(route_by_state)
	enrich_checks_open(enrich_checks_open)
	enrich_checks_merged(enrich_checks_merged)
	enrich_open_metadata(enrich_open_metadata)
	enrich_quality_open(enrich_quality_open)
	enrich_quality_merged(enrich_quality_merged)
	retry_checks(retry_checks)
	notify_now(notify_now)
	add_to_digest(add_to_digest)
	verify(verify)
	__end__([<p>__end__</p>]):::last
	__start__ --> route_by_state;
	add_to_digest --> verify;
	enrich_checks_merged --> enrich_quality_merged;
	enrich_checks_open --> enrich_open_metadata;
	enrich_open_metadata --> enrich_quality_open;
	enrich_quality_merged -.-> add_to_digest;
	enrich_quality_merged -.-> notify_now;
	enrich_quality_merged -.-> retry_checks;
	enrich_quality_open -.-> add_to_digest;
	enrich_quality_open -.-> notify_now;
	enrich_quality_open -.-> retry_checks;
	notify_now --> verify;
	retry_checks --> route_by_state;
	route_by_state -. &nbsp;merged&nbsp; .-> enrich_checks_merged;
	route_by_state -. &nbsp;open&nbsp; .-> enrich_checks_open;
	verify --> __end__;
	classDef default fill:#000000,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#000000
```
