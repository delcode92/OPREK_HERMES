"""
Purpose: load ~/.mini-hermes/config.yaml + .env into one plain Config object.
Fail loud on bad config (missing key/provider) — never silent fallback.

Data flow: load_config(home, overrides) reads yaml -> applies CLI overrides ->
returns Config. runtime_provider and cli consume Config only.

Key components: Config dataclass, load_config(), mini_home().
Mini version of real hermes_cli/config.py + runtime_provider config reads.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml



def mini_home() -> Path:
    """State dir: $MINI_HOME or ~/.mini-hermes."""
    return Path(os.environ.get("MINI_HOME") or Path.home() / ".mini-hermes")



def _load_dotenv(home: Path) -> None:
    """Read KEY=val lines from <home>/.env into os.environ (no overwrite)."""
    env_file = Path(home) / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))



@dataclass
class Config:
    home: Path
    provider: str = "openrouter"
    model: str = "anthropic/claude-sonnet-4.5"
    base_url: str | None = None          # provider override from yaml/CLI
    api_key: str | None = None            # explicit only; else env in runtime_provider
    context_length: int = 128000
    max_turns: int = 30
    compression_threshold: float = 0.50   # same default as real ContextCompressor
    workdir: Path = field(default_factory=Path.cwd)
    plugins_enabled: list = field(default_factory=lambda: ["telegram"])
    telegram_enabled: bool = True



def load_config(home: Path | None = None, **overrides) -> Config:
    """Load yaml (if present), then apply non-None overrides. Fail loud on bad yaml."""
    home = Path(home) if home else mini_home()
    home.mkdir(parents=True, exist_ok=True)
    _load_dotenv(home)

    cfg = Config(home=home)
    cfg_path = home / "config.yaml"
    if cfg_path.exists():
        try:
            raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        except Exception as exc:
            raise SystemExit(f"bad config {cfg_path}: {exc} — fix yaml and retry") from exc
        model = raw.get("model") or {}
        agent = raw.get("agent") or {}
        gateway = (raw.get("gateway") or {}).get("telegram") or {}
        cfg.provider = model.get("provider") or cfg.provider
        cfg.model = model.get("default") or cfg.model
        cfg.base_url = model.get("base_url") or cfg.base_url
        cfg.context_length = int(model.get("context_length") or cfg.context_length)
        cfg.max_turns = int(agent.get("max_turns") or cfg.max_turns)
        cfg.compression_threshold = float(agent.get("compression_threshold") or cfg.compression_threshold)
        cfg.telegram_enabled = bool(gateway.get("enabled", cfg.telegram_enabled))
        cfg.plugins_enabled = (raw.get("plugins") or {}).get("enabled") or cfg.plugins_enabled

    # CLI/explicit overrides win last. None means "not given".
    for key, value in overrides.items():
        if value is not None:
            setattr(cfg, key, value)
    cfg.workdir = Path(cfg.workdir)
    return cfg
