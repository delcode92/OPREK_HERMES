# Threading in mini-hermes — simple note

Purpose of this note: explain threading in `mini-hermes-proj/` in plain
words — why it exists, and the only places it is triggered.

## One-sentence purpose

**Don't freeze while waiting.**

An agent turn can take seconds to minutes (AI thinking, running commands).
If that wait happens on the main screen thread, everything freezes:
can't type, can't press Ctrl-C, app looks dead.

Threading moves the waiting work to a background worker. Main screen
stays alive.

Think: **one cook in the back room**. Front counter (screen) stays open,
can take your cancel request, while the cook works in back.

```text
Without thread (CLI):  screen waits ──────────────► answer arrives, screen moves again
With thread (TUI):     screen stays live, worker waits in back ──► answer comes back
```

## Where threading is triggered — only 2 places

Actual worker threads are created only at entry points, around the whole
turn. The agent loop itself (`run_conversation`, `tools.dispatch`) creates
no threads — it just runs wherever the caller placed it.

| Place | Trigger | Code |
|---|---|---|
| TUI send | You press Enter in the input box | `@work(thread=True)` — `mini_hermes/tui.py:147` |
| Telegram message | Bot receives a chat message | `asyncio.to_thread(...)` — `mini_hermes/gateway.py:88` |

Why each:

- **TUI**: screen must stay responsive during a turn, and Ctrl-C must
  work to cancel. Worker thread runs the turn, UI thread draws.
- **Gateway**: bot must keep receiving other messages while one reply
  is cooking. Thread-pool thread runs the turn, asyncio loop stays free.

## Where threading is NOT triggered

| Caller | Thread? | Result |
|---|---|---|
| CLI `chat` / REPL | none | Main thread runs turn, terminal blocks until answer. Fine — nothing else to do. |
| Agent loop internals (`agent.py`) | none created | Runs on caller's thread (main / TUI worker / gateway pool). |
| Tool execution (`tools.dispatch`) | none created | Executes synchronously on the running thread. |

One look-alike: the `terminal` tool uses `subprocess.run(...)`
(`mini_hermes/tools.py:61`). That is a separate **OS process**, and the
calling thread just blocks waiting for it. Process ≠ Python thread,
and no `threading` module is involved.

## Two helpers that are not threads

These live in the `threading` module but create no thread. They only
coordinate between threads that already exist:

1. **`cancel_event` (`threading.Event`)** — `mini_hermes/agent.py:46`

   A mailbox flag on the Agent. Front (TUI UI thread) drops a "stop"
   note: `cancel_event.set()`. Back (worker thread running the loop)
   checks the mailbox at the top of each iteration: `is_set()`.
   CLI/gateway never set it — flag exists, cleared each turn, inert.

   ```text
   UI thread:      Ctrl-C pressed → cancel_event.set()
   worker thread:  loop top: is_set()? → True → stop, "(cancelled by user)"
   ```

2. **Store lock (`threading.Lock`)** — `mini_hermes/store.py:76`

   One-at-a-time rule for the shared sqlite notebook. Store/connection
   is created on main thread, but turns may run on worker threads, and
   sqlite connections are not thread-safe. Every Store method takes the
   lock (`@_synchronized`), connection opened with
   `check_same_thread=False`. Without this: `ProgrammingError: SQLite
   objects created in a thread can only be used in that same thread`
   (found by the TUI pilot test; also protects gateway `to_thread` path).

## Summary

```text
Trigger points (threads created):  TUI send, Telegram message. 2 only.
Purpose:                           keep screen/bot responsive during waits.
Helpers (no thread created):       cancel_event flag, store lock.
CLI path:                          no threading at all.
```
