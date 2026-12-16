# Hermes Agent — Agent Loop Block Diagram

Purpose of this file: show the agent loop as one picture — the generic
ReAct cycle every tool-using agent shares, then Hermes' real loop with the
production hardening wrapped around it. Companion to `flow/diagram_blocks.md`.

Source of truth: repo code (verified via CodeGraph) +
https://hermesagent.com/docs/developer-guide/agent-loop

## The problem the loop solves

An LLM alone is **one-shot and stateless**: text in → text out, then it
forgets. It cannot read a file, run code, or check its own result. The
**agent loop** (field name: ReAct — Reason + Act) closes that gap by
repeating *model → action → observation* until the task is done:

```text
┌─────────────────────────────────────────────────────────────────────┐
│ THE AGENT LOOP (ReAct cycle)                                        │
│                                                                     │
│  LLM alone: one request -> one reply -> forgotten. Cannot act.      │
│  Loop fixes it: feed tool RESULTS back as the next request.         │
│                                                                     │
│                      ┌──────────────────────────────┐               │
│                      │ 1. BUILD REQUEST             │               │
│                      │    system prompt + history   │               │
│                      │    + tools -> provider       │               │
│                      └──────────────┬───────────────┘               │
│                                     ▼                               │
│                      ┌──────────────────────────────┐               │
│                      │ 2. MODEL REPLIES             │               │
│                      │    text, or tool_calls       │               │
│                      └──────────────┬───────────────┘               │
│                                     ▼                               │
│                      ┌──────────────────────────────┐               │
│              ┌───────┤ tool_calls?                  │               │
│              │ yes   └──────────────┬───────────────┘               │
│              ▼                      │ no                            │
│  ┌─────────────────────┐            ▼                               │
│  │ 3. EXECUTE TOOLS    │  ┌─────────────────────┐                   │
│  │    append results   │  │ 4. FINAL ANSWER     │                   │
│  │    to history ──────┼─►│    persist + return │                   │
│  └─────────────────────┘  └─────────────────────┘                   │
│         ▲                                                           │
│         └──────── loop back to 1 (budget permitting) ───────────────┘
│                                                                     │
│  No tools ever called = chatbot (loop runs exactly once).           │
└─────────────────────────────────────────────────────────────────────┘
```

In code, the branch is literally one line
(`agent/conversation_loop.py:1791`):

```python
run_tool_round if s.assistant_message.tool_calls else finish_text_response
# tool_calls -> execute, append results, loop     | text -> finalize, return
```

## Hermes' real loop (doc steps 1–9 → phase files)

The doc describes one logical loop; the code orchestrates it in
`agent/conversation_loop.py` (`run_conversation()` :1811 →
`_run_conversation_turn()` :1650) and delegates each step to a `turn_*.py` phase:

| Doc step | Real home |
|---|---|
| 1–3 task_id, append user, prompt restore/build | `agent/turn_context.py` + `_restore_or_build_system_prompt` (`conversation_loop.py:812`) → `agent/system_prompt.py` |
| 4 preflight compression (>50% context) | `agent/turn_preflight_gate.py` |
| 5 build API messages per mode | `agent/turn_request_assembly.py` → `build_api_messages()` (`turn_context.py`); modes: chat_completions / codex_responses / anthropic_messages / bedrock_converse / codex_app_server |
| 6 ephemeral layers (budget warnings etc.) | injected per call in turn context / request assembly, never into cached system prompt |
| 7 prompt-cache markers | `agent/prompt_caching.py` (`plan_request_cache`) |
| 8 interruptible API call | `agent/turn_api_call.py:72 perform_api_call()` → `agent/chat_completion_helpers.py` |
| 9 parse → tools loop or finish | `run_tool_round` / `finish_text_response`, then `agent/turn_finalizer.py` |

Entry chain (same name, three layers — see `flow/diagram_blocks.md`):
`AIAgent.run_conversation` (inherited, `agent/turn_facade.py:42`, lease/admission)
→ `conversation_loop.run_conversation(agent, ...)` (:1811, boundary bookkeeping)
→ `_run_conversation_turn(...)` (phase loop).

## Why Hermes wraps the bare cycle (hardening purposes)

The bare cycle above is ~20 lines. Hermes' loop is mostly *protection
around* it:

- **Prompt caching** — system prompt built **once per session**, persisted,
  replayed byte-identical every turn (stable/context/volatile tiers in
  `build_system_prompt_parts`). Purpose: provider prefix cache hits →
  lower cost/latency; mid-session prompt edits would break the cache, so
  new content rides user/tool messages instead. Compression is the only
  sanctioned cache break.
- **Compression** — preflight at >50% of context window (gateway hygiene
  85%): flush memory first, summarize middle turns, keep last N intact,
  never split tool call/result pairs. Purpose: long sessions that outgrow
  the window keep working instead of overflowing.
- **Iteration budget** — `while allows_another_model_call(...)`, shared
  with subagents. Purpose: a model stuck calling tools forever gets cut
  off with a summary instead of burning budget indefinitely.
- **Retries + fallback models** — 429/5xx retried; 401/403 credential
  refresh/pool rotation, then `fallback_providers` chain in order.
  Purpose: one provider outage doesn't kill the turn.
- **Interruptible calls** — HTTP runs on a worker thread, main thread
  watches interrupt/timeout events; aborted replies are discarded, never
  written into history. Purpose: `/stop` and new user messages stay responsive.
- **Message hygiene** — strict role alternation, orphan-tool sweep,
  thinking-only drop + user merge, surrogate stripping. Purpose: providers
  400-reject malformed histories; the loop guarantees legal sequences.
- **Tool safety** — approval gate for dangerous commands, stall/runaway
  guardrails, parallel-safe segments vs sequential barriers, pre/post
  tool hooks. Purpose: autonomous execution without accepting every command blindly.
- **Persistence + memory** — session saved to SQLite via `persistence/`
  after each turn; memory flushed before compression loses context;
  background review fork updates memory/skills post-turn. Purpose: resume
  later (`--resume`) with nothing learned lost.
- **Observability** — streaming deltas, tool-progress/thinking/status
  callbacks (`agent/display.py` spinner + activity feed). Purpose: every
  surface (CLI, gateway, ACP) can show progress instead of a silent wait.

## Is this Hermes-specific?

No. The cycle is the defining mechanism of *any* tool-using agent —
OpenAI Agents SDK (Runner loop), LangGraph/AgentExecutor, Claude/Codex
agent SDKs, SWE-agent, AutoGen/CrewAI all run the same
`prompt → model → tools → observe → repeat`. What differs per framework
is the hardening list above: budgets, caching, compression, failover,
persistence. A chatbot is the same loop degenerated to one iteration.
