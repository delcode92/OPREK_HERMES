# Plan: compact-mini-hermes

Purpose: smallest CLI Hermes. Main features only. No over-engineering.
Verified against real codebase via CodeGraph (2026-12-17) — see §9 map.

## 0. Goal / non-goals

Goal: one Python package, runnable:

```bash
pip install -e .
mini-hermes chat "fix bug in main.py"     # CLI, direct in-process
mini-hermes gateway                        # Telegram long-poll daemon
mini-hermes resume <session-id>            # continue saved session
mini-hermes search "keyword"               # FTS5 session search
```

Stack: Python 3.11+ stdlib + `openai` + `python-telegram-bot`. Nothing else.
Optional: `textual` only for TUI (`pip install mini-hermes[tui]`, lazy import).
State: `~/.mini-hermes/` (`config.yaml`, `.env`, `mini.db`, `logs/mini.log`).

Cut (explicit non-goals v1):

- No desktop/dashboard/ACP/WhatsApp/Discord/Slack. Telegram only.
- TUI (§3.10, added after v1): Textual full-screen, in-process. No Ink/React
  separate app, no gateway RPC (real Hermes TUI shape deliberately not copied).
- No MCP, subagents/delegate, cron, kanban, browser, vision, TTS, image gen.
- No credential pool rotation, OAuth (nous/codex/xai/qwen), plugin marketplace,
  tool deferral/search tiers, relay/lease/facade mixins.
- No `GatewayAgent` RPC proxy (real Hermes CLI→gateway). Mini CLI runs agent
  in-process; gateway daemon exists only to serve Telegram. Simpler, one writer
  per entrypoint still holds (CLI direct vs gateway daemon never share at once
  in practice; SQLite WAL covers brief overlap).
- Providers v1: `openrouter`, `openai`, `anthropic`, `custom` (any
  OpenAI-compatible). `api_mode`: `chat_completions` only v1;
  `anthropic_messages` = phase-2 stretch, not MVP.

## 1. Target layout (flat, ~12 files)

```text
mini_hermes/
  __init__.py
  cli.py            # argparse: chat / gateway / resume / search / config
  config.py         # load yaml+env, dataclass Config, fail-loud validation
  runtime_provider.py
  prompt_builder.py
  agent.py          # Agent dataclass + run_conversation loop (the loop)
  tools.py          # registry dict + built-in tool handlers
  compressor.py     # should_compress + compress (middle summarize)
  store.py          # sqlite WAL schema + FTS5 + session/message CRUD+search
  skills.py         # scan skills/, parse frontmatter, list/view
  gateway.py        # Gateway core: session_key -> Agent loop -> adapter.send
  tui.py            # Textual app (§3.10), lazy-imported by `mini-hermes tui`
  log.py            # logging to console + ~/.mini-hermes/logs/mini.log
  plugins/
    __init__.py     # BUILTIN_PLUGINS = [telegram]; register_all(ctx)
    telegram/
      plugin.yaml   # name/kind/requires_env (mirror real telegram plugin.yaml)
      adapter.py    # TelegramAdapter(BaseAdapter): connect/send/handle_update
  skills/
    research/arxiv/SKILL.md
    software-development/systematic-debugging/SKILL.md
    software-development/github/SKILL.md     # 3 built-in skills enough v1
tests/
  test_runtime_provider.py  test_store_fts5.py  test_loop_tools.py
  test_prompt_cache.py      test_compressor.py  test_skills.py  test_telegram.py
```

Rule: one file per feature. No mixins. No `turn_*.py` split until a file
passes ~800 lines (real Hermes split only after `run_agent.py` ballooned).

## 2. Architecture

```text
CLI chat ──────────────┐
                       ├─► Agent.run_conversation(user_msg)
Telegram adapter ──────┘        │
  (gateway.py)                  ├─► PromptBuilder (stable/context/volatile, cached)
                                ├─► Compressor (preflight >50%)
                                ├─► RuntimeProvider → openai client (chat_completions)
                                ├─► Tools registry (call → JSON result)
                                └─► Store (sessions/messages + FTS5, WAL)
Settings: config.yaml + .env → RuntimeProvider + PromptBuilder + Gateway
Skills:   skills/*/SKILL.md → index in prompt; skill_view tool loads body
Plugin:   plugins/telegram registers adapter into Gateway at startup (hardcoded list)
```

