"""
Purpose: built-in skills. skills/<category>/<name>/SKILL.md with tiny
frontmatter (name, description). Prompt gets 1-line index; skill_view
tool loads full body on demand (progressive disclosure, same as real).

Data flow: scan_skills() at startup -> index_text() into prompt volatile
tier; view_skill(name) called by tool -> body text to model.

Key components: Skill dataclass, scan_skills(), index_text(), view_skill().
Mini version of real tools/skills_tool.py (skills_list:429, skill_view).
No yaml dep for frontmatter: hand-parse the 2 keys we need.
"""

from dataclasses import dataclass
from pathlib import Path



@dataclass
class Skill:
    name: str
    description: str
    body: str
    path: Path



def _parse_skill_file(path: Path) -> Skill | None:
    """Parse --- frontmatter --- then body. None if no frontmatter/name."""
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end < 0:
        return None
    meta = {}
    for line in text[3:end].splitlines():
        if ":" in line and not line.startswith((" ", "\t")):
            key, value = line.split(":", 1)
            meta[key.strip()] = value.strip().strip("\"'")
    if not meta.get("name"):
        return None
    body = text[end + 4:].strip()   # skip closing --- line
    return Skill(name=meta["name"], description=meta.get("description", ""),
                 body=body, path=path)



def scan_skills(extra_dir: Path | None = None) -> dict[str, Skill]:
    """Package skills/ plus optional user dir (user wins on name clash)."""
    roots = [Path(__file__).parent / "skills"]
    if extra_dir and Path(extra_dir).exists():
        roots.append(Path(extra_dir))
    found: dict[str, Skill] = {}
    for root in roots:
        for md in sorted(root.glob("*/*/SKILL.md")):
            skill = _parse_skill_file(md)
            if skill:
                found[skill.name] = skill
    return found



def index_text(skills: dict[str, Skill]) -> str:
    """One line per skill for the volatile prompt tier."""
    return "\n".join(f"- {s.name}: {s.description}" for s in skills.values())
