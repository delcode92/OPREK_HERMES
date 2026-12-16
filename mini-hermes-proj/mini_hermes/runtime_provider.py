"""
Purpose: resolve ONE usable provider bundle {provider, base_url, api_key,
api_mode, model, source} at use time. "Runtime" = live resolved form,
config.yaml string alone cannot answer endpoint/key/format.

Data flow: resolve_runtime(cfg, explicit...) -> precedence:
explicit args > config.yaml (already in cfg) > env keys > built-in defaults.
Returns dict consumed by agent.py to build the OpenAI client.

Key components: PROVIDERS table, resolve_runtime().
Mini 4-rung version of real hermes_cli/runtime_provider.py:1358 ladder (9 rungs).
Hard rule kept from real code: cloud keys are host-gated — a key for provider
X is never sent to another host (the Ollama-misroute bug family).
"""

import os
from urllib.parse import urlparse



# Built-in provider table: data only, no per-provider code branches.
PROVIDERS = {
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "env": "OPENROUTER_API_KEY", "host": "openrouter.ai"},
    "openai": {"base_url": "https://api.openai.com/v1", "env": "OPENAI_API_KEY", "host": "api.openai.com"},
    "anthropic": {"base_url": "https://api.anthropic.com/v1", "env": "ANTHROPIC_API_KEY", "host": "api.anthropic.com"},
    "custom": {"base_url": None, "env": None, "host": None},
}



def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower()



def resolve_runtime(cfg, *, provider=None, api_key=None, base_url=None, model=None) -> dict:
    """Resolve provider bundle. Fail loud (SystemExit) on unusable input."""
    provider = (provider or cfg.provider or "openrouter").lower()
    base_url = base_url or cfg.base_url
    model = model or cfg.model
    source = "explicit" if (api_key or base_url or provider != cfg.provider) else "config"

    if provider not in PROVIDERS:
        raise SystemExit(
            f"unknown provider '{provider}' — use one of {sorted(PROVIDERS)} "
            f"(edit model.provider in {cfg.home}/config.yaml)")

    spec = PROVIDERS[provider]
    expected_host = spec["host"]

    # --- base_url resolution -------------------------------------------------
    if not base_url:
        if not spec["base_url"]:
            raise SystemExit(
                f"provider 'custom' needs a base_url — pass --base-url "
                f"or set model.base_url in {cfg.home}/config.yaml")
        base_url = spec["base_url"]

    # --- host gate: refuse to send provider X's endpoint mismatch -----------
    # Explicit path needs BOTH a matching host and (below) a key.
    # e.g. --base-url https://openrouter.ai/... with provider openai = error,
    # never silently reroute to the config-default provider.
    if expected_host and _host(base_url) != expected_host:
        raise SystemExit(
            f"base_url host '{_host(base_url)}' does not match provider "
            f"'{provider}' (expected {expected_host}) — fix --provider/--base-url")

    # --- api_key resolution ----------------------------------------------------
    if not api_key:
        env_name = spec["env"]
        api_key = os.environ.get(env_name) if env_name else None
        if env_name:
            source = "env" if api_key else source
    if not api_key:
        if provider == "custom" and _host(base_url) in ("localhost", "127.0.0.1"):
            api_key = "local-no-key-required"   # local servers (ollama etc.) need no key
        else:
            env_name = spec["env"] or "the provider key env var"
            raise SystemExit(
                f"no API key for provider '{provider}' — set {env_name} "
                f"in {cfg.home}/.env or pass --api-key")

    return {
        "provider": provider,
        "base_url": base_url.rstrip("/"),
        "api_key": api_key,
        "api_mode": "chat_completions",   # only mode v1; anthropic via OpenAI-compat endpoint
        "model": model,
        "source": source,
    }