## 3. Feature specs (mini version of each real subsystem)

### 3.1 Agent loop — `agent.py`, single function

Real: `AIAgent.run_conversation` inherited from `agent/turn_facade.py:42`
(lease wrapper) → `agent/conversation_loop.py:1811 run_conversation()` →
`_run_conversation_turn():1650`; branch at `:1791`
`run_tool_round if tool_calls else finish_text_response`.

Mini: one class, no facade/lease/relay:

```python
@dataclass
class Agent:
    config; runtime; store; session_id; history: list[dict]
    system_prompt: str  # built once, see 3.3

def run_conversation(agent, user_msg) -> dict:
    while budget.allows():
        maybe_compress(agent)                      # 3.6, preflight
        resp = client.chat.completions.create(     # interruptible: KeyboardInterrupt
            model=..., messages=build_messages(agent), tools=tool_schemas())
        # messages = [system(frozen)] + history + ephemeral(user msg role layers)
        if not resp.choices[0].message.tool_calls:
            save_turn(); return {"final_response": text, ...}
        history.append(assistant_tool_call_msg)
        for call in tool_calls:                    # sequential ok v1 (parallel = stretch)
            result = dispatch(call.name, call.args)
            history.append(tool_result_msg(call.id, result))
        # loop back — history now carries observations
```

- Turn = user msg → final answer, may span many API calls (same def as real).
- Budget: `max_turns` config (default 30 API calls), then stop + summarize.
- Errors: retry 429/5xx ×3 backoff; 401/404/400 fail loud with cause + fix hint
  (lesson: Ollama 404 incident — name actual endpoint in error).
- Log per API attempt (port mini version of our `Provider request` line):
  `model provider api_mode endpoint(masked host) call#` → tail-able log file.

### 3.2 Built-in tools — `tools.py`

Real: self-registering tools, `tools/registry.py:778 register(...)`,
`tools/toolsets.py:33 _HERMES_CORE_TOOLS` (~46 names), toolsets+MCP+deferral.

Mini: plain dict, register at import, schema+handler colocated, handler
returns JSON string. Ship 10 only:

| Tool | Behavior | Real source analog |
|---|---|---|
| `terminal` | subprocess run, timeout 120s, cwd=sandbox dir | `tools/terminal_tool.py` |
| `read_file` / `write_file` / `patch` | path-checked under cwd, patch = exact-string replace | `tools/file_operations*.py` |
| `search_files` | grep via stdlib walk+regex (no ripgrep dep) | `file_operations_search.py` |
| `web_search` / `web_extract` | httpx-free: `urllib` + ddg html / readability-lite strip tags | `tools/web_tools.py` (v1 lite) |
| `todo_list` | in-memory list in session state | core `todo_list` |
| `skills_list` / `skill_view` | see 3.7 | `tools/skills_tool.py:429,757` |
| `session_search` | FTS5 query → hits with context window | `persistence/.../search.py:65` |

Safety v1 (keep, cheap): deny write outside workspace root, deny
`~/.ssh`, `~/.mini-hermes/.env`; terminal danger list = warn-only log line
v1, approval prompt = stretch. No approval gateway complexity.

### 3.3 Prompt builder + caching — `prompt_builder.py`

Real: `agent/system_prompt.py:774 build_system_prompt_parts()` → 3 tiers
stable/context/volatile, built once/session, persisted
(`_restore_or_build_system_prompt`, `conversation_loop.py:812`), replayed
byte-identical; ephemeral layers injected per-call, never into cached prompt.

Mini — copy exactly this shape, smaller content:

```text
stable   = identity ("You are Mini Hermes...") + tool-use guidance + coding brief
context  = config system_message + AGENTS.md/MUSE.md in cwd if present (capped)
volatile = skills index (name+desc, 3.7) + timestamp + cwd/host hints
system_prompt = "\n\n".join(stable+context+volatile)   # built ONCE per session
```

- Store in `sessions.system_prompt`; on resume load verbatim, never rebuild.
  This is the whole cache strategy for `chat_completions` (provider prefix
  cache hits on stable prefix). No cache_control markers v1; Anthropic
  markers only if/when `anthropic_messages` lands (phase 2).
