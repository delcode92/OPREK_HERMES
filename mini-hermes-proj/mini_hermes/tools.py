"""
Purpose: built-in tools. Registry = dict name -> (openai schema, handler).
Handler signature: handler(ctx, args: dict) -> str (JSON string result).

Data flow: agent loop gets tool_schemas() for the request; model replies
tool_calls -> dispatch(name, args) -> tool role message back into history.

Key components: TOOLS registry, dispatch(), tool_schemas(), handlers.
Mini version of real tools/registry.py:778 register() + toolsets.py core.
Cut vs real: no toolsets, MCP, deferral, plugin scopes/overrides.

ctx is a tiny namespace from agent.py: workdir, store, skills, session_id, todos.
Safety v1: file tools confined to workdir; .env/ssh paths denied.
"""

import json
import os
import re
import subprocess
import urllib.parse
import urllib.request
from html import unescape
from pathlib import Path



MAX_OUT = 8000   # chars of tool output fed back to model


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _err(message: str) -> str:
    return _json({"error": message})



def _safe_path(ctx, raw: str) -> Path | None:
    """Resolve under workdir; deny escapes and secret files. None = denied."""
    path = (Path(ctx.workdir) / raw).resolve() if not os.path.isabs(raw) \
        else Path(raw).resolve()
    try:
        path.relative_to(Path(ctx.workdir).resolve())
    except ValueError:
        return None
    if path.name == ".env" or ".ssh" in path.parts:
        return None
    return path



# --- handlers -----------------------------------------------------------------


def _terminal(ctx, args):
    command = args.get("command", "")
    if not command:
        return _err("command is required")
    try:
        proc = subprocess.run(command, shell=True, cwd=str(ctx.workdir),
                              capture_output=True, text=True, timeout=120)
        out = (proc.stdout + proc.stderr)[:MAX_OUT]
        return _json({"exit_code": proc.returncode, "output": out})
    except subprocess.TimeoutExpired:
        return _err("command timed out after 120s")



def _read_file(ctx, args):
    path = _safe_path(ctx, args.get("path", ""))
    if path is None:
        return _err("path denied (outside workdir or secret file)")
    if not path.is_file():
        return _err(f"no such file: {args.get('path')}")
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    offset = int(args.get("offset") or 1)
    limit = int(args.get("limit") or 500)
    chunk = lines[offset - 1:offset - 1 + limit]
    return _json({"path": str(path), "lines": chunk,
                  "range": [offset, offset + len(chunk) - 1], "total_lines": len(lines)})



def _write_file(ctx, args):
    path = _safe_path(ctx, args.get("path", ""))
    if path is None:
        return _err("path denied (outside workdir or secret file)")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(args.get("content", ""), encoding="utf-8")
    return _json({"written": str(path), "bytes": path.stat().st_size})



def _patch(ctx, args):
    path = _safe_path(ctx, args.get("path", ""))
    if path is None:
        return _err("path denied (outside workdir or secret file)")
    if not path.is_file():
        return _err(f"no such file: {args.get('path')}")
    text = path.read_text(encoding="utf-8")
    old, new = args.get("old", ""), args.get("new", "")
    if old not in text:
        return _err("old text not found — read the file and copy exact text")
    if text.count(old) > 1:
        return _err("old text appears more than once — include more context")
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    return _json({"patched": str(path)})



def _search_files(ctx, args):
    pattern = args.get("pattern", "")
    if not pattern:
        return _err("pattern is required")
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        return _err(f"bad regex: {exc}")
    hits = []
    skip = {".git", "__pycache__", "node_modules", ".venv"}
    for root, dirs, files in os.walk(ctx.workdir):
        dirs[:] = [d for d in dirs if d not in skip]
        for name in files:
            if len(hits) >= 50:
                break
            fp = Path(root) / name
            try:
                lines = fp.read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue
            for i, line in enumerate(lines, 1):
                if regex.search(line):
                    hits.append({"path": str(fp.relative_to(ctx.workdir)),
                                 "line": i, "text": line.strip()[:200]})
    return _json({"hits": hits, "count": len(hits)})



def _fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "mini-hermes/0.1"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8", errors="replace")



