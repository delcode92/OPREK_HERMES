#!/usr/bin/env python3
"""Sample: how ``init_kwargs = {k: v for k, v in locals().items() ...}`` works.

Purpose
-------
Minimal copy of the pattern used in ``run_agent.py``::

    init_kwargs = {k: v for k, v in locals().items()
                   if k not in ("self", "tool_delay")}
    init_agent(self, **init_kwargs)

``AIAgent.__init__`` there contains almost no logic: it packs every bound
parameter into one dict and forwards it to ``agent.agent_init.init_agent``.
This file recreates that shape with a tiny fake ``AIAgent`` + ``init_agent``
so you can run it and watch the packing happen.

Data & logic flow
-----------------
1. Caller creates ``AIAgent(...)`` passing only a few arguments.
2. Python binds ALL parameters first: passed values + signature defaults
   ("defaults ride along"). ``locals()`` now holds every one of them.
3. The dict comprehension copies ``locals()`` into ``init_kwargs``, dropping
   ``self`` (passed separately, positionally) and ``tool_delay`` (deprecated,
   not accepted by ``init_agent``).
4. ``init_agent(self, **init_kwargs)`` unpacks the dict back into named
   parameters and does the "real setup" (here: resolve defaults, store attrs).

Key components
--------------
- ``init_agent``: the receiver — stands in for ``agent.agent_init.init_agent``.
- ``AIAgent``: the forwarder — stands in for ``run_agent.AIAgent``.
- ``_demo_*`` functions: run the same forwarder three ways and print results.

Run it:
    python sample_code/kwargs_locals.py
"""


# ── Receiver: stands in for agent.agent_init.init_agent ─────────────────
# Note the signature: it has NO tool_delay parameter. If the forwarder below
# forgot to exclude tool_delay from locals(), this call would crash with
# "TypeError: got an unexpected keyword argument 'tool_delay'" — that crash
# is exactly why the exclusion filter exists.


def init_agent(
    self,
    base_url=None,
    api_key=None,
    provider=None,
    model="",
    max_iterations=10,
    enabled_toolsets=None,
    quiet_mode=False,
    provider_sort=None,
    session_id=None,
):
    """Pretend-setup: resolve empty values, then store everything on self."""
    # Resolution step (real init_agent does credential/provider lookup here).
    self.provider = provider or "openrouter"
    self.base_url = base_url or "https://openrouter.ai/api/v1"
    self.api_key = api_key or "<resolved from OPENROUTER_API_KEY env>"
    self.model = model or "anthropic/claude-sonnet-4.5"
    self.session_id = session_id or "demo-session-001"

    # Plain settings: stored as received (defaults included).
    self.max_iterations = max_iterations
    self.enabled_toolsets = enabled_toolsets
    self.quiet_mode = quiet_mode
    self.provider_sort = provider_sort

    print(f"  init_agent received -> provider={self.provider!r} model={self.model!r}")
    print(f"                       -> base_url={self.base_url!r}")
    print(f"                       -> api_key={self.api_key!r} session_id={self.session_id!r}")
    print(f"                       -> max_iterations={self.max_iterations} "
          f"quiet_mode={self.quiet_mode} enabled_toolsets={self.enabled_toolsets} "
          f"provider_sort={self.provider_sort}")