- Per-call ephemeral (budget warning at >80% turns, context-pressure note)
  goes as extra `system` message *after* cached prompt in the request list,
  never merged into stored prompt.

### 3.4 Runtime provider — `runtime_provider.py`

Real: `hermes_cli/runtime_provider.py:1358 resolve_runtime_provider()` —
9-rung ladder (`_ladder_rungs`), 321 callers; returns
`{provider, api_mode, base_url, api_key, source}` resolved at use-time
("runtime" = live bundle, vs static config string).

Mini ladder — 4 rungs, same precedence idea (config > env, so stale shell
export can't override saved config):

```text
1. explicit args (--provider/--api-key/--base-url on CLI, or gateway per-chat)
2. config.yaml  model.provider / model.default / providers.<name>.{base_url,api_key_env}
3. env          MINI_PROVIDER, <PROVIDER>_API_KEY (host-gated, see below)
4. default      openrouter
```

Built-in provider table (data, not code branches):

```python
PROVIDERS = {
  "openrouter": {"base_url": "https://openrouter.ai/api/v1", "env": "OPENROUTER_API_KEY", "api_mode": "chat_completions"},
  "openai":     {"base_url": "https://api.openai.com/v1",    "env": "OPENAI_API_KEY",     "api_mode": "chat_completions"},
  "anthropic":  {"base_url": "https://api.anthropic.com/v1", "env": "ANTHROPIC_API_KEY",  "api_mode": "chat_completions"},  # via compat endpoint v1
  "custom":     {"base_url": config only,                    "env": config api_key_env,  "api_mode": "chat_completions"},
}
```

Hard rules (learned from real bugs, keep even in mini):

- Explicit path needs **key AND base_url pattern that matches provider host**;
  if only one given → fail loud, naming what's missing. (Real bug:
  `--base-url` without `--api-key` silently routed to Ollama default.)
- Host-gate env keys: key for provider X only sent to X's host; `custom`
  localhost endpoint never receives cloud keys.
- Missing key → error: `no API key for provider 'openrouter' — set OPENROUTER_API_KEY`.
- Return source tag (`explicit|config|env|default`) for the log line.

### 3.5 Gateway + Telegram plugin — `gateway.py`, `plugins/telegram/`

Real: `GatewayRunner` daemon single-writer; adapters extend
`gateway/platforms/base.py:1759 BasePlatformAdapter`
(`connect:2512`, `send:2522`, `handle_message:3784`); Telegram is already a
plugin: `plugins/platforms/telegram/adapter.py:412 TelegramAdapter`
(plugin.yaml declares `kind: platform`, `TELEGRAM_BOT_TOKEN`).

Mini:

- `gateway.py`: `BaseAdapter` ABC with just `connect()`, `send(chat_id, text)`,
  `async run()` poll loop. `Gateway` holds adapters dict, routes inbound
  `(platform, chat_id, user_id, text)` → session_key
  `telegram:<chat_id>:<user_id>` → Agent (cached per session_key) →
  `adapter.send(reply)`. Slash cmds v1: `/new` (new session), `/help`.
- `plugins/telegram/`: built-in plugin (hardcoded in `BUILTIN_PLUGINS`, no
  discovery/entry-points). `adapter.py` uses `python-telegram-bot`
  Application long-polling; handler → `gateway.handle_inbound(...)`.
  `plugin.yaml` copied shape from real one (name/label/kind/version/env).
  Markdown: send plain text v1; split replies >4096 chars (real chunking
  lesson, keep minimal splitter). Typing indicator on/off, nothing fancier.
- Allowlist: `TELEGRAM_ALLOWED_USERS` env, empty = deny all (fail loud).

### 3.6 Compression & caching — `compressor.py`

Real: `agent/context_compressor.py:2684` default `threshold_percent=0.50`,
`should_compress():2875`, `compress():4947` — summarize middle, protect
head (first 3) + tail (last 20 by token budget), prune tool bodies, never
split tool call/result pairs, flush memory before losing context.

Mini, same invariants, ~150 lines:

