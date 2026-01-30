PR attentionifier

# Overview

1. scans all open PRs once every x
2. Runs each PR through several checks (more can be added later):
    - is it architecturally significant? (tricky, but we can start with shared libs and core services)
    - has code you wrote changed? (git blame)
    - does it meet quality metrics (tests, linting, etc)?
    - has it been code reviewed?
    - is it stale?
    - if merged, was code review and code-ql run?
3. Notifies you of PRs that need your attention based on the checks (either daily for certain types of PRs, or immediately for others)

# LangGraph plan

State (per PR)
- pr_id, repo, url, author, updated_at
- files_touched, labels, reviewers
- checks_status (tests/lint/codeql), review_status
- ownership_match (via git blame; no CODEOWNERS)
- significance_score (0-100), stale_days
- attention_reason, notify_channel
- retries, last_error

Tools
- GitHub API (list PRs, files, checks, reviews)
- Slack or email API (send alert / digest)

Nodes
1) Fetch PRs (tool: GitHub)
2) Enrich PR (files, labels, checks, reviews)
3) Score significance (rule-based; optional LLM classifier)
4) Decide routing (branch)
5) Notify now or add to digest (tool)
6) Verify notification (tool response or log)

Branching examples
- if significance_score >= 80 AND checks failing -> notify now
- else if stale_days >= 7 -> notify now (nudge)
- else -> add to daily digest

Loop example
- if checks_status missing, retry fetch up to 2 times with backoff
- or if significance_score uncertain (low confidence), loop to ask for more signals (labels, file paths)

Final verification
- confirm notification sent OR digest updated; mark PR done only after verification

Golden set (10-20 items)
- store PR snapshots (metadata JSON)
- expected route: notify now vs digest
- expected tool usage: checks API called, notify called
- pass/fail evaluation per PR

Review-quality signals (rubber stamp detection)
- very short approval body (<20 chars) or emoji-only
- approval before checks pass
- approval within minutes of last push on large diffs
- large diff + single short approval + no follow-up comments
- reviewer not in blame ownership of touched files

Review-quality score (0-100)
- start 100, subtract per signal; <60 => rubber stamp
- exception: tiny PR (<=5 files, <=50 LOC) treated as OK

PR description quality signals
- missing or very short body (<100 chars)
- no summary section (or first paragraph missing intent)
- no testing notes (missing "Tests" / "How tested" section)
- no issue link or ticket reference (if repo expects one)
- large diff without any rationale or risk notes

PR description score (0-100)
- start 100, subtract per signal; <70 => low-quality description
- exception: tiny PR (<=5 files, <=50 LOC) treated as OK




