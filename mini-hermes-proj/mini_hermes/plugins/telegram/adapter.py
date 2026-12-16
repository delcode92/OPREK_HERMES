"""
Purpose: Telegram adapter (built-in plugin). Long-polling bot that forwards
text messages to gateway.handle_inbound and sends replies back.

Data flow: Telegram update -> _on_message -> on_message callback (gateway)
-> agent reply -> send() with 4096-char split (Telegram message limit).

Key components: TelegramAdapter(BaseAdapter), register(ctx).
Mini version of real plugins/platforms/telegram/adapter.py:412
TelegramAdapter on BasePlatformAdapter. Cut: media, topics, streaming
edits, flood/ingress machinery — text + allowlist only.
"""

import logging
import os

from mini_hermes.gateway import BaseAdapter



logger = logging.getLogger(__name__)
TG_MAX = 4096



def _split(text: str) -> list[str]:
    """Split long replies at Telegram's 4096 limit, preferring newline cuts."""
    chunks, rest = [], text or "(empty reply)"
    while len(rest) > TG_MAX:
        cut = rest.rfind("\n", 0, TG_MAX)
        if cut < TG_MAX // 2:
            cut = TG_MAX
        chunks.append(rest[:cut])
        rest = rest[cut:].lstrip("\n")
    chunks.append(rest)
    return chunks



class TelegramAdapter(BaseAdapter):
    name = "telegram"

    def __init__(self, token: str, allowed_users: str = ""):
        self.token = token
        self.allowed_ids = {u.strip() for u in allowed_users.split(",") if u.strip()}
        self._app = None

    def allowed(self, user_id: str) -> bool:
        return bool(self.allowed_ids) and str(user_id) in self.allowed_ids



    async def start(self, on_message) -> None:
        """Build the bot app, wire text handler -> gateway, poll forever."""
        from telegram import Update
        from telegram.ext import Application, CommandHandler, MessageHandler, filters

        self._app = Application.builder().token(self.token).build()

        async def _on_text(update: Update, context) -> None:
            msg = update.effective_message
            user = update.effective_user
            if msg and msg.text and user:
                await on_message("telegram", str(msg.chat_id), str(user.id), msg.text)

        async def _on_cmd(update: Update, context) -> None:
            # /new and /help handled by gateway text path; forward as text.
            await _on_text(update, context)

        self._app.add_handler(CommandHandler(["new", "help"], _on_cmd))
        self._app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, _on_text))
        logger.info("telegram polling started (allowed=%s)", sorted(self.allowed_ids))
        async with self._app:   # initialize() + shutdown()
            await self._app.start()
            await self._app.updater.start_polling()
            try:
                await asyncio_stop_never()
            finally:
                await self._app.updater.stop()
                await self._app.stop()

    async def send(self, chat_id: str, text: str) -> None:
        """Send reply (split >4096). Needs a started app (gateway running)."""
        if self._app is None:
            logger.warning("telegram send before start, dropped: %s", text[:80])
            return
        for chunk in _split(text):
            await self._app.bot.send_message(chat_id=int(chat_id), text=chunk)



async def asyncio_stop_never() -> None:
    """Block forever until cancelled (Ctrl-C / gather cancel)."""
    import asyncio
    await asyncio.Event().wait()



def register(ctx) -> None:
    """Plugin entry: read env, fail loud without token, register adapter."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if not token:
        raise SystemExit(
            "TELEGRAM_BOT_TOKEN not set — get one from @BotFather and put it "
            "in ~/.mini-hermes/.env (or disable telegram in config)")
    allowed = os.environ.get("TELEGRAM_ALLOWED_USERS", "")
    if not allowed:
        logger.warning("TELEGRAM_ALLOWED_USERS empty — adapter will deny everyone")
    ctx.register_adapter(TelegramAdapter(token, allowed))
