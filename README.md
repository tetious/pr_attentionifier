# PR Attentionifier

## What this repo contains

This project is a LangGraph-based PR quality scorer and notifier. The walkthrough narrative lives in [script.md](script.md). The executable entrypoint is [src/pr_attentionifier.py](src/pr_attentionifier.py), and the golden-set evaluation harness is [tests/eval_harness.py](tests/eval_harness.py).

## Prerequisites

- Python 3.11+
- uv (used for dependency management and running scripts)
- GitHub CLI authenticated (`gh auth login`)

## Setup

1. Install dependencies:

```
uv sync
```

2. Create an environment file:

```
cp .env.sample .env
```

3. Update the values in [.env.sample](.env.sample) (copied to .env):

- `OPENAI_API_KEY` and `OPENAI_MODEL` for the LLM judge
- `GITHUB_REPO_SLUGS` to set default repos (comma-separated or JSON list)
- `SLACK_WEBHOOK_URL` and default channels to enable Slack notifications
- `LANGSMITH_*` if you want tracing

## Running the PR Attentionifier

The CLI lives in [src/pr_attentionifier.py](src/pr_attentionifier.py) and supports three modes: `open`, `merged`, and `mermaid`.

### Run the open PRs orchestrator

```
uv run python src/pr_attentionifier.py open --repo owner/repo
```

If `--repo` is omitted, the value from `GITHUB_REPO_SLUGS` is used.

### Run the merged PRs orchestrator

```
uv run python src/pr_attentionifier.py merged --repo owner/repo
```

### Evaluate a single PR

```
uv run python src/pr_attentionifier.py open --repo owner/repo --pr 123
```

### Print the per-PR graph as Mermaid

```
uv run python src/pr_attentionifier.py mermaid
```

## Running the golden-set evaluation harness

The eval harness is in [tests/eval_harness.py](tests/eval_harness.py). It runs each case in [golden.json](golden.json) and writes a results file under [eval_results](eval_results).

### Run the golden set

```
uv run python tests/eval_harness.py --golden golden.json --owner owner
```

### Filter to specific PRs

```
uv run python tests/eval_harness.py --pr 123,456
```

### Recompute scores for an existing run

```
uv run python tests/eval_harness.py --recompute --in eval_results/eval_results.json
```

## Notes

- Slack sends are mocked if `SLACK_WEBHOOK_URL` is not set.
- The LLM judge is skipped if `OPENAI_API_KEY` is missing.
