"""Crucial tests only: provider host-gate, store FTS5, compressor pair-safety,
agent loop with fake provider (tool round), skills scan. No network."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent.parent))

from mini_hermes import compressor
from mini_hermes.agent import new_agent, run_conversation
from mini_hermes.config import Config
from mini_hermes.runtime_provider import resolve_runtime
from mini_hermes.skills import scan_skills
from mini_hermes.store import Store


def _cfg(home: Path) -> Config:
    return Config(home=home, workdir=home, context_length=1000)


# --- fake OpenAI client -------------------------------------------------------


def _msg(content="", tool_calls=None):
    return SimpleNamespace(content=content, tool_calls=tool_calls)


def _tool_call(name, args, cid="call_1"):
    fn = SimpleNamespace(name=name, arguments=json.dumps(args))
    return SimpleNamespace(id=cid, function=fn)


class FakeClient:
    """Scripted responses: first call asks for a tool, second answers text."""

    def __init__(self):
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))
        self.calls = 0

    def _create(self, model=None, messages=None, tools=None, temperature=None):
        self.calls += 1
        if self.calls == 1:
            choice = SimpleNamespace(message=_msg(tool_calls=[
                _tool_call("write_file", {"path": "hello.txt", "content": "hi"})]))
        else:
            choice = SimpleNamespace(message=_msg(content="done"))
        return SimpleNamespace(choices=[choice])


class TestProvider(unittest.TestCase):
    def test_host_mismatch_fails_loud(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = _cfg(Path(td))
            with self.assertRaises(SystemExit):
                resolve_runtime(cfg, provider="openai",
                                base_url="https://openrouter.ai/api/v1",
                                api_key="sk-x")

    def test_missing_key_names_env_var(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = _cfg(Path(td))
            os.environ.pop("OPENROUTER_API_KEY", None)
            with self.assertRaises(SystemExit) as cm:
                resolve_runtime(cfg, provider="openrouter")
            self.assertIn("OPENROUTER_API_KEY", str(cm.exception))

    def test_local_custom_no_key_ok(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = _cfg(Path(td))
            rt = resolve_runtime(cfg, provider="custom",
                                 base_url="http://127.0.0.1:11434/v1")
            self.assertEqual(rt["api_key"], "local-no-key-required")


class TestStore(unittest.TestCase):
    def test_fts5_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "mini.db")
            sid = store.create_session("sys prompt", "openai", "gpt-x", "cli")
            store.append(sid, "user", "the quick brown fox")
            store.append(sid, "assistant", "hello world")
            hits = store.search("brown")
            self.assertEqual(len(hits), 1)
            self.assertIn("brown", hits[0]["snip"])
            self.assertEqual(store.history(sid)[0]["role"], "user")


class TestCompressor(unittest.TestCase):
    def test_never_orphans_tool_result(self):
        msgs = [{"role": "user", "content": f"u{i}"} for i in range(3)]
        msgs.append({"role": "assistant", "content": "",
                     "tool_calls": [{"id": "c1"}]})
        msgs.append({"role": "tool", "tool_call_id": "c1", "content": "res"})
        msgs += [{"role": "user", "content": f"x{i}"} for i in range(30)]

        class FakeResp:
            choices = [SimpleNamespace(message=SimpleNamespace(content="SUM"))]

        class FakeComp:
            class chat:
                class completions:
                    @staticmethod
                    def create(**kw):
                        return FakeResp()

        out = compressor.compress(FakeComp(), "m", msgs)
        self.assertIsNotNone(out)
        for i, m in enumerate(out):
            if m.get("role") == "tool":
                self.assertEqual(out[i - 1].get("role"), "assistant")
                self.assertIn("tool_calls", out[i - 1])


class TestLoopAndSkills(unittest.TestCase):
    def test_tool_round_then_final(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            cfg = _cfg(home)
            store = Store(home / "mini.db")
            runtime = {"provider": "custom", "base_url": "http://127.0.0.1:1/v1",
                       "api_key": "x", "api_mode": "chat_completions", "model": "fake"}
            agent = new_agent(cfg, runtime, store, client=FakeClient())
            # frozen prompt stored at session create
            self.assertTrue(store.get_session(agent.session_id)["system_prompt"])
            result = run_conversation(agent, "write hello.txt")
            self.assertEqual(result["final_response"], "done")
            self.assertEqual(result["api_calls"], 2)
            self.assertEqual((home / "hello.txt").read_text(), "hi")

    def test_skills_scan(self):
        skills = scan_skills()
        self.assertIn("arxiv", skills)
        self.assertIn("systematic-debugging", skills)
        self.assertTrue(skills["arxiv"].body.startswith("# arXiv"))


if __name__ == "__main__":
    unittest.main()
