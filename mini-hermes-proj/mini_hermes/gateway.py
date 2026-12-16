"""
Purpose: gateway core. Routes inbound chat messages to Agent sessions and
replies via platform adapters. Telegram is the only adapter v1 (plugin).

Data flow: adapter poll -> handle_inbound(platform, chat, user, text)
-> session_key -> cached Agent -> run_conversation (thread) -> adapter.send.

Key components: BaseAdapter ABC (3 methods), Gateway.
Mini version of real gateway/ + gateway/platforms/base.py:1759
BasePlatformAdapter (connect/send/handle_message). Cut: 25 platforms,
relay, hot-reload, media/approvals machinery.
"""

import asyncio
import logging
from abc import ABC, abstractmethod

from . import agent as agent_mod



logger = logging.getLogger(__name__)



class BaseAdapter(ABC):
    """Platform contract. Implement these 3, nothing else."""

    name = "base"

    @abstractmethod
    async def start(self, on_message) -> None:
        """Begin polling/listening. on_message(platform, chat_id, user_id, text)."""

    @abstractmethod
    async def send(self, chat_id: str, text: str) -> None:
        """Send one text reply to a chat."""

    def allowed(self, user_id: str) -> bool:
        return True   # adapters with allowlists override



class Gateway:
    """Holds adapters + one Agent per session_key. Same Agent serves CLI-less chat."""

    def __init__(self, cfg, runtime, store):
        self.cfg = cfg
        self.runtime = runtime
        self.store = store
        self.adapters: dict[str, BaseAdapter] = {}
        self.agents: dict[str, agent_mod.Agent] = {}



    def register_adapter(self, adapter: BaseAdapter) -> None:
        self.adapters[adapter.name] = adapter
        logger.info("adapter registered: %s", adapter.name)



    def _agent_for(self, session_key: str, platform: str) -> agent_mod.Agent:
        if session_key not in self.agents:
            self.agents[session_key] = agent_mod.new_agent(
                self.cfg, self.runtime, self.store, source=platform)
        return self.agents[session_key]



    async def handle_inbound(self, platform: str, chat_id: str,
                             user_id: str, text: str) -> None:
        """One inbound message -> one reply send. Commands: /new /help."""
        adapter = self.adapters[platform]
        if not adapter.allowed(user_id):
            logger.warning("%s: denied user %s", platform, user_id)
            return
        session_key = f"{platform}:{chat_id}:{user_id}"
        text = (text or "").strip()
        if text.startswith("/new"):
            self.agents.pop(session_key, None)
            await adapter.send(chat_id, "New session started. Send me anything.")
            return
        if text.startswith("/help"):
            await adapter.send(chat_id, "Commands: /new new session · /help this text.\n"
                                        "Otherwise just talk — I answer with tools.")
            return
        agent = self._agent_for(session_key, platform)
        result = await asyncio.to_thread(agent_mod.run_conversation, agent, text)
        await adapter.send(chat_id, result["final_response"])



    async def run(self) -> None:
        """Start all adapters, wait until Ctrl-C."""
        if not self.adapters:
            raise SystemExit("no gateway adapters enabled — check plugins.enabled in config")
        await asyncio.gather(*(a.start(self.handle_inbound) for a in self.adapters.values()))
