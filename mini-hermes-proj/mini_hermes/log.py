"""
Purpose: tail-able file logging. One log file, console + file.

Data flow: setup_logging() called once at startup (cli/gateway entry) ->
all modules use logging.getLogger(__name__) -> ~/.mini-hermes/logs/mini.log.

Key components: setup_logging(home) only. No custom formatters/handlers zoo.
"""

import logging
import sys
from pathlib import Path



def setup_logging(home: Path, console: bool = True) -> None:
    """File logging always; console too unless console=False (TUI mode —
    stderr prints would corrupt the full-screen UI, file still tail-able)."""
    log_dir = Path(home) / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    file_handler = logging.FileHandler(log_dir / "mini.log", encoding="utf-8")
    file_handler.setFormatter(fmt)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()
    root.addHandler(file_handler)
    if console:
        console_handler = logging.StreamHandler(sys.stderr)
        console_handler.setFormatter(fmt)
        root.addHandler(console_handler)
    logging.getLogger("mini_hermes").info("mini-hermes start (log=%s)", log_dir / "mini.log")
