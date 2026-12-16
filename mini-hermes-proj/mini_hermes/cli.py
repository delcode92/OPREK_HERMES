"""
Purpose: entrypoint. 4 commands: chat (one-shot or REPL), gateway
(telegram daemon), resume REPL, search/sessions over sqlite FTS5.

Data flow: main() -> load_config + setup_logging -> resolve_runtime ->
Store -> Agent (new/resume) or Gateway -> run_conversation loop.

Key components: main(), cmd_chat/gateway/search.
Mini version of real cli.py HermesCLI (16 mixins, gateway-proxy) — here
CLI runs the agent in-process directly. Gateway command = telegram daemon.
"""

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from . import agent as agent_mod
from .config import load_config, mini_home
from .log import setup_logging
from .runtime_provider import resolve_runtime
from .store import Store



logger = logging.getLogger(__name__)
DB_NAME = "mini.db"



def _setup(args, console: bool = True) -> tuple:
    """Shared startup: config (with CLI overrides) + logging + runtime + store.
    console=False for TUI (stderr would corrupt the screen)."""
    cfg = load_config(
        provider=getattr(args, "provider", None),
        model=getattr(args, "model", None),
        base_url=getattr(args, "base_url", None),
        api_key=getattr(args, "api_key", None),
        workdir=Path.cwd(),
    )
    setup_logging(cfg.home, console=console)
    runtime = resolve_runtime(cfg, provider=args.provider, api_key=args.api_key,
                              base_url=args.base_url, model=args.model)
    store = Store(cfg.home / DB_NAME)
    return cfg, runtime, store



def _repl(agent) -> None:
    """Interactive loop: type message, get answer, Ctrl-C/D exits."""
    print(f"mini-hermes session {agent.session_id} model={agent.runtime['model']}")
    print("type a message (empty line or Ctrl-D to quit)")
    while True:
        try:
            line = input("\n› ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nbye")
            return
        if not line:
            continue
        result = agent_mod.run_conversation(agent, line)
        print(f"\n{result['final_response']}")



def cmd_chat(args) -> None:
    cfg, runtime, store = _setup(args)
    if args.resume:
        agent = agent_mod.resume_agent(cfg, runtime, store, args.resume)
    else:
        agent = agent_mod.new_agent(cfg, runtime, store, source="cli")
    prompt = " ".join(args.prompt).strip()
    if prompt:
        result = agent_mod.run_conversation(agent, prompt)
        print(result["final_response"])
        print(f"\n[session {result['session_id']} · {result['api_calls']} api call(s)]",
              file=sys.stderr)
    else:
        _repl(agent)



def cmd_tui(args) -> None:
    """Full-screen TUI. Lazy textual import — missing dep fails loud with fix."""
    try:
        from .tui import run_tui
    except ImportError as exc:
        raise SystemExit(
            "textual not installed — run: pip install 'mini-hermes[tui]' "
            f"(or append textual to your venv) [{exc}]") from exc
    cfg, runtime, store = _setup(args, console=False)
    if args.resume:
        agent = agent_mod.resume_agent(cfg, runtime, store, args.resume)
    else:
        agent = agent_mod.new_agent(cfg, runtime, store, source="tui")
    run_tui(agent, cfg, runtime, store)



def cmd_gateway(args) -> None:
    """Telegram daemon: load built-in plugins, run gateway until Ctrl-C."""
    from .gateway import Gateway
    from .plugins import load_builtins

    cfg, runtime, store = _setup(args)
    if not cfg.telegram_enabled and "telegram" in cfg.plugins_enabled:
        logger.info("telegram disabled in config gateway.telegram.enabled")
        cfg.plugins_enabled = [p for p in cfg.plugins_enabled if p != "telegram"]
    gateway = Gateway(cfg, runtime, store)
    load_builtins(cfg, gateway)
    try:
        asyncio.run(gateway.run())
    except KeyboardInterrupt:
        print("\ngateway stopped")



def cmd_search(args) -> None:
    cfg = load_config()
    store = Store(cfg.home / DB_NAME)
    for hit in store.search(args.query, limit=args.limit):
        print(f"[{hit['session_id']}] ({hit['role']}) {hit['snip']}")



def cmd_sessions(args) -> None:
    cfg = load_config()
    store = Store(cfg.home / DB_NAME)
    for row in store.list_sessions():
        print(f"{row['id']}  {row['source'] or '?'}  {row['model'] or '?'}  "
              f"{row['updated_at']:.0f}  {row['title'] or ''}")



def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="mini-hermes", description="compact mini Hermes")
    parser.add_argument("--provider", help="openrouter|openai|anthropic|custom")
    parser.add_argument("--model", help="model id for the provider")
    parser.add_argument("--base-url", help="custom/OpenAI-compatible endpoint")
    parser.add_argument("--api-key", help="explicit api key (prefer .env)")
    sub = parser.add_subparsers(dest="cmd")

    p_chat = sub.add_parser("chat", help="chat (one-shot prompt or REPL)")
    p_chat.add_argument("prompt", nargs="*", help="one-shot prompt; omit for REPL")
    p_chat.add_argument("--resume", metavar="SESSION_ID", help="resume saved session")
    p_chat.set_defaults(func=cmd_chat)

    p_tui = sub.add_parser("tui", help="full-screen TUI (needs: pip install mini-hermes[tui])")
    p_tui.add_argument("--resume", metavar="SESSION_ID", help="resume saved session")
    p_tui.set_defaults(func=cmd_tui)

    p_gw = sub.add_parser("gateway", help="run telegram gateway daemon")
    p_gw.set_defaults(func=cmd_gateway)

    p_search = sub.add_parser("search", help="FTS5 search past messages")
    p_search.add_argument("query")
    p_search.add_argument("--limit", type=int, default=20)
    p_search.set_defaults(func=cmd_search)

    p_sess = sub.add_parser("sessions", help="list sessions")
    p_sess.set_defaults(func=cmd_sessions)

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return
    # provider/model/base_url/api_key are global flags before subcommand;
    # subparsers above don't redefine them, values already on args.
    args.func(args)



if __name__ == "__main__":
    main()
