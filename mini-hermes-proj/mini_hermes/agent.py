"""
Purpose: THE agent loop. One user message in, final answer out, tool
rounds in between. Everything else (prompt, tools, store) serves this.

Data flow per turn:
  append user -> [compress?] -> build request [frozen system + history]
  -> provider call -> tool_calls? execute+append results, loop
                                 : append assistant, persist, return

Key components: Agent dataclass, new_agent(), run_conversation().
Mini version of real chain: turn_facade.py:42 (lease wrapper, CUT) ->
conversation_loop.py:1811 run_conversation -> _run_conversation_turn:1650,
branch at :1791 `run_tool_round if tool_calls else finish_text_response`.
"""

import json
import logging
import threading
import time
from types import SimpleNamespace

from openai import OpenAI

from . import compressor, prompt_builder, skills as skills_mod, tools



logger = logging.getLogger(__name__)



class Agent:
    """State for one session. Plain attributes, no mixins."""

    def __init__(self, cfg, runtime, store, skills, client=None):
        self.cfg = cfg
        self.runtime = runtime
        self.store = store
        self.skills = skills
        self.client = client or OpenAI(
            api_key=runtime["api_key"], base_url=runtime["base_url"])
        self.session_id: str | None = None
        self.system_prompt = ""
        self.history: list[dict] = []
        self.todos: list[dict] = []
        self.cancel_event = threading.Event()   # TUI Ctrl-C sets this (cooperative)

    @property
    def ctx(self):
        """Namespace handed to tool handlers (see tools.py)."""
        return SimpleNamespace(workdir=self.cfg.workdir, store=self.store,
                               skills=self.skills, session_id=self.session_id,
                               todos=self.todos)



def new_agent(cfg, runtime, store, source: str = "cli", client=None) -> Agent:
    """Create agent + fresh session. System prompt built HERE, once."""
    skills = skills_mod.scan_skills(cfg.home / "skills")
    agent = Agent(cfg, runtime, store, skills, client=client)
    agent.system_prompt = prompt_builder.build_system_prompt(
        cfg.workdir, skills_mod.index_text(skills))
    agent.session_id = store.create_session(
        agent.system_prompt, runtime["provider"], runtime["model"], source)
    logger.info("session %s started model=%s provider=%s",
                agent.session_id, runtime["model"], runtime["provider"])
    return agent



def resume_agent(cfg, runtime, store, session_id: str, client=None) -> Agent:
    """Rebuild agent for a saved session. Prompt restored verbatim (cache)."""
    row = store.get_session(session_id)
    if row is None:
        raise SystemExit(f"no session '{session_id}' — try: mini-hermes sessions")
    agent = Agent(cfg, runtime, store, skills_mod.scan_skills(cfg.home / "skills"),
                  client=client)
    agent.session_id = session_id
    agent.system_prompt = row["system_prompt"]      # byte-identical, never rebuilt
    agent.history = store.history(session_id)
    return agent



def _call_provider(agent: Agent, messages: list[dict], call_no: int = 1):
    """One API call with simple retry. 4xx fails loud naming the endpoint."""
    last_exc = None
    for attempt in range(3):
        try:
            logger.info("Provider request: model=%s provider=%s api_mode=%s "
                        "endpoint=POST %s call=%d",
                        agent.runtime["model"], agent.runtime["provider"],
                        agent.runtime["api_mode"], agent.runtime["base_url"], call_no)
            return agent.client.chat.completions.create(
                model=agent.runtime["model"], messages=messages,
                tools=tools.tool_schemas(), temperature=0)
        except Exception as exc:
            last_exc = exc
            status = getattr(exc, "status_code", None)
            if status in (400, 401, 403, 404):
                raise RuntimeError(
                    f"provider call failed ({status} {type(exc).__name__}: {exc}) "
                    f"at {agent.runtime['base_url']} model={agent.runtime['model']} "
                    f"— check provider/model/key in config") from exc
            logger.warning("provider call attempt %d failed: %s", attempt + 1, exc)
            time.sleep(1 + attempt)
    raise RuntimeError(f"provider call failed after 3 attempts: {last_exc}")



