# mini-hermes-proj

Compact mini Hermes. Plan: `../flow/plans.md`. Real Hermes: `../` (repo root).

## Run

```bash
cd mini-hermes-proj
pip install -e .
mkdir -p ~/.mini-hermes
# put keys in ~/.mini-hermes/.env:
#   OPENROUTER_API_KEY=sk-or-...
#   TELEGRAM_BOT_TOKEN=...            (gateway only)
#   TELEGRAM_ALLOWED_USERS=123456     (gateway only)
mini-hermes --provider openrouter --model anthropic/claude-sonnet-4.5 chat "fix bug in main.py"
mini-hermes chat                      # REPL
mini-hermes tui                       # full-screen TUI (needs textual, see below)
mini-hermes chat --resume <session-id>
mini-hermes sessions
mini-hermes search "keyword"
mini-hermes gateway                   # telegram daemon (Ctrl-C stops)
```

TUI needs textual (optional extra). System python is externally-managed on
this machine, so use the project venv (already created, system-site-packages):

```bash
.venv/bin/python -m mini_hermes.cli tui    # or: pip install "mini-hermes[tui]"
```

TUI keys: Enter send · Ctrl-C cancel turn (quit when idle) · Ctrl-D quit.
In-TUI commands: `/new /resume <id> /sessions /search <q> /help /quit`.

Global flags (`--provider/--model/--base-url/--api-key`) go **before** the subcommand.
Defaults from `~/.mini-hermes/config.yaml` (see config.example.yaml), env keys from `.env`.

## Layout

```text
mini_hermes/
  cli.py               chat/gateway/search/sessions entrypoints
  config.py            yaml+.env -> Config, fail-loud
  runtime_provider.py  4-rung provider resolution, host-gated keys
  agent.py             the loop: prompt -> provider -> tools? loop : finish
  prompt_builder.py    stable/context/volatile, built once per session
  compressor.py        >50% context: summarize middle, pair-safe
  tools.py             terminal/files/search/web/todo/skills/session_search
  skills.py            SKILL.md scan + index + view
  store.py             sqlite WAL + FTS5 (LIKE fallback)
  gateway.py           adapter ABC + session routing
  tui.py               Textual app (header/log/input/status, slash cmds)
  plugins/telegram/    built-in telegram plugin (adapter.py, plugin.yaml)
  skills/              3 built-in skills
tests/test_mini.py     crucial tests only, fake provider, no network
```

State: `~/.mini-hermes/` (`config.yaml`, `.env`, `mini.db`, `logs/mini.log`).
Logs tail-able: `tail -f ~/.mini-hermes/logs/mini.log` (one Provider-request line per API attempt).

## Test

```bash
python -m unittest discover -s tests -v
```
