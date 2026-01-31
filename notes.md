PR attentionifier

# Overview

I want to build a system that helps me keep track of PRs that need my review or attention.

Two graphs:

## Open PRs graph

1. scans all open PRs once every x
2. Runs each PR through several checks to determine if it needs my attention:
    - is it architecturally significant? (tricky, but we can start with shared libs and core services)
        - if so, + significance score
    - has code I wrote changed? (git blame)
        - if so, + significance score
    - does it meet quality metrics (tests, linting, etc)?
        - if so, + significance score
    - has it been code reviewed yet?
        - if not, + significance score
        - if so, and review was high-quality, - significance score 
    - is it stale?
        - if so, + significance score
3. Notifies me of PRs that need my attention, once a day, based on a threshold significance score

Significance score thresholds and weights can be tuned over time based on feedback.

## Merged PRs graph

1. scans merged PRs for a rolling period (within the last 14 days, initially) once a day
2. Runs each PR through several checks:
    - was code review done?
        - if so, was the review high-quality?
    - was code-ql run?
3. Notifies me of any issues found, and shares review quality metrics
4. Do not reprocess PRs that have already been reported on.

# Implementation plan

## Graph A: Open PRs attention

Orchestrator (Open PRs)
- Fetches the open PR list once per run.
- Spawns per-PR scoring in parallel (map/reduce style).
- Aggregates scored results and produces a single notification payload.

Per-PR scoring (parallel)
- Enrich PR (files, labels, checks, reviews).
- Compute significance and quality signals.
- Return a compact score summary and routing hints.

Notification batching
- Batch all “notify now” items into a single message per run.
- Batch “daily digest” items into a single message per run.
- Each run sends at most one DM per run.

## Graph B: Merged PRs audit

Orchestrator (Merged PRs)
- Fetches merged PR list for the rolling window once per run.
- Filters out already-reported PRs.
- Spawns per-PR audit scoring in parallel.
- Aggregates audit results and produces a single notification payload.

Per-PR audit (parallel)
- Fetch reviews and checks (including CodeQL status).
- Compute review quality and compliance signals.
- Return a compact audit summary.

Notification batching
- Batch all findings into a single message per run.
- Each run sends at most one DM per run.

## CLI entrypoints (evals/testing)

- `--repo owner/name --pr 123` runs a single PR.
- The graph is chosen automatically based on PR state (open vs merged).
- Keep a single CLI entrypoint so tests/evals can invoke one graph per run.

# LangGraph plan

State (per PR)
- pr_id, repo, url, author, updated_at
- files_touched, labels, reviewers
- checks_status (tests/lint/codeql), review_status, stale_days
- ownership_match (via git blame; no CODEOWNERS)
- review_quality_score (per reviewer)
- pr_description_score
- significance_score (0-100)
- attention_reason, notify_channel
- retries, last_error

Tools
- GitHub API (list PRs, files, checks, reviews)
- Slack API (send DM / digest)

Nodes
1) Orchestrator: fetch PR list, fan-out, gather results
2) Enrich PR (files, labels, checks, reviews)
3) Score significance (rule-based; optional LLM classifier)
4) Decide routing (branch)
5) Batch notifications (single DM per run)
6) Send notification (tool)
7) Verify notification (tool response or log)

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
