"""
Purpose: full-screen Textual TUI for mini-hermes. Same in-process Agent as
CLI chat — no RPC, no second process (real Hermes TUI is Ink/React+gateway).

Data flow: Input submit -> @work(thread=True) -> run_conversation(agent, msg,
on_event) in worker thread -> tool events marshalled back via call_from_thread
-> RichLog lines + status. Ctrl-C sets agent.cancel_event (cooperative).

Key components: MiniTuiApp (Header/RichLog/Input/Status), run_tui().
Slash cmds: /new /resume <id> /sessions /search <q> /help /quit.
Lazy dependency: textual imported by cli only for `mini-hermes tui`.
"""

import logging

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import Input, RichLog, Static
try:
    from textual import work          # textual >= 6 location
except ImportError:                   # textual 0.50 location
    from textual.worker import work

from . import agent as agent_mod



logger = logging.getLogger(__name__)

HELP = ("/new new session · /resume <id> · /sessions list · /search <q> · "
        "/help this text · /quit exit\n"
        "Enter send · Ctrl-C cancel turn (or quit when idle) · Ctrl-D quit")

CSS = """
#header { height: 1; background: $primary; color: $text; padding: 0 1; }
#log { height: 1fr; padding: 0 1; }
#status { height: 1; padding: 0 1; color: $text-muted; }
"""



class MiniTuiApp(App):
    """One Agent, one screen. Widgets: header, log, input, status."""

    CSS = CSS
    BINDINGS = [
        Binding("ctrl+c", "cancel", "cancel turn / quit"),
        Binding("ctrl+d", "quit", "quit"),
    ]

    def __init__(self, agent, cfg, runtime, store):
        super().__init__()
        self.agent = agent
        self.cfg = cfg
        self.runtime = runtime
        self.store = store
        self.busy = False
        self.lines: list[str] = []   # mirror of log for tests/simple checks



    def compose(self) -> ComposeResult:
        yield Static("", id="header")
        with Vertical(id="body"):
            yield RichLog(id="log", wrap=True, markup=False)
        yield Input(placeholder="message…  (/help for commands)", id="prompt")
        yield Static("ready", id="status")



    def on_mount(self) -> None:
        self._update_header()
        self._replay_history()
        self._say("system", "mini-hermes TUI — /help for commands")
        self.query_one("#prompt", Input).focus()



    # --- display helpers (UI thread only, except _on_event marshals) ---------



    def _update_header(self) -> None:
        self.query_one("#header", Static).update(
            f"mini-hermes · {self.runtime['model']} · {self.runtime['provider']} "
            f"· session {self.agent.session_id}")



    def _set_status(self, text: str) -> None:
        self.query_one("#status", Static).update(text)



    def _say(self, who: str, text: str) -> None:
        line = f"{who}: {text}" if who in ("you", "assistant") else text
        self.lines.append(line)
        self.query_one("#log", RichLog).write(line)



    def _replay_history(self) -> None:
        for msg in self.agent.history:
            role = msg.get("role", "?")
            content = (msg.get("content") or "")[:500]
            if role == "tool":
                self._say("system", f"⚙ tool result: {content}")
            elif msg.get("tool_calls"):
                names = ", ".join(tc["function"]["name"] for tc in msg["tool_calls"])
                self._say("system", f"⚙ {names}")
            elif content:
                self._say(role, content)



    def _clear_log(self) -> None:
        self.lines.clear()
        self.query_one("#log", RichLog).clear()



    # --- turn execution -------------------------------------------------------



    def _on_event(self, kind: str, name: str, args: dict) -> None:
        """Called from worker thread — marshal to UI thread before touching widgets."""
        if kind == "tool":
            preview = ", ".join(f"{k}={v!r}" for k, v in list((args or {}).items())[:2])
            self.call_from_thread(self._say, "system", f"⚙ {name} {preview}"[:200])
            self.call_from_thread(self._set_status, f"running tool: {name}…")



    def _finish_turn(self, result: dict) -> None:
        self.busy = False
        self._say("assistant", result["final_response"])
        self._set_status(f"done · {result['api_calls']} api call(s) · "
                         f"session {result['session_id']}")
        prompt = self.query_one("#prompt", Input)
        prompt.disabled = False
        prompt.focus()



    @work(thread=True)
    def _run_turn(self, text: str) -> None:
        """Worker thread: blocks happily, UI stays responsive + cancellable."""
        result = agent_mod.run_conversation(self.agent, text, on_event=self._on_event)
        self.call_from_thread(self._finish_turn, result)



    # --- input / commands -----------------------------------------------------



    def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        event.input.value = ""
        if not text or self.busy:
            return
        if text.startswith("/"):
            self._slash(text)
            return
        self.busy = True
        self._say("you", text)
        self._set_status("thinking… (ctrl-c cancels)")
        self.query_one("#prompt", Input).disabled = True
        self._run_turn(text)



    def _slash(self, text: str) -> None:
        parts = text.split(None, 1)
        cmd = parts[0]
        arg = parts[1] if len(parts) > 1 else ""
        if cmd == "/quit":
            self.exit()
        elif cmd == "/help":
            self._say("system", HELP)
        elif cmd == "/new":
            self.agent = agent_mod.new_agent(self.cfg, self.runtime,
                                             self.store, source="tui")
            self._clear_log()
            self._update_header()
            self._say("system", f"new session {self.agent.session_id}")
        elif cmd == "/resume" and arg:
            try:
                self.agent = agent_mod.resume_agent(self.cfg, self.runtime,
                                                    self.store, arg.strip())
            except SystemExit as exc:
                self._say("system", f"error: {exc}")
                return
            self._clear_log()
            self._update_header()
            self._replay_history()
            self._say("system", f"resumed {self.agent.session_id}")
        elif cmd == "/sessions":
            for row in self.store.list_sessions(10):
                self._say("system", f"{row['id']}  {row['model'] or '?'}")
        elif cmd == "/search" and arg:
            hits = self.store.search(arg, limit=10)
            if not hits:
                self._say("system", "no hits")
            for hit in hits:
                self._say("system", f"[{hit['session_id']}] {hit['snip']}")
        else:
            self._say("system", f"unknown command {cmd} — /help")



    # --- keys -----------------------------------------------------------------



    def action_cancel(self) -> None:
        """Ctrl-C: cancel running turn if busy, else quit (editor convention)."""
        if self.busy:
            self.agent.cancel_event.set()
            self._set_status("cancelling… (in-flight call finishes first)")
        else:
            self.exit()



    def action_quit(self) -> None:
        self.exit()



def run_tui(agent, cfg, runtime, store) -> None:
    """Block forever (until quit). Called by cli cmd_tui only."""
    MiniTuiApp(agent, cfg, runtime, store).run()
