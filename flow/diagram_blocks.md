# Hermes Agent — Architecture Diagram Blocks

Source of truth: current repo (not hermesagent.com docs, which are stale:
e.g. `HermesCLI.process_input()` does not exist). Verified via CodeGraph.

```text
┌─────────────────────────────────────────────────────────────────────┐
│                        Entry Points                                 │
│                                                                     │
│  CLI (cli.py + hermes_cli/main.py)   Gateway (gateway/run.py)       │
│  TUI gateway (tui_gateway/server.py) ACP (acp_adapter/)             │
│  API server (gateway/platforms/api_server.py)  Cron (cron/)         │
│  Batch Runner (batch_runner.py)      Desktop (apps/desktop)         │
│  Python Library (run_agent.py / hermes_agent/)                      │
└──────────┬──────────────┬───────────────────────┬───────────────────┘
           │              │                       │
           ▼              ▼                       ▼
┌─────────────────────────────────────────────────────────────────────┐
│              AIAgent (run_agent.py — facade + mixins)               │
│  turn loop: agent/turn_facade.py → agent/conversation_loop.py       │
│                                                                     │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐               │
│  │ Prompt       │  │ Provider     │  │ Tool         │               │
│  │ Assembly     │  │ Resolution   │  │ Dispatch     │               │
│  │ system_      │  │ runtime_     │  │ tool_        │               │
│  │ prompt.py +  │  │ provider.py  │  │ executor.py  │               │
│  │ prompt_      │  │ (at agent    │  │ + tools/     │               │
│  │ builder.py   │  │  init)       │  │ calls.py     │               │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘               │
│         │                 │                 │                       │
│  ┌──────┴───────┐  ┌──────┴───────┐  ┌──────┴───────┐               │
│  │ Compression  │  │ 3 API Modes  │  │ Tool Registry│               │
│  │ & Caching    │  │ chat_compl.  │  │ tools/       │               │
│  │ context_     │  │ codex_resp.  │  │ registry.py  │               │
│  │ compressor.py│  │ anthropic_   │  │ self-        │               │
│  │ prompt_      │  │ messages     │  │ registering  │               │
│  │ caching.py   │  │              │  │ + toolsets.py│               │
│  └──────────────┘  └──────────────┘  └──────────────┘               │
└───────────────────────────┴─────────────────┴───────────────────────┘
           │                                    │
           ▼                                    ▼
┌───────────────────┐              ┌───────────────────────┐
│ Session Storage   │              │ Tool Backends         │
│ SQLite + FTS5     │              │ Terminal:             │
│ persistence/      │              │  terminal_backends/   │
│ persistence/sqlite│              │  local/docker/…       │
│ via persistence_  │              │ Browser: browser/     │
│ assembly.py       │              │  launcher/supervisor  │
│ gateway/session.py│              │ Web: tools/web_tools  │
│ = routing only    │              │ MCP (dynamic, tools/  │
│                   │              │  mcp/) File/Vision/etc│
└───────────────────┘              └───────────────────────┘
```

## Data-flow block (companion, replaces `process_input()`)

```text
User input → HermesCLI.run() (cli.py)
  → _tui_process_loop() → _tui_process_one_input()          hermes_cli/cli_tui_runtime_mixin.py:31,101
    → CLIChatTurnMixin.chat()                                hermes_cli/cli_chat_turn_mixin.py:210
      → _chat_run_agent() → AIAgent.run_conversation()       :468,521 → agent/turn_facade.py:42
        → agent/conversation_loop.py:1811 run_conversation()
          → system_prompt.build_system_prompt()              agent/system_prompt.py:840
          → API call (chat_completions / codex_responses / anthropic_messages)
          → tool_calls? → tools/calls.handle_function_call() → loop
          → final response → display → session store (persistence/)
```

## GATEWAY