# ── Forwarder: stands in for run_agent.AIAgent ──────────────────────────
class AIAgent:
    """Tiny forwarder class with the same packs-and-passes pattern."""

    def __init__(
        self,
        base_url=None,
        api_key=None,
        provider=None,
        model="",
        max_iterations=10,
        enabled_toolsets=None,
        quiet_mode=False,
        provider_sort=None,
        session_id=None,
        tool_delay=None,  # deprecated, ignored — must NOT reach init_agent
    ):
        # Deprecated knob: warn, then keep it OUT of the forwarded kwargs.
        if tool_delay is not None:
            print(f"  WARNING: tool_delay={tool_delay!r} is deprecated and ignored")

        # THE pattern being demonstrated, written out step by step (no shorthand).
        #
        # At this exact line, locals() holds:
        #   - "self"       -> this AIAgent object (passed separately, positionally)
        #   - every bound parameter, passed values AND defaults ("defaults ride along")
        #
        # Goal: copy locals() into a NEW plain dict called init_kwargs, but skip
        # the two names that are NOT real init_agent parameters:
        #   - "self"       (init_agent receives it as its first argument already)
        #   - "tool_delay" (deprecated; init_agent has no such parameter and
        #                   would crash with TypeError if it received one)
        #
        # The real run_agent.py does this in ONE line (a dict comprehension):
        #   init_kwargs = {k: v for k, v in locals().items()
        #                  if k not in ("self", "tool_delay")}
        # Below is that same line expanded into an ordinary loop you can trace.
        #
        # IMPORTANT ordering trap: the one-liner snapshots locals() BEFORE the
        # assignment creates the init_kwargs variable itself. In long form we
        # must snapshot FIRST, before creating any new local variable —
        # otherwise init_kwargs / all_local_values pollute the snapshot and
        # init_agent would receive unexpected keyword arguments.

        # Step 1: snapshot every local name/value pair RIGHT NOW, as a copy,
        #         before any new variable exists in this scope.
        #         locals() looks like:
        #         {"self": <AIAgent object>, "base_url": ..., "model": ...,
        #          "tool_delay": None, ...}
        all_local_values = dict(locals())

        # Step 2: start with an empty dict. This will become the kwargs package.
        init_kwargs = {}

        # Step 3: walk the snapshot one entry at a time.
        for key, value in all_local_values.items():

            # Step 3a: skip "self" — init_agent(self, ...) already passes it.
            if key == "self":
                continue

            # Step 3b: skip "tool_delay" — deprecated, init_agent rejects it.
            if key == "tool_delay":
                continue

            # Step 3c: everything else is a real parameter — copy it across.
            #          key = parameter name (e.g. "model"), value = its value.
            init_kwargs[key] = value

        # Step 4: init_kwargs now holds every parameter except self/tool_delay,
        #         ready to unpack into init_agent(self, **init_kwargs) below.

        print(f"  packed ->> {len(init_kwargs)} keys: {sorted(init_kwargs)}")

        # Unpack the dict back into init_agent's named parameters.
        init_agent(self, **init_kwargs)


# ── Demo 1: almost nothing passed — defaults ride along ─────────────────
def _demo_defaults_only():
    print("\n[1] AIAgent(model='openai/gpt-5')  # everything else = defaults")
    agent = AIAgent(model="openai/gpt-5")
    print(f"  final: provider={agent.provider!r} (resolved) api_key={agent.api_key!r} (resolved)")


# ── Demo 2: OpenRouter-style call with routing knobs ────────────────────
def _demo_openrouter():
    print("\n[2] OpenRouter-style call")
    agent = AIAgent(
        provider="openrouter",
        model="anthropic/claude-sonnet-4.5",
        base_url="https://openrouter.ai/api/v1",
        api_key="sk-or-demo-key",
        enabled_toolsets=["web", "terminal"],
        provider_sort="throughput",
        quiet_mode=True,
    )
    print(f"  final: toolsets={agent.enabled_toolsets} sort={agent.provider_sort!r} quiet={agent.quiet_mode}")


# ── Demo 3: tool_delay passed — excluded, init_agent survives ───────────
def _demo_tool_delay():
    print("\n[3] AIAgent(tool_delay=0.5)  # deprecated knob, filtered out")
    AIAgent(model="anthropic/claude-sonnet-4.5", tool_delay=0.5)
    print("  final: no TypeError — tool_delay never reached init_agent")


if __name__ == "__main__":
    _demo_defaults_only()
    # _demo_openrouter()
    # _demo_tool_delay()
    print("\nDone. Lesson: locals() = all bound params; filter self/tool_delay; ** unpacks.")
