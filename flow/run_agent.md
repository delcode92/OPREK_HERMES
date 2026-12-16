# `run_agent.py` — sample data inside `init_kwargs`

The one line that builds it (`run_agent.py:359`, inside `AIAgent.__init__` at `:312`):

```python
init_kwargs = {k: v for k, v in locals().items() if k not in ("self", "tool_delay")}
# ... later:
init_agent(self, **init_kwargs)   # agent.agent_init.init_agent does the real setup
```

## How to read this sample

- `locals()` = **every bound parameter** of `__init__`: values the caller passed
  **plus signature defaults** for the ones they didn't ("defaults ride along").
- `__init__` has **88 parameters** (89 names incl. `self`). Minus `self` and
  `tool_delay`, **`init_kwargs` always has 87 keys** — no matter how few
  arguments the caller actually typed.
- Values below come from one concrete OpenRouter caller (first block) plus the
  signature defaults for everything else.

## 1. What the caller writes (7 arguments)

```python
agent = AIAgent(
    provider="openrouter",
    model="anthropic/claude-sonnet-4.5",            # OpenRouter: vendor/model
    base_url="https://openrouter.ai/api/v1",
    enabled_toolsets=["web", "terminal", "file"],
    providers_allowed=["openai", "anthropic"],      # OpenRouter routing prefs
    provider_sort="throughput",
    platform="cli",
)
```

## 2. What `init_kwargs` actually contains (all 87 keys)

```python
init_kwargs = {
    # ── connection / provider resolution ──────────────────────────────
    "base_url": "https://openrouter.ai/api/v1",   # caller
    "api_key": None,          # caller passed none -> resolved INSIDE init_agent
                              # (env OPENROUTER_API_KEY / config / credential pool)
    "provider": "openrouter",                      # caller
    "api_mode": None,         # None -> init picks: chat_completions /
                              #   codex_responses / anthropic_messages / ...
    "acp_command": None,      # ACP external-process transport (unused here)
    "acp_args": None,
    "command": None,
    "args": None,
    "model": "anthropic/claude-sonnet-4.5",        # caller
    "max_iterations": 9223372036854775807,  # default sys.maxsize (64-bit)

    # ── tools / behavior ──────────────────────────────────────────────
    "enabled_toolsets": ["web", "terminal", "file"],   # caller
    "disabled_toolsets": None,
    "save_trajectories": False,
    "verbose_logging": False,
    "quiet_mode": False,
    "tool_progress_mode": "all",       # default (signature default, not caller)
    "ephemeral_system_prompt": None,   # per-call-only extra system text
    "log_prefix_chars": 100,           # default
    "log_prefix": "",                  # default

    # ── OpenRouter provider-routing preferences ───────────────────────
    # Stored on the agent now; turned into the wire `provider` routing
    # object per API call (chat_completion_helpers._provider_preferences_
    # for_agent): only / ignore / order / sort / require_parameters /
    # data_collection. config.yaml provider_routing.models.<model>
    # overlays these flat values for the current model.
    "providers_allowed": ["openai", "anthropic"],    # caller -> routing "only"
    "providers_ignored": None,                       # -> routing "ignore"
    "providers_order": None,                         # -> routing "order"
    "provider_sort": "throughput",                   # caller -> routing "sort"
    "provider_require_parameters": False,            # -> routing "require_parameters"
    "provider_data_collection": None,                # -> routing "data_collection"
    "openrouter_min_coding_score": None,  # float floor (Pareto coding filter)

    # ── session / identity ────────────────────────────────────────────
    "session_id": None,       # None -> generated inside init_agent
    "platform": "cli",                     # caller (gateway would pass its own)
    "user_id": None,
    "user_id_alt": None,
    "user_name": None,
    "chat_id": None,
    "chat_name": None,
    "chat_type": None,
    "thread_id": None,
    "gateway_session_key": None,

    # ── UI callbacks: function objects or None ────────────────────────
    # None in this sample = caller wired no live UI. In the gateway/CLI these
    # hold real callables (streaming, tool progress, thinking, approvals...).
    "tool_progress_callback": None,
    "tool_start_callback": None,
    "tool_complete_callback": None,
    "thinking_callback": None,
    "reasoning_callback": None,
    "clarify_callback": None,
    "read_terminal_callback": None,
    "read_preview_callback": None,
    "drive_preview_callback": None,
    "read_window_below_callback": None,
    "connection_callback": None,
    "tour_callback": None,
    "theme_callback": None,
    "setup_beat_callback": None,
    "step_callback": None,
    "stream_delta_callback": None,
    "interim_assistant_callback": None,
    "tool_gen_callback": None,
    "status_callback": None,
    "notice_callback": None,
    "notice_clear_callback": None,
    "event_callback": None,
    "reaction_callback": None,
    "tool_result_metadata_callback": None,

    # ── generation controls ───────────────────────────────────────────
    "max_tokens": None,             # None -> provider/model default cap
    "reasoning_config": None,       # dict | None, e.g. effort settings
    "service_tier": None,
    "request_overrides": None,      # dict | None, extra wire fields
    "prefill_messages": None,       # list[dict] | None, ephemeral prefill rows

    # ── context / memory / background behavior ────────────────────────
    "skip_context_files": False,
    "load_soul_identity": False,
    "skip_memory": False,
    "skip_background_review": False,
    "memory_manager": None,         # object injected by gateway/tests, or None
    "memory_agent_context": None,

    # ── storage / checkpoints / budgets ───────────────────────────────
    "session_db": None,             # see injection note below
    "persistence": None,            # storage-interface handle | None
    "parent_session_id": None,
    "iteration_budget": None,       # IterationBudget object | None
    "run_budget_seconds": None,
    "fallback_model": None,         # dict | None, e.g. {"model": ..., "provider": ...}
    "credential_pool": None,        # credential pool object | None
    "checkpoints_enabled": False,
    "checkpoint_max_snapshots": 20,       # defaults (signature)
    "checkpoint_max_total_size_mb": 500,  # defaults
    "checkpoint_max_file_size_mb": 10,    # defaults

    # ── misc flags ────────────────────────────────────────────────────
    "pass_session_id": False,
    "requested_provider": None,
    "capabilities": None,           # dict[str, bool] | None
    "cwd": None,
    "side_agent": False,
    # ABSENT by design: "self" (passed positionally) and "tool_delay"
    # (deprecated, warned about, never forwarded).
}
```

## 3. Notes that matter when reading the real code

- **Caller passes 7, forwards 87.** The other 80 keys are defaults riding
  along. `init_agent` can rely on every key being present.
- **`None` often means "resolve inside init"**, not "no value": `api_key`,
  `api_mode`, `provider`, `session_id`, `max_tokens` are all resolved there
  from env/config/model metadata. Don't read `None` as final state.
- **One conditional injection** right after packing (`run_agent.py:360`):
  if `session_db is None` and a writable `persistence` handle was passed
  alone, it overwrites `init_kwargs["session_db"] = persistence` before the call.
- **Object-valued keys are not JSON**: callbacks, `credential_pool`,
  `iteration_budget`, `memory_manager`, `session_db`/`persistence` hold live
  Python objects/functions in real runs (gateway/CLI pass real ones; this
  sample leaves them `None`).
- **OpenRouter routing is inert storage at this stage.** Nothing here talks to
  OpenRouter yet; the prefs only hit the wire per API call, when
  `chat_completion_helpers._build_chat_completions_kwargs` turns them into
  `provider_preferences` (+ `openrouter_min_coding_score`) for the transport.