```python
def should_compress(history, context_len):  # token estimate: len(text)//4
    return est_tokens(history) > 0.50 * context_len

def compress(history):  # keep head=first 3 msgs (after system), tail=last 20
    summary = llm_call(SUMMARY_PROMPT + middle)   # same runtime provider
    return head + [user_msg("[Summary of earlier conversation]\n"+summary)] + tail
```

- Preflight: run before each API call in loop (real: turn_preflight).
- Pair-safety: when cutting boundary, walk to next index not inside a
  tool_call/tool_result pair. Orphan = provider 400. Non-negotiable.
- After compress: replace stored history + append summary message to store
  (FTS still indexes originals). Compression = only sanctioned break of
  cached system prompt — system prompt itself never compressed.
- Anti-thrash: if compress fails or saves <10%, disable for session, log.

### 3.7 Session storage SQLite+FTS5 — `store.py`

Real: `persistence/sqlite/` — `state.db`, FTS5 `messages_fts` +
trigram (`persistence/sqlite/_schema.py:285ff`, probe-then-create),
`SQLiteSessionSearch.search_messages()` (`search.py:65`).

Mini schema (single file, WAL, `sqlite3` stdlib):

```sql
CREATE TABLE sessions(
  id TEXT PRIMARY KEY, title TEXT, system_prompt TEXT NOT NULL,
  provider TEXT, model TEXT, source TEXT,          -- 'cli' | 'telegram'
  created_at REAL, updated_at REAL);
CREATE TABLE messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT REFERENCES sessions(id),
  role TEXT, content TEXT, tool_call_id TEXT, tool_name TEXT, ts REAL);
CREATE VIRTUAL TABLE messages_fts USING fts5(
  content, session_id UNINDEXED, role UNINDEXED, tokenize='porter unicode61');
-- triggers after insert/delete/update on messages → fts sync (3 short triggers)
```

API: `new_session()`, `append(session_id, role, content, ...)`,
`history(session_id)`, `search(query, limit)` (sanitize FTS5 query: quote
terms, wrap implicit AND, catch `OperationalError` → plain LIKE fallback),
`set_title()`. Probe FTS5 availability at init (real `_schema.py:285`
pattern); degrade to LIKE search, warn in log. That's it — no contracts
layer, no holders/registries (real `persistence/` over-engineering cut).

### 3.8 Built-in skills — `skills.py` + `skills/`

Real: `skills/<category>/<name>/SKILL.md` frontmatter
(name≤60-char desc/version/platforms), tier-1 index in prompt, `skill_view`
loads body on demand (`tools/skills_tool.py`).

Mini: scan `skills/*/*/SKILL.md`, parse frontmatter with stdlib
(2 keys needed: `name`, `description` — hand-roll tiny parser, no yaml dep
for skills). Index line per skill in volatile prompt:
`- arxiv: Search arXiv papers...`. Tools: `skills_list` (name+desc),
`skill_view(name)` → full body text. No skill_manage, hub, install v1.
Ship 3 generic skills (copy/adapt real ones): arxiv, systematic-debugging,
github-CLI. Writing a skill = add folder + SKILL.md, zero code change.

### 3.9 Built-in plugin contract — `plugins/__init__.py`

Real: `plugins/` + `hermes_cli/plugins_context.py:302 register_tool()`,
platform plugins register adapters. Real complexity (scopes, overrides,
entry points) cut.

Mini contract — plugin = folder with `plugin.yaml` + `register(ctx)`:

```python
class Ctx:  # gateway.py creates one
    def register_adapter(self, name, adapter): ...
    def register_tool(self, name, schema, handler): ...   # telegram v1: none
BUILTIN_PLUGINS = ["telegram"]   # config: plugins.enabled list, default [telegram]
```

Startup: import each enabled built-in, call `register(ctx)`. Unknown name in
config → fail loud. User plugins (drop folder in `~/.mini-hermes/plugins/`)
= stretch goal, same contract, no loader magic beyond `importlib` file load.

### 3.10 TUI — `tui.py` (Textual, added post-v1)

Real: Hermes TUI is a separate Ink/React app (`ui-tui/`) talking RPC to
gateway. Mini: one Textual `App` in-process, same `Agent` object as CLI chat.
No RPC, no second process, no streaming refactor.

