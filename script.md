# Video Walkthrough Script (3–5 minutes)

Hi everyone—this is my walkthrough for the Graphs assignment: **Automate a Department Back Office Task with Graphs**.

## 1) The Workflow I Automated

I built a PR quality scoring tool that helps me (and other engineers) find PRs that need their attention, which they might have missed. I'm calling it PR Attentionifier. 

There are **two graphs**:

1. **Open PRs graph** – scans open PRs and identifies what needs my attention now versus what can go in a daily digest.
2. **Merged PRs graph** – audits recently merged PRs for review and description quality,  as well as CodeQL compliance and reports any issues.

This mirrors real operational pain: lots of PRs, inconsistent quality, and a need for consistent, auditable metrics and attention.

## 2) Graph Structure at a High Level

The per‑PR graph has **distinct steps**, each mapped to a node:

1. **Route by PR state** – decide whether the PR is open or merged.
2. **Enrich checks** – fetch test and check statuses from GitHub.
3. **Enrich open metadata** – compute ownership match, significance score, and staleness for open PRs.
4. **Enrich quality** – score review quality and description quality, with an optional LLM judge as a second pass.
5. **Decision / Routing** – branch into notify‑now, add‑to‑digest, or retry checks.
6. **Notify** – send a Slack message for either urgent alerts or digest entries.
7. **Verify** – confirm the notification was sent; if not, add a failure reason.

On top of that, there are two **orchestrator graphs**:

- **Open PRs orchestrator**: fetches open PRs, fans out scoring in parallel, aggregates results, and sends a single Slack batch message.
- **Merged PRs orchestrator**: fetches merged PRs in a rolling window, skips already‑reported PRs, fans out scoring, sends one Slack batch, and records the reported IDs.

## 3) State Design

The state tracks everything needed to make repeatable decisions:

- PR identifiers, repo, URL, author, and timestamps
- Files touched, diffs, and reviewers, including a bot flag for copilot and similar
- Checks status, review data, and description text
- Scored signals: significance, review score, description score, and staleness
- Attention reasons, retries, and last error

Because state is explicit, the graph can loop safely, avoid duplicate work, and produce auditable reasoning.

## 4) Branching and Looping

There are **clear branch rules**:

- If checks are missing and retries remain, route to a **retry** node.
- If review quality is low or description quality is low, **notify now**.
- If a high‑significance PR has failing checks, **notify now**.
- Otherwise, **add to digest**.

## 5) Tools Used

The system uses multiple tools:

- **GitHub API (via gh CLI)** to list PRs, fetch files, reviews, comments, commits, and checks.
- **Slack webhook** to send DMs. Note that this bit is vibed but untested.
- An **optional LLM judge** that scores review and description quality if an API key is present.

Every tool call returns structured data that is stored in state and used in routing decisions.

## 6) Final Verification

After sending a Slack message, the graph runs a **verification node**. If the Slack call failed, it appends a failure reason. This prevents the system from claiming success without confirmation.

## 7) Evaluation Strategy and Golden Set

I implemented the golden set requirement with **golden.json** and an evaluation harness. Each case specifies a repo and PR number plus expected ranges for review score and description score, along with required or forbidden reasons.

The harness runs each case through the graph, compares actual scores and reasons to expected values, and produces a summary report. This checks real graph behavior: focusing primarily on the LLM judge. 

Here is an example eval run.

## 8) Why This Design

The graph is explicit, testable, and robust to missing checks, while still capturing the complexity of real PR workflows. The split between open and merged PRs makes it easy to tune notifications separately for day‑to‑day attention versus audit follow‑ups.

I intended to experiment with comparing a mini expert system with some simple scoring rules with an LLM judge, but ultimately ran out of time. Bits of that remain in the codebase.
## Closing

That’s the system: two orchestrators that fan out into a single scoring graph with that branches based on PR status, maintains clear state, reliable tool calls, and is verified with a golden‑set eval harness. Thanks for watching.
