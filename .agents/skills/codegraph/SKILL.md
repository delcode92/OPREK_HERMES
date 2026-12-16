---
name: codegraph
description: >-
  Understand a codebase with CodeGraph (colbymchenry/codegraph) — a pre-indexed,
  local code knowledge graph in .codegraph/ — via its single explore tool.
  Use whenever exploring unfamiliar code or asked how something works, how X
  reaches Y, where a symbol is defined, who calls it, what it depends on, or
  for an architecture/overview survey. Prefer codegraph_explore over
  grep/glob/read crawling when a .codegraph/ index exists.
---

# CodeGraph — Explore & Understand Code

CodeGraph pre-indexes every symbol, call edge, and dependency in a repo
(local SQLite, auto-syncs on file changes, nothing to re-run). One
`codegraph_explore` call returns the relevant verbatim source grouped by
file, the call paths between symbols (including dynamic-dispatch hops grep
can't follow), and a blast-radius summary — in 1–4 calls, instead of
crawling files by hand.

## Prerequisite check

```bash
codegraph status   # .codegraph/ exists + index stats?
```

- Index present → explore (below). It auto-syncs (~2s debounce after edits).
- No index → offer `codegraph init` (user's decision; indexes in one step).
- No MCP tool in this harness → use CLI equivalent: `codegraph explore "<q>"`
  (same output as `codegraph_explore`). Subagents/harnesses without MCP only
  ever see the CLI — pass them that command.
- Other repo / indexed sub-service in a monorepo → pass `projectPath` to the
  MCP tool. No index at that path → fall back to built-in tools, no error.

## Explore: phrase the query like a question

`codegraph_explore(query, projectPath?)` — plain natural language.
Name files/symbols to pin current line-numbered source; ask one flow at a time.

| Want to understand | Query shape |
|---|---|
| How X works | `"how does X work"` / `"how does X reach Y"` |
| A flow end-to-end | `"how does a request reach the database"` — returns the call path |
| Where symbol S lives + its source | name S: `"who calls \`toValidURL\`?"` → S's source + every use site, each with enclosing function |
| An area / architecture survey | `"how is <area> structured"` naming the main file/symbol |
| Blast radius of S | name S — blast-radius section lists callers/dependents + related tests |

Output: verbatim source (treat as already read), call paths between the
queried symbols, relationship map, blast radius. Stop when it answers —
most questions need one call; two to four for wide architecture questions.

## Rules

1. **Answer directly from explore.** It's the pre-built index — a
   grep/read loop repeats work it already did. Don't delegate exploration to
   a file-reading subagent; it bypasses the graph.
2. **Trust the output. Don't re-verify with grep.** Re-read only if output
   looks wrong or a file wasn't shown and you truly need it.
3. **Obey the staleness banner.** After recent edits, output may prepend
   `⚠️` naming a pending file (inside the ~2s sync window) → `Read` that file
   directly for live content. Footer-only pending mentions don't block.
4. **Keep queries surgical.** Replies are dense and stay resident in context.
   Name symbols/files, ask one flow per call; narrow follow-ups beat one
   broad dump.
5. **Structure questions only.** CodeGraph indexes code structure (symbols,
   calls, imports, inheritance, routes) — not prose. For literal strings,
   config, docs, or gitignored/vendored trees, use grep/read.

## CLI reference

`codegraph_explore` (MCP) == `codegraph explore` (CLI) — prefer explore
above. Reach for these only when explore doesn't answer, or for lifecycle
tasks. `codegraph help [command]` shows any command's help.

**Explore / understand:**

```bash
codegraph explore <query>        # Relevant symbols' source + call paths in one shot
                                 #   (same output as the codegraph_explore MCP tool)
codegraph context <task>         # Relevant symbols, relationships and code for a task
                                 #   (--format markdown|json)
codegraph query <search>         # Search symbols (--kind, --limit, --json)
codegraph node <symbol|file>     # One symbol's source + callers, or read a file with
                                 #   line numbers (same output as codegraph_node)
codegraph files                  # Show file structure (--format tree|flat|grouped|package,
                                 #   --tests/--no-tests, --filter, --max-depth, --json)
codegraph callers <symbol>       # Find what calls a function/method (--limit, --json)
codegraph callees <symbol>       # Find what a function/method calls (--limit, --json)
codegraph impact <symbol>        # Analyze what code is affected by changing a symbol
                                 #   (--depth, --json)
codegraph implementations <symbol> # List types that implement or extend a type (--depth, --json)
codegraph affected [files...]    # Find test files affected by changes
codegraph cycles [path]          # List circular imports between files (--json); exits 1 when there are any
codegraph status [path]          # Show statistics (--json, --strict)
```

**Index lifecycle:**

```bash
codegraph init [path]            # Initialize a project + build its graph (one step;
                                 #   --local-only keeps .codegraph/ out of git)
codegraph uninit [path]          # Remove CodeGraph from a project (--force to skip prompt)
codegraph index [path]           # Rebuild the full index from scratch (--quiet;
                                 #   --force to allow a home folder or drive root)
codegraph sync [path]            # Incremental update
codegraph unlock [path]          # Remove a stale lock file that's blocking indexing
codegraph daemon                 # Manage background daemons — pick one to stop (alias: daemons)
```

**Install / meta:**

```bash
codegraph                        # Run interactive installer
codegraph install                # Run installer (explicit)
codegraph uninstall              # Remove CodeGraph from your agents AND the CLI
                                 #   (--keep-cli for configs only)
codegraph upgrade [version]      # Update to the latest release (--check, --force)
codegraph version                # Print the installed version (also -v, --version)
codegraph telemetry [on|off]     # Show or change anonymous usage telemetry
codegraph help [command]         # Show help, optionally for one command
```

Docs: https://github.com/colbymchenry/codegraph
