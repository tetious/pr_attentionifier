from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT / "src"))

from config import get_settings  # noqa: E402
from nodes import (  # noqa: E402
    github_fetch_checks,
    github_get_blame_ownership,
    github_list_open_prs,
    slack_send,
)


def _print_json(payload: object) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def _resolve_repo_slug(arg_slug: Optional[str]) -> str:
    settings = get_settings()
    repo_slug = arg_slug or (settings.github_repo_slugs[0] if settings.github_repo_slugs else None)
    if not repo_slug:
        raise SystemExit("No repo slug provided. Use --repo or set github_repo_slugs.")
    return repo_slug


def main() -> None:
    parser = argparse.ArgumentParser(description="Tool harness for GitHub/Slack integrations")
    parser.add_argument("--repo", dest="repo_slug", help="GitHub repo slug (owner/repo)")
    parser.add_argument("--slack", action="store_true", help="Send a test Slack message")
    parser.add_argument("--checks", action="store_true", help="Fetch checks for first open PR")
    parser.add_argument("--ownership", action="store_true", help="Check ownership for first open PR")
    parser.add_argument("--list", action="store_true", help="List open PRs")
    parser.add_argument(
        "--dump-config",
        action="store_true",
        help="Dump config.github_repo_slugs",
    )
    args = parser.parse_args()

    if args.dump_config:
        settings = get_settings()
        _print_json({"github_repo_slugs": settings.github_repo_slugs})
        return

    repo_slug = _resolve_repo_slug(args.repo_slug)

    if args.list:
        prs = github_list_open_prs(repo_slug=repo_slug)
        _print_json([pr.model_dump() for pr in prs])
        return

    prs = github_list_open_prs(repo_slug=repo_slug)
    if not prs:
        raise SystemExit("No open PRs found.")

    pr = prs[0]

    if args.checks:
        checks = github_fetch_checks(pr)
        _print_json({"pr_id": pr.pr_id, "checks": checks})

    if args.ownership:
        owns = github_get_blame_ownership(pr)
        _print_json({"pr_id": pr.pr_id, "ownership_match": owns})

    if args.slack:
        settings = get_settings()
        channel = settings.slack_default_alert_channel
        response = slack_send(f"Tool harness test for PR {pr.pr_id}", channel)
        _print_json({"ok": response.ok, "detail": response.detail})

    if not any([args.checks, args.ownership, args.slack, args.list]):
        _print_json({"message": "No action specified. Use --list, --checks, --ownership, or --slack."})


if __name__ == "__main__":
    main()
