# fixcheck

Score any GitHub repo's open issues by how fixable they are. Then predict how much "energy" a PR will take to merge.

## Tools

| Tool | What | Use |
|------|------|-----|
| **`fixcheck.py`** | Score issues by fixability | `python3 fixcheck.py pnp/cli-microsoft365 --json` |
| **`fixcheck-review.py`** | Pre-submit PR review gate | `python3 fixcheck-review.py --git-base main --tsc` |
| **`action.yml`** | GitHub Action for PR energy scoring | Add to `.github/workflows/` |

## Quick start

```bash
# Score issues
python3 fixcheck.py NousResearch/hermes-agent --limit 10

# Review a PR before pushing
python3 fixcheck-review.py --git-base main --git-head my-branch --tsc
```

## Pre-submit review (energy model)

Run before every push to catch issues Copilot would flag:

```bash
python3 fixcheck-review.py --git-base main

# Output:
# 📊 Reviewing 4 files (85 lines changed)
# ENERGY SCORE: 3/20
# 🟢 LOW ENERGY — Should merge smoothly. Good to push.
```

Scoring factors:
- **Diff size** — >50 lines adds energy, >300 adds major energy
- **Test coverage** — missing tests add +2 per untested file
- **Scope creep** — touching >3 directories adds energy
- **Config changes** — package.json/config changes flagged
- **TypeScript compilation** — errors caught pre-push

## GitHub Action

Add to `.github/workflows/pr-review.yml`:

```yaml
name: PR Energy Check
on: pull_request
jobs:
  review:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: FixCheck Review
        uses: vystartasv/fixcheck@main
        with:
          github-token: ${{ secrets.GITHUB_TOKEN }}
```

## JSON output (merge probability)

```bash
python3 fixcheck.py pnp/pnpjs --json
```

Returns:
```json
[
  {
    "number": 7397,
    "title": "JSON output corrupts string values containing newlines",
    "score": 8,
    "labels": ["bug", "help wanted"],
    "merge_probability": 92
  }
]
```

## Install

```bash
pip install git+https://github.com/vystartasv/fixcheck.git
# or download individual scripts
curl -O https://raw.githubusercontent.com/vystartasv/fixcheck/main/fixcheck.py
curl -O https://raw.githubusercontent.com/vystartasv/fixcheck/main/fixcheck-review.py
```

Requirements: Python 3.9+ (stdlib only). Set `GITHUB_TOKEN` for 5000 req/hr.
