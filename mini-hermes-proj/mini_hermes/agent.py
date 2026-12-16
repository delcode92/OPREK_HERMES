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
    """
    agent.cancel_event.clear()
    agent.history.append({"role": "user", "content": user_msg})
    agent.store.append(agent.session_id, "user", user_msg)

    api_calls = 0
    while api_calls < agent.cfg.max_turns:
        if agent.cancel_event.is_set():
            text = "(cancelled by user)"
            agent.history.append({"role": "assistant", "content": text})
            agent.store.append(agent.session_id, "assistant", text)
            return {"final_response": text, "api_calls": api_calls,
                    "session_id": agent.session_id, "partial": True}
        # Preflight compression (real: turn_preflight gate, 50% threshold).
        if compressor.should_compress(agent.history, agent.cfg.context_length,
                                      agent.cfg.compression_threshold):
            compressed = compressor.compress(
                agent.client, agent.runtime["model"], agent.history)
            if compressed:
                agent.history = compressed

        # Ephemeral warning rides AFTER frozen system prompt, never inside it.
        messages = [{"role": "system", "content": agent.system_prompt}]
        if api_calls + 1 >= agent.cfg.max_turns * 0.8:
            messages.append({"role": "system",
                             "content": "Warning: turn budget nearly exhausted. Wrap up."})
        messages += agent.history

        api_calls += 1
        resp = _call_provider(agent, messages, call_no=api_calls)
        msg = resp.choices[0].message

        if not msg.tool_calls:
            text = msg.content or ""
            agent.history.append({"role": "assistant", "content": text})
            agent.store.append(agent.session_id, "assistant", text)
            logger.info("turn done session=%s api_calls=%d", agent.session_id, api_calls)
            return {"final_response": text, "api_calls": api_calls,
                    "session_id": agent.session_id}

        # Tool round: record assistant call, execute each, append results, loop.
        tool_calls = [{"id": tc.id, "type": "function",
                       "function": {"name": tc.function.name,
                                    "arguments": tc.function.arguments or "{}"}}
                      for tc in msg.tool_calls]
        agent.history.append({"role": "assistant", "content": msg.content or "",
                              "tool_calls": tool_calls})
        agent.store.append(agent.session_id, "assistant", msg.content or "")
        for tc in msg.tool_calls:   # sequential v1 (parallel = stretch)
            try:
                call_args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                call_args = {}
            logger.info("tool call: %s %s", tc.function.name, call_args)
            if on_event:
                on_event("tool", tc.function.name, call_args)
            result = tools.dispatch(agent.ctx, tc.function.name, call_args)
            agent.history.append({"role": "tool", "tool_call_id": tc.id,
                                  "content": result})
            agent.store.append(agent.session_id, "tool", result,
                               tool_call_id=tc.id, tool_name=tc.function.name)

    text = "(stopped: max_turns budget reached — raise agent.max_turns in config)"
    agent.history.append({"role": "assistant", "content": text})
    agent.store.append(agent.session_id, "assistant", text)
    return {"final_response": text, "api_calls": api_calls,
            "session_id": agent.session_id, "partial": True}
