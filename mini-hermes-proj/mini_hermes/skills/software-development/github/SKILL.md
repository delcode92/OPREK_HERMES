---
name: github
description: "GitHub workflow via gh CLI: issues, PRs, CI status."
version: 1.0.0
---

# GitHub

Use the `gh` CLI through the terminal tool. Check `gh auth status` first.

## Quick Reference

| Action | Command |
|---|---|
| Repo info | `gh repo view` |
| Issues | `gh issue list` |
| PRs | `gh pr list` / `gh pr view N` |
| CI status | `gh pr checks N` |
| Search | `gh search issues "query"` |

## Procedure

1. Confirm auth + repo with `gh repo view`.
2. Read before writing: view issue/PR fully first.
3. Show diff (`gh pr diff`) before commenting or merging.
