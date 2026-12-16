"""
Purpose: built-in plugin loading. Plugin = folder with plugin.yaml +
register(ctx). Hardcoded list only — no discovery/entry-points (v1 KISS).

Data flow: load_builtins(cfg, gateway) imports each enabled plugin module,
calls register(ctx) -> plugin registers adapter (and maybe tools) on gateway.

Key components: Ctx, load_builtins(), BUILTIN_PLUGINS.
Mini version of real plugins/ + hermes_cli/plugins_context.py:302,
where telegram already ships as plugins/platforms/telegram/.
"""

import importlib
import logging



logger = logging.getLogger(__name__)
BUILTIN_PLUGINS = {"telegram": "mini_hermes.plugins.telegram.adapter"}



class Ctx:
    """What a plugin may do: register an adapter. Tools registry = stretch."""

    def __init__(self, gateway):
        self.gateway = gateway

    def register_adapter(self, adapter):
        self.gateway.register_adapter(adapter)



def load_builtins(cfg, gateway) -> None:
    """Import + register each enabled built-in plugin. Fail loud on typos."""
    ctx = Ctx(gateway)
    for name in cfg.plugins_enabled:
        module_path = BUILTIN_PLUGINS.get(name)
        if module_path is None:
            raise SystemExit(
                f"unknown plugin '{name}' — built-ins: {sorted(BUILTIN_PLUGINS)} "
                f"(fix plugins.enabled in {cfg.home}/config.yaml)")
        module = importlib.import_module(module_path)
        module.register(ctx)
        logger.info("plugin loaded: %s", name)