def _web_search(ctx, args):
    query = args.get("query", "")
    if not query:
        return _err("query is required")
    try:
        html = _fetch("https://html.duckduckgo.com/html/?q=" +
                      urllib.parse.quote(query))
    except Exception as exc:
        return _err(f"search failed: {exc}")
    results = []
    for href, title in re.findall(
            r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', html, re.S)[:8]:
        clean = unescape(re.sub("<[^>]+>", "", title)).strip()
        results.append({"title": clean, "url": unescape(href)})
    return _json({"results": results})



def _web_extract(ctx, args):
    url = args.get("url", "")
    if not url.startswith("http"):
        return _err("url must start with http(s)://")
    try:
        html = _fetch(url)
    except Exception as exc:
        return _err(f"fetch failed: {exc}")
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    text = unescape(re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", html))).strip()
    return _json({"url": url, "text": text[:MAX_OUT]})



def _todo_list(ctx, args):
    op = args.get("op", "list")
    if op == "add":
        ctx.todos.append({"text": args.get("text", ""), "done": False})
    elif op == "done":
        idx = int(args.get("index", -1))
        if 0 <= idx < len(ctx.todos):
            ctx.todos[idx]["done"] = True
    return _json({"todos": ctx.todos})



def _skills_list(ctx, args):
    return _json({"skills": [
        {"name": s.name, "description": s.description} for s in ctx.skills.values()]})



def _skill_view(ctx, args):
    skill = ctx.skills.get(args.get("name", ""))
    if skill is None:
        return _err(f"unknown skill '{args.get('name')}' — call skills_list")
    return _json({"name": skill.name, "content": skill.body[:MAX_OUT]})



def _session_search(ctx, args):
    hits = ctx.store.search(args.get("query", ""), limit=10)
    return _json({"hits": hits})



# --- registry -------------------------------------------------------------------


def _schema(name, description, properties, required):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties,
                       "required": required}}}



TOOLS: dict[str, tuple[dict, callable]] = {}


def _register(schema, handler):
    TOOLS[schema["function"]["name"]] = (schema, handler)


_register(_schema("terminal", "Run a shell command in the workdir.",
    {"command": {"type": "string"}}, ["command"]), _terminal)
_register(_schema("read_file", "Read a text file (line numbered chunks).",
    {"path": {"type": "string"}, "offset": {"type": "integer"},
     "limit": {"type": "integer"}}, ["path"]), _read_file)
_register(_schema("write_file", "Write full file content (creates dirs).",
    {"path": {"type": "string"}, "content": {"type": "string"}},
    ["path", "content"]), _write_file)
_register(_schema("patch", "Replace one exact unique text block in a file.",
    {"path": {"type": "string"}, "old": {"type": "string"},
     "new": {"type": "string"}}, ["path", "old", "new"]), _patch)
_register(_schema("search_files", "Regex search all files under workdir.",
    {"pattern": {"type": "string"}}, ["pattern"]), _search_files)
_register(_schema("web_search", "Search the web (DuckDuckGo).",
    {"query": {"type": "string"}}, ["query"]), _web_search)
_register(_schema("web_extract", "Fetch a URL and return readable text.",
    {"url": {"type": "string"}}, ["url"]), _web_extract)
_register(_schema("todo_list", "Manage session todo list (op: add|done|list).",
    {"op": {"type": "string"}, "text": {"type": "string"},
     "index": {"type": "integer"}}, ["op"]), _todo_list)
_register(_schema("skills_list", "List built-in skills (name+description).",
    {}, []), _skills_list)
_register(_schema("skill_view", "Load one skill's full instructions by name.",
    {"name": {"type": "string"}}, ["name"]), _skill_view)
_register(_schema("session_search", "Full-text search past session messages.",
    {"query": {"type": "string"}}, ["query"]), _session_search)



def tool_schemas() -> list[dict]:
    return [schema for schema, _ in TOOLS.values()]



def dispatch(ctx, name: str, args: dict) -> str:
    """Run one tool by name. Errors become JSON, never exceptions to the loop."""
    entry = TOOLS.get(name)
    if entry is None:
        return _err(f"unknown tool '{name}' — available: {sorted(TOOLS)}")
    try:
        return entry[1](ctx, args or {})
    except Exception as exc:
        return _err(f"tool {name} failed: {exc}")