```text
┌ mini-hermes · <model> · session <id> · <provider> ─────────────┐
│ you: fix bug in main.py                                        │  RichLog
│ ⚙ terminal: pytest -q                                          │  (scrollable)
│ ⚙ read_file main.py                                            │
│ assistant: Fixed… (3 api calls)                                │
├────────────────────────────────────────────────────────────────┤
│ › [input______________________________________________]        │  Input
│ ready · ctrl-c cancel turn · ctrl-d quit                       │  status
└────────────────────────────────────────────────────────────────┘
```

- Widgets: header `Static`, `RichLog`, `Input`, status `Static`. That's all.
- Turn execution: `run_worker`/`asyncio.to_thread(run_conversation, ...)` —
  UI never blocks. Input disabled while a turn runs.
- Tool visibility: `run_conversation(agent, msg, on_event=cb)` — new optional
  param, default `None` (CLI/gateway unaffected). Emits `("tool", name, args)`
  from the worker thread; TUI marshals via `call_from_thread` → log line.
- Cancel: `agent.cancel_event` (`threading.Event`, cleared each turn),
  checked at top of loop → returns partial "(cancelled by user)".
  Cooperative only (in-flight HTTP call finishes first). Ctrl-C binding sets it.
- Slash cmds in input: `/new`, `/resume <id>` (replay history into log),
  `/sessions`, `/search <q>`, `/help`, `/quit`. Reuse `resume_agent`, `store`.
- Logging: TUI mode drops console handler (would corrupt screen) — file only.
- Entry: `mini-hermes tui [--resume ID]`, global provider flags before it.
  Lazy import: missing textual → fail loud `pip install mini-hermes[tui]`.
- Deferred (§3.10 phase 4, only if asked): token streaming (`stream=True`
  refactor of `_call_provider`), markdown rendering, mouse/selection polish.

## 4. Config (`~/.mini-hermes/config.yaml` + `.env`)

```yaml
model:
  provider: openrouter          # openrouter|openai|anthropic|custom
  default: anthropic/claude-sonnet-4.5
  context_length: 200000        # for compression trigger; omit = provider guess 128k
agent:
  max_turns: 30
  compression_threshold: 0.50
gateway:
  telegram:
    enabled: true               # token/allowlist from .env, never yaml
plugins:
  enabled: [telegram]
```

`.env`: `OPENROUTER_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USERS`.
Fail-loud: bad yaml, unknown provider, missing key, unknown plugin → exit
with cause + remediation line. No silent defaults except the 4 documented
above (real Hermes rule, keep).

## 5. Build order (each step runnable + testable)

| # | Step | Files | Exit test |
|---|---|---|---|
| 1 | Skeleton: config, logging, `chat` stub answering one-shot (no tools) | `cli.py config.py log.py runtime_provider.py` | `mini-hermes chat hi` → real reply; wrong/missing key → clear error |
| 2 | Store: schema, FTS5, append/history/search | `store.py` | unit: save 2 sessions, FTS search finds msg, resume loads history |
| 3 | Prompt builder + freeze-per-session | `prompt_builder.py` | unit: prompt identical across turns/resume; ephemeral not in stored prompt |
| 4 | Tools registry + 6 core tools (terminal/files/search) | `tools.py` | unit: model calls `read_file`, result fed back, loop continues |
| 5 | Full loop: budget, retries, web/todo/skill tools, `session_search` | `agent.py tools.py` | e2e fake-provider test: tool-call round then final answer; max_turns cutoff |
| 6 | Compression | `compressor.py` | unit: >50% triggers, pair not split, summary replaces middle, system prompt untouched |
| 7 | Skills: scan/index/`skill_view` + 3 skills | `skills.py skills/` | unit: index in prompt, view loads body, unknown skill → tool error JSON |
| 8 | Gateway core + Telegram plugin | `gateway.py plugins/telegram/` | mock-adapter test (no network): inbound→agent→send; `/new`; allowlist deny |
| 9 | Polish: logging Provider-request line, README, `search` CLI, resume UI | all | smoke: CLI chat + telegram bot both answer same session ids in store |

| 10 | TUI phases 1–3 (§3.10): Textual skeleton, tool-event lines, slash cmds, cancel flag | `tui.py agent.py cli.py log.py pyproject.toml` | pilot test: fake client, send prompt, reply+tool line in log; existing 7 tests still pass |