def run_conversation(agent: Agent, user_msg: str, on_event=None) -> dict:
    """Run one turn: user msg -> final answer (may include tool rounds).

    on_event(kind, name, args): optional UI hook (TUI shows tool activity).
    Called from whatever thread runs the turn; None = CLI/gateway (no-op).

    Steps (one turn = steps 0-7, loop repeats 2-7 per tool round):
      0. accept + persist user message
      1. per iteration: cancel check -> compression -> request build
      2. provider call (one HTTP round-trip)
      3a. no tool_calls -> persist assistant text, RETURN (turn ends)
      3b. tool_calls    -> persist assistant call, execute tools,
                           append results, loop back to step 1
      4. budget exhausted -> persist stop note, return partial result
    """
    # ── STEP 0: accept the user message ─────────────────────────────────────
    # Clear any stale cancel flag from a previous turn (TUI Ctrl-C), then
    # store the message in BOTH places that must never drift apart:
    #   agent.history  = in-memory list sent to the provider next call
    #   store (sqlite) = durable copy, survives restart + feeds FTS5 search
    agent.cancel_event.clear()
    agent.history.append({"role": "user", "content": user_msg})
    agent.store.append(agent.session_id, "user", user_msg)


    # ── Iteration budget ────────────────────────────────────────────────────
    # One turn may need MANY provider calls (one per tool round). max_turns
    # caps total calls so a model stuck calling tools cannot loop forever.
    api_calls = 0
    while api_calls < agent.cfg.max_turns:

        # ── STEP 1a: cooperative cancel check (TUI Ctrl-C) ──────────────────
        # Checked once per iteration, BEFORE spending another API call.
        # An in-flight HTTP call cannot be interrupted — worst case we stop
        # at the next round boundary. Cancelled reply is persisted like a
        # normal answer so history stays legal (user msg never dangles).
        if agent.cancel_event.is_set():
            text = "(cancelled by user)"
            agent.history.append({"role": "assistant", "content": text})
            agent.store.append(agent.session_id, "assistant", text)
            return {"final_response": text, "api_calls": api_calls,
                    "session_id": agent.session_id, "partial": True}


        # ── STEP 1b: preflight compression ──────────────────────────────────
        # If history grew past threshold x context_length (default 50%),
        # summarize the MIDDLE turns via one extra LLM call and splice:
        #   head (first 3) + [summary] + tail (last 20)
        # compressor never splits a tool_call/tool_result pair. On failure
        # it returns None and we simply continue uncompressed.
        # NOTE: system prompt is NOT part of history here, never compressed.
        if compressor.should_compress(agent.history, agent.cfg.context_length,
                                      agent.cfg.compression_threshold):
            compressed = compressor.compress(
                agent.client, agent.runtime["model"], agent.history)
            if compressed:
                agent.history = compressed


        # ── STEP 1c: build the request message list ─────────────────────────
        #   [0] frozen system prompt — built once at session create, stored
        #       in DB, replayed byte-identical (provider prefix-cache hits).
        #       NEVER edited mid-session, or the cache breaks every turn.
        #   [1] optional ephemeral warning — exists ONLY in this request,
        #       never written to agent.history or sqlite (e.g. budget notice
        #       when >80% of max_turns is used up).
        #   [2..] conversation history as-is (user/assistant/tool messages).
        messages = [{"role": "system", "content": agent.system_prompt}]
        if api_calls + 1 >= agent.cfg.max_turns * 0.8:
            messages.append({"role": "system",
                             "content": "Warning: turn budget nearly exhausted. Wrap up."})
        messages += agent.history


        # ── STEP 2: one provider API call ───────────────────────────────────
        # _call_provider sends messages + tool schemas, retries transient
        # errors (429/5xx) 3x, and fails loud on 4xx naming the endpoint
        # (see _call_provider). api_calls counts REAL round-trips this turn
        # (retries inside _call_provider do not count).
        api_calls += 1
        resp = _call_provider(agent, messages, call_no=api_calls)
        msg = resp.choices[0].message


        # ── STEP 3a: plain text reply → turn COMPLETE ───────────────────────
        # No tool_calls means the model is done. Persist the answer next
        # to the user message (history legality: user -> assistant) and
        # RETURN the result dict every caller expects:
        #   {final_response, api_calls, session_id}
        # CLI prints final_response; gateway sends it back to the chat.
        if not msg.tool_calls:
            text = msg.content or ""
            agent.history.append({"role": "assistant", "content": text})
            agent.store.append(agent.session_id, "assistant", text)
            logger.info("turn done session=%s api_calls=%d", agent.session_id, api_calls)
            return {"final_response": text, "api_calls": api_calls,
                    "session_id": agent.session_id}


        # ── STEP 3b: tool round → execute, feed results back, LOOP ──────────
        # First record the assistant message AS the provider sent it
        # (content + tool_calls with ids). Providers require this exact
        # record before tool results; history must mirror the wire format.
        # The store copy stays text-only (FTS-searchable); ids live in history.
        tool_calls = [{"id": tc.id, "type": "function",
                       "function": {"name": tc.function.name,
                                    "arguments": tc.function.arguments or "{}"}}
                      for tc in msg.tool_calls]
        agent.history.append({"role": "assistant", "content": msg.content or "",
                              "tool_calls": tool_calls})
        agent.store.append(agent.session_id, "assistant", msg.content or "")

        # Execute each requested tool SEQUENTIALLY (parallel = stretch goal).
        # Per call: parse JSON args (bad JSON -> {} so the tool itself reports
        # the missing-arg error instead of crashing the turn) -> notify UI
        # via on_event -> dispatch (tools.py; errors become JSON strings,
        # never exceptions) -> append {role: tool} result keyed by call id.
        # Then while-loop repeats from STEP 1: model sees results in history
        # and either asks for more tools or finishes (STEP 3a).
        for tc in msg.tool_calls:   # sequential v1 (parallel = stretch)
            try:
                call_args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                call_args = {}
            logger.info("tool call: %s %s", tc.function.name, call_args)
            if on_event:
                on_event("tool", tc.function.name, call_args) #just for TUI doorbell
            result = tools.dispatch(agent.ctx, tc.function.name, call_args)
            agent.history.append({"role": "tool", "tool_call_id": tc.id,
                                  "content": result})
            agent.store.append(agent.session_id, "tool", result,
                               tool_call_id=tc.id, tool_name=tc.function.name)



    # ── STEP 4: budget exhausted (while condition failed) ───────────────────
    # Model kept asking for tools until max_turns ran out. Stop cleanly:
    # persist a stop note as the assistant reply (history stays legal for
    # the NEXT turn) and return partial=True so callers can tell this
    # apart from a real final answer.
    text = "(stopped: max_turns budget reached — raise agent.max_turns in config)"
    agent.history.append({"role": "assistant", "content": text})
    agent.store.append(agent.session_id, "assistant", text)
    return {"final_response": text, "api_calls": api_calls,
            "session_id": agent.session_id, "partial": True}
