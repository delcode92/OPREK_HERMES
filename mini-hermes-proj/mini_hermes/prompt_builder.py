"""
Purpose: build the system prompt ONCE per session, in 3 tiers.

Data flow: build_system_prompt() at session create -> stored in
sessions.system_prompt -> replayed byte-identical every turn (provider
prefix-cache hits). Resume loads stored text, never rebuilds.

Key components: build_system_prompt(cfg, skills_index).
Mini copy of real agent/system_prompt.py:774 build_system_prompt_parts()
tiers: stable (identity+guidance) / context (project file) / volatile
(skills index, timestamp, cwd). Ephemeral per-call notes never enter here.
"""

import socket
from pathlib import Path



STABLE = """You are Mini Hermes, a compact coding agent.
Use the tools provided to read files, run commands, and make real changes.
Prefer acting over describing. When a tool result answers the question,
finish with a concise final answer. If a command fails, read the error
and try a different approach instead of repeating the same one."""

CONTEXT_FILE_CAP = 4000   # chars of AGENTS.md/CLAUDE.md injected, keep prompt small



def build_system_prompt(workdir: Path, skills_index: str) -> str:
    """Assemble stable + context + volatile. Called once per session only."""
    parts = [STABLE]

    # Context tier: project instructions file if the user has one.
    for name in ("AGENTS.md", "CLAUDE.md"):
        candidate = Path(workdir) / name
        if candidate.exists():
            text = candidate.read_text(encoding="utf-8", errors="replace")[:CONTEXT_FILE_CAP]
            parts.append(f"# Project instructions ({name})\n{text}")
            break

    # Volatile tier: changes allowed between sessions without touching prefix.
    volatile = []
    if skills_index:
        volatile.append(f"# Skills (load full text with skill_view)\n{skills_index}")
    volatile.append(f"cwd: {workdir}\nhost: {socket.gethostname()}")
    parts.append("\n".join(volatile))
    return "\n\n".join(p.strip() for p in parts if p.strip())