MVP = step 5. Steps 6–8 make it Hermes-shaped. Stretch (only if asked):
Anthropic native mode + cache_control, parallel tool calls, approval prompt,
user plugins, cron, TUI streaming (phase 4).

## 6. Tests (stdlib `unittest` + fake provider, no network in CI)

- Fake LLM: scripted responses (text / tool_calls) injected via
  `runtime_provider` seam — loop testable without API key.
- Provider: explicit-beats-config-beats-env; key/host mismatch rejected;
  missing key message names env var.
- Store: FTS5 round-trip, query sanitize (quotes/operators), LIKE fallback.
- Compressor: boundary pair-safety is the critical test.
- Telegram: fake Bot API object recording `send_message` calls; 4096 split.

## 7. Logging

Console INFO + file `~/.mini-hermes/logs/mini.log` (tail-able), one line per
provider attempt (masked host, never key/prompt/tools), CLI/gateway start
anchor lines. Same contract as patched real Hermes `agent.log`.

## 8. Risks / decisions locked

- Provider misroute (base_url without matching key) → fail loud (§3.4). #1 footgun.
- Tool pair split by compression → 400s. Boundary walk (§3.6).
- FTS5 unavailable (old sqlite) → probe + LIKE fallback (§3.7).
- Telegram markdown parse errors → plain text v1 (§3.5).
- Two entrypoints one DB → WAL + short transactions; acceptable v1.
- Worker threads (TUI/gateway) vs main-thread sqlite conn → ProgrammingError.
  Fix shipped: `check_same_thread=False` + lock on every Store method
  (found by TUI pilot test; also protects gateway `to_thread` path).

## 9. Verification vs real codebase (CodeGraph, 2026-12-17)

| Mini feature | Real source (verified) | Mini keeps | Mini cuts |
|---|---|---|---|
| Agent loop | `turn_facade.py:42` → `conversation_loop.py:1811/:1650`, branch `:1791` | while→tool_calls?execute:finish, budget | facade lease, relay scopes, `turn_*` phases |
| Prompt+caching | `system_prompt.py:774 build_system_prompt_parts` (stable/context/volatile) | 3 tiers, build-once+persist+byte-identical replay | plugin sections, soul/variant slots |
| Runtime provider | `runtime_provider.py:1358` 9-rung ladder, 321 callers | precedence, host-gated keys, fail-loud | pool, OAuth ×5, azure/vertex/moa, codex overlay |
| Tools | `tools/registry.py:778 register`, `toolsets.py:33` core ~46 | schema+handler dict, JSON string results | toolsets, MCP, deferral, scopes/override |
| Compression | `context_compressor.py:2684` 0.50 default, `compress:4947` head/tail protect | threshold, middle-summarize, pair-safety | telemetry, prune/micro-compaction, durable locks |
| Storage/FTS5 | `persistence/sqlite/_schema.py:285` probe, `search.py:65 search_messages` | WAL tables + FTS5 + triggers, LIKE fallback | contracts layer, holders, trigram, rebuild machinery |
| Skills | `tools/skills_tool.py:429 skills_list`, `:757 skill_view`; `skills/<cat>/<name>/SKILL.md` | frontmatter index + on-demand body | hub, manage, platform gating |
| Gateway/Telegram | `gateway/platforms/base.py:1759` ABC; `plugins/platforms/telegram/adapter.py:412`, `plugin.yaml` | adapter ABC (3 methods), telegram as built-in plugin | 25 platforms, relay, hot-reload reconcile |
| Plugins | `hermes_cli/plugins_context.py:302 register_tool` | `register(ctx)` + `plugin.yaml`, hardcoded built-ins | discovery, entry-points, scopes, override opt-in |
| CLI | `cli.py:892 HermesCLI` (16 mixins) → GatewayAgent proxy | argparse 4 commands, in-process | TUI mixins, gateway RPC |
| TUI | real: Ink/React `ui-tui/` RPC app | Textual in-process app, same Agent, `on_event` cb, cancel Event (§3.10) | separate JS process, RPC, streaming (deferred) |

Plan self-check: every row above traced by CodeGraph this session
(`codegraph status`: 24,664 files indexed). No feature in §3 lacks a real
counterpart; no real subsystem imported wholesale.
