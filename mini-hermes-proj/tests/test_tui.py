"""Crucial TUI test only: headless pilot, fake provider, one tool round.
Skipped when textual is not installed (TUI is an optional extra)."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent.parent))

try:
    import textual  # noqa: F401
    HAS_TEXTUAL = True
except ImportError:
    HAS_TEXTUAL = False

from mini_hermes.agent import new_agent
from mini_hermes.config import Config
from mini_hermes.store import Store


def _msg(content="", tool_calls=None):
    return SimpleNamespace(content=content, tool_calls=tool_calls)


class FakeClient:
    """1st call: write_file tool. 2nd: final text."""

    def __init__(self):
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))
        self.calls = 0

    def _create(self, model=None, messages=None, tools=None, temperature=None):
        self.calls += 1
        if self.calls == 1:
            fn = SimpleNamespace(name="write_file",
                                 arguments=json.dumps({"path": "tui.txt", "content": "hi"}))
            tc = SimpleNamespace(id="call_1", function=fn)
            choice = SimpleNamespace(message=_msg(tool_calls=[tc]))
        else:
            choice = SimpleNamespace(message=_msg(content="done"))
        return SimpleNamespace(choices=[choice])


@unittest.skipUnless(HAS_TEXTUAL, "textual not installed (pip install mini-hermes[tui])")
class TestTui(unittest.TestCase):
    def test_pilot_tool_round(self):
        import asyncio

        from mini_hermes.tui import MiniTuiApp

        async def scenario(td: str):
            home = Path(td)
            cfg = Config(home=home, workdir=home)
            store = Store(home / "mini.db")
            runtime = {"provider": "custom", "base_url": "http://127.0.0.1:1/v1",
                       "api_key": "x", "api_mode": "chat_completions", "model": "fake"}
            agent = new_agent(cfg, runtime, store, source="tui", client=FakeClient())
            app = MiniTuiApp(agent, cfg, runtime, store)
            async with app.run_test() as pilot:
                await pilot.pause()
                await pilot.press(*"hi", "enter")
                for _ in range(50):
                    await pilot.pause(0.1)
                    if not app.busy:
                        break
                joined = "\n".join(app.lines)
                self.assertIn("⚙ write_file", joined)
                self.assertIn("assistant: done", joined)
            self.assertEqual((home / "tui.txt").read_text(), "hi")

        with tempfile.TemporaryDirectory() as td:
            asyncio.run(scenario(td))


if __name__ == "__main__":
    unittest.main()