The gateway is **not only Telegram/messaging**. It is a separate, long-lived
daemon process (`hermes gateway run`, `gateway/run.py` → `GatewayRunner`) that
owns turns for **every** surface. CLI, Desktop/TUI and messaging are just
different doors (`platform` adapters) into the same daemon; unused doors stay
closed, but the daemon still runs the turn.

Even a plain local prompt via `python cli.py` must go through the gateway in
the current build — there is no local in-process fallback:

- `hermes_cli/cli_agent_setup_mixin.py:651` — `_init_agent()` builds
  `GatewayAgent as AIAgent` (`# the gateway runs the turn`), a proxy, not a
  local `AIAgent`.
- `hermes_cli/cli_init_mixin.py:455` — session store is
  `gateway_session_store.session_store()` → `GatewaySessionStore`
  (“the gateway is the single writer”).
- `hermes_cli/cli_init_mixin.py:480` — `_ensure_gateway_session()` creates /
  resumes the gateway session before the first turn.
- So in the data-flow block above, read the CLI hop as:
  `CLIChatTurnMixin.chat()` → `_chat_run_agent()` →
  `GatewayAgent.run_conversation()` (`hermes_cli/gateway_agent.py:801`, socket
  RPC) → daemon's real `AIAgent.run_conversation()` →
  `agent/conversation_loop.py:1811`. The terminal enters as `platform=local`.

```text
┌─────────────────────────────────────────────────────────────────────┐
│ GATEWAY DAEMON — separate long-lived process (`hermes gateway run`) │
│ gateway/run.py GatewayRunner · adapters · session routing           │
│                                                                     │
│  python cli.py ──platform=local door──► ┌───────────────────────┐   │
│  Desktop / TUI ──door──────────────────►│ Gateway daemon owns:  │   │
│  Telegram etc. ──door──────────────────►│ • AIAgent turn loop ✓ │   │
│  (unused doors stay closed)             │ • state.db writes     │   │
│                                         │ • tools / MCP servers │   │
│  cli.py = viewer only                   └──────────┬────────────┘   │
│  GatewayAgent proxy → socket RPC                   │                │
│                                                    ▼                │
│                             provider API call (chat_completions /   │
│                             codex_responses / anthropic_messages)   │
│                                                                     │
│  Closing cli.py detaches the viewer; the gateway session lives on.  │
└─────────────────────────────────────────────────────────────────────┘
```

Consequences:

- **Who executes/logs:** prompt assembly, provider calls and turn logs happen
  in the daemon process, using the daemon's checkout and the modules it loaded
  at startup — not in whatever `cli.py` process you launched.
- **Patch visibility:** editing a dev checkout does not affect a daemon running
  the install checkout (`~/.hermes/hermes-agent`). The daemon's code must be
  updated **and the daemon restarted** (Python loads modules once per process).
- **Single writer:** `state.db` writes, token accounting and maintenance are
  the gateway's job (`hermes_cli/gateway_session_store.py`); the CLI only reads
  via a read-only handle. `gateway/session.py` itself is routing only —
  storage lives in `persistence/` (see diagram above).

## What changed vs old hermesagent.com diagram

| Old | Now (verified in repo) |
|---|---|
| `model_tools.py` dispatch | `tools/calls.py:388 handle_function_call()` + `tools/schemas.py`; `model_tools.py` = legacy shim only |
| `prompt_builder.py` only | `agent/system_prompt.py:840 build_system_prompt()` + `agent/prompt_builder.py` pieces |
| `70+ tools / 28 toolsets` | dropped — counts stale; `tools/toolsets.py:91 TOOLSETS` + plugin/MCP-registered |
| `Terminal (7 backends)` in `tools/environments/` | `terminal_backends/` (local/docker/daytona/modal/…) |
| `gateway/session.py` = storage | `persistence/` contracts + `persistence/sqlite/` backend, opened via `persistence_assembly.open_persistence()`; `gateway/session.py` = routing |
| missing entry points | + `hermes_cli/main.py`, `tui_gateway/server.py`, `gateway/platforms/api_server.py`, `cron/`, `apps/desktop` |
