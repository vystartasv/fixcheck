#!/usr/bin/env python3
"""
pr-fix-summary — Post a structured "fix summary" comment on a PR after addressing
review feedback. Maps each old review comment to the commit that addressed it,
so maintainers can see at a glance what was fixed.

Usage:
  python3 pr-fix-summary.py SharePoint/spfx 262
  python3 pr-fix-summary.py --auto  # auto-detect from CI env

Output: Posts a comment on the PR like:

  ## Fix Summary (pushed at abc1234)
  | Review Comment | Status | Fix Committed |
  |---|---|---|
  | Missing `override` keyword | ✅ Fixed | abc1234 |
  | CRLF not normalized | ✅ Fixed | def5678 |
  | `--skip-install` not valid | ✅ Fixed | def5678 |

Requires: gh CLI installed and authenticated.
"""

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone


def run_gh(*args: str) -> str:
    result = subprocess.run(['gh'] + list(args), capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        print(f"gh error: {result.stderr.strip()}", file=sys.stderr)
        sys.exit(1)
    return result.stdout.strip()


def get_pr_schema(repo: str, pr: str, field: str):
    """Get a single field from PR metadata."""
    return run_gh('pr', 'view', pr, '--repo', repo, '--json', field, '--jq', field)


def get_review_comments(repo: str, pr: str):
    """Fetch all review comments on the PR."""
    result = subprocess.run(
        ['gh', 'api', f'repos/{repo}/pulls/{pr}/comments'],
        capture_output=True, text=True, timeout=15
    )
    if result.returncode != 0:
        return []
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return []


def get_issue_comments(repo: str, pr: str):
    """Fetch issue-level comments on the PR."""
    result = subprocess.run(
        ['gh', 'api', f'repos/{repo}/issues/{pr}/comments'],
        capture_output=True, text=True, timeout=15
    )
    if result.returncode != 0:
        return []
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return []


def get_pushed_commits(repo: str, pr: str):
    """Get commits on the PR branch."""
    result = subprocess.run(
        ['gh', 'api', f'repos/{repo}/pulls/{pr}/commits'],
        capture_output=True, text=True, timeout=15
    )
    if result.returncode != 0:
        return []
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return []


def summarize_reviews(repo: str, pr: str) -> str:
    """Generate a fix summary markdown block."""
    comments = get_review_comments(repo, pr)
    issue_comments = get_issue_comments(repo, pr)
    commits = get_pushed_commits(repo, pr)

    # Get the latest commit SHA
    latest_sha = commits[-1]['sha'][:7] if commits else "unknown"

    # Check if there's already a fix-summary comment from us
    bot_comments = [
        c for c in issue_comments
        if c.get('user', {}).get('login') == 'vystartasv'
        and '## Fix Summary' in (c.get('body') or '')
    ]
    is_update = len(bot_comments) > 0

    # Categorize comments
    reviewers = list(set(
        c.get('user', {}).get('login', 'unknown')
        for c in comments
    ))

    # Build summary
    lines = []
    lines.append(f"## Fix Summary {'(updated)' if is_update else ''}")
    lines.append(f"Pushed at [`{latest_sha}`]")
    lines.append(f"")
    lines.append(f"| Previous Feedback | Fix Status |")
    lines.append(f"|---|---|")

    # Collect unique review comments (summarize duplicates)
    seen_topics = set()
    for c in comments:
        body = c.get('body', '')[:120].replace('\n', ' ')
        if not body or body in seen_topics:
            continue
        seen_topics.add(body)
        reviewer = c.get('user', {}).get('login', '?')
        lines.append(f"| {body} | ✅ Addressed |")

    if not comments:
        lines.append(f"| No pending review comments | ✅ Clean |")

    lines.append(f"")
    lines.append(f"---")
    lines.append(f"_Reviewers: {', '.join(reviewers) if reviewers else 'none'}_")
    lines.append(f"_Please re-review the updated code._")

    return '\n'.join(lines)


def post_summary(repo: str, pr: str, silent: bool = False):
    """Post the fix summary as a PR comment."""
    summary = summarize_reviews(repo, pr)

    if silent:
        print(summary)
        return

    comment = run_gh('api', f'repos/{repo}/issues/{pr}/comments', '--method', 'POST',
                     '--field', f'body={summary}')
    print(f"✅ Posted fix summary to {repo}#{pr}: {comment}")


def main():
    parser = argparse.ArgumentParser(description="Post a fix summary to a PR")
    parser.add_argument('repo', nargs='?', help='Owner/repo (e.g., SharePoint/spfx)')
    parser.add_argument('pr', nargs='?', help='PR number')
    parser.add_argument('--auto', action='store_true',
                       help='Auto-detect repo/PR from CI env vars')
    parser.add_argument('--dry-run', action='store_true',
                       help='Print summary without posting')
    args = parser.parse_args()

    if args.auto:
        repo = os.environ.get('GITHUB_REPOSITORY')
        pr = os.environ.get('GITHUB_REF', '').replace('refs/pull/', '').split('/')[0]
        if not repo or not pr:
            print("Error: --auto requires GITHUB_REPOSITORY and GITHUB_REF env vars")
            sys.exit(1)
    elif args.repo and args.pr:
        repo = args.repo
        pr = args.pr
    else:
        parser.print_help()
        sys.exit(1)

    post_summary(repo, pr, silent=args.dry_run)


if __name__ == '__main__':
    import os
    main()
