"""
Purpose: session storage. SQLite WAL + FTS5 full-text search, stdlib only.

Data flow: Agent appends every message -> messages table -> FTS5 triggers
keep messages_fts in sync -> session_search tool / `mini-hermes search`
query it. System prompt stored once per session row (cache, see prompt_builder).

Key components: Store (connect/schema/append/history/search), FTS5 probe
with LIKE fallback (same idea as real persistence/sqlite/_schema.py:285).
"""

import functools
import logging
import sqlite3
import threading
import time
import uuid
from pathlib import Path



logger = logging.getLogger(__name__)



def _synchronized(fn):
    """One DB op at a time. Needed because agent turns run in worker threads
    (TUI @work thread=True, gateway asyncio.to_thread) while the Store/conn
    is created on the main thread — sqlite conns are not thread-safe."""
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return fn(self, *args, **kwargs)
    return wrapper



SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(
  id TEXT PRIMARY KEY, title TEXT, system_prompt TEXT NOT NULL,
  provider TEXT, model TEXT, source TEXT,
  created_at REAL, updated_at REAL);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,
  role TEXT NOT NULL, content TEXT, tool_call_id TEXT, tool_name TEXT, ts REAL);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
  content, session_id UNINDEXED, role UNINDEXED, tokenize='porter unicode61');
CREATE TRIGGER IF NOT EXISTS trg_fts_ai AFTER INSERT ON messages BEGIN
  INSERT INTO messages_fts(rowid, content, session_id, role)
  VALUES (new.id, new.content, new.session_id, new.role); END;
CREATE TRIGGER IF NOT EXISTS trg_fts_ad AFTER DELETE ON messages BEGIN
  INSERT INTO messages_fts(messages_fts, rowid, content, session_id, role)
  VALUES ('delete', old.id, old.content, old.session_id, old.role); END;
CREATE TRIGGER IF NOT EXISTS trg_fts_au AFTER UPDATE ON messages BEGIN
  INSERT INTO messages_fts(messages_fts, rowid, content, session_id, role)
  VALUES ('delete', old.id, old.content, old.session_id, old.role);
  INSERT INTO messages_fts(rowid, content, session_id, role)
  VALUES (new.id, new.content, new.session_id, new.role); END;
"""



def _sanitize_fts(query: str) -> str:
    """Quote each term, AND-join. Raw user FTS syntax (NEAR:, *) would error."""
    terms = [t.strip('"') for t in query.replace('"', " ").split() if t.strip()]
    return " AND ".join(f'"{t}"' for t in terms) or '""'



class Store:
    """One sqlite file. Single conn, WAL. Methods used by agent/tools/cli."""

    def __init__(self, db_path: Path):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        # check_same_thread=False: conn will be used from TUI/gateway worker
        # threads; _synchronized serializes ops so concurrent use is safe.
        self.conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.fts_ok = self._probe_fts5()
        if self.fts_ok:
            self.conn.executescript(SCHEMA)
        else:
            # Old sqlite without FTS5: same tables minus virtual table/triggers.
            logger.warning("FTS5 unavailable — search falls back to LIKE")
            self.conn.executescript(SCHEMA.split("CREATE VIRTUAL")[0])
        self.conn.commit()



    def _probe_fts5(self) -> bool:
        try:
            self.conn.execute("CREATE VIRTUAL TABLE temp._probe USING fts5(x)")
            self.conn.execute("DROP TABLE temp._probe")
            return True
        except sqlite3.OperationalError:
            return False



    # --- sessions -----------------------------------------------------------

    @_synchronized
    def create_session(self, system_prompt: str, provider: str, model: str, source: str) -> str:
        sid = time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
        now = time.time()
        self.conn.execute(
            "INSERT INTO sessions(id, system_prompt, provider, model, source, created_at, updated_at)"
            " VALUES(?,?,?,?,?,?,?)", (sid, system_prompt, provider, model, source, now, now))
        self.conn.commit()
        return sid



    @_synchronized
    def get_session(self, session_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        return dict(row) if row else None



    @_synchronized
    def list_sessions(self, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            "SELECT id, title, provider, model, source, updated_at FROM sessions"
            " ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]



    # --- messages -----------------------------------------------------------

    @_synchronized
    def append(self, session_id: str, role: str, content: str | None,
               tool_call_id: str | None = None, tool_name: str | None = None) -> None:
        self.conn.execute(
            "INSERT INTO messages(session_id, role, content, tool_call_id, tool_name, ts)"
            " VALUES(?,?,?,?,?,?)", (session_id, role, content, tool_call_id, tool_name, time.time()))
        self.conn.execute("UPDATE sessions SET updated_at=? WHERE id=?", (time.time(), session_id))
        self.conn.commit()



    @_synchronized
    def history(self, session_id: str) -> list[dict]:
        """Messages in OpenAI shape, ready to replay. Tool rows keep their ids."""
        rows = self.conn.execute(
            "SELECT role, content, tool_call_id, tool_name FROM messages"
            " WHERE session_id=? ORDER BY id", (session_id,)).fetchall()
        out = []
        for r in rows:
            msg = {"role": r["role"], "content": r["content"] or ""}
            if r["tool_call_id"]:
                msg["tool_call_id"] = r["tool_call_id"]
            if r["tool_name"]:
                msg["name"] = r["tool_name"]
            out.append(msg)
        return out



    # --- search -------------------------------------------------------------

    @_synchronized
    def search(self, query: str, limit: int = 20) -> list[dict]:
        """FTS5 match with snippet; LIKE fallback if FTS5 missing/broken query."""
        if self.fts_ok:
            try:
                rows = self.conn.execute(
                    "SELECT m.session_id, m.role, snippet(messages_fts, 0, '[', ']', '…', 12) AS snip, m.ts"
                    " FROM messages_fts JOIN messages m ON m.id = messages_fts.rowid"
                    " WHERE messages_fts MATCH ? ORDER BY rank LIMIT ?",
                    (_sanitize_fts(query), limit)).fetchall()
                return [dict(r) for r in rows]
            except sqlite3.OperationalError as exc:
                logger.warning("FTS search failed (%s), LIKE fallback", exc)
        term = f"%{query.strip()}%"
        rows = self.conn.execute(
            "SELECT session_id, role, substr(content,1,160) AS snip, ts FROM messages"
            " WHERE content LIKE ? ORDER BY ts DESC LIMIT ?", (term, limit)).fetchall()
        return [dict(r) for r in rows]
