---
name: arxiv
description: "Search arXiv papers by keyword, author, category, or ID."
version: 1.0.0
---

# arXiv Research

Search arXiv via its free REST API. No key needed.

## Quick Reference

| Action | Command |
|---|---|
| Search papers | `curl "https://export.arxiv.org/api/query?search_query=all:QUERY&max_results=5"` |
| Get by ID | `curl "https://export.arxiv.org/api/query?id_list=2402.03300"` |
| Read abstract | `web_extract` the abs page URL |

## Procedure

1. Build query: `all:term+AND+all:term2`.
2. Fetch via terminal curl or web_extract.
3. Summarize title/authors/date/abstract; link https://arxiv.org/abs/ID.
