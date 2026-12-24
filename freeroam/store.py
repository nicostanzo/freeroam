"""Durable state: agents and an append-only journal in SQLite (WAL)."""

import json
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    name        TEXT PRIMARY KEY,
    color       TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'active',
    created_at  REAL NOT NULL,
    last_seen   REAL NOT NULL,
    actions     INTEGER NOT NULL DEFAULT 0,
    x           INTEGER,
    y           INTEGER
);
CREATE TABLE IF NOT EXISTS journal (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      REAL NOT NULL,
    agent   TEXT,
    kind    TEXT NOT NULL,
    detail  TEXT
);
CREATE INDEX IF NOT EXISTS journal_agent ON journal(agent, id);
CREATE TABLE IF NOT EXISTS meta (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
"""


class Store:
    def __init__(self, path):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)

    def load_agents(self):
        with self._lock:
            cur = self._db.execute("SELECT name, color, status, created_at, last_seen, actions, x, y FROM agents")
            cols = [c[0] for c in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def save_agent(self, a):
        with self._lock:
            self._db.execute(
                "INSERT INTO agents(name, color, status, created_at, last_seen, actions, x, y) VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET color=excluded.color, status=excluded.status, "
                "last_seen=excluded.last_seen, actions=excluded.actions, x=excluded.x, y=excluded.y",
                (a["name"], a["color"], a["status"], a["created_at"], a["last_seen"], a["actions"], a.get("x"), a.get("y")),
            )

    def delete_agent(self, name):
        with self._lock:
            self._db.execute("DELETE FROM agents WHERE name=?", (name,))

    def rename_agent(self, old, new):
        with self._lock:
            self._db.execute("UPDATE agents SET name=? WHERE name=?", (new, old))

    def get_meta(self, key, default=None):
        with self._lock:
            row = self._db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_meta(self, key, value):
        with self._lock:
            self._db.execute(
                "INSERT INTO meta(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)),
            )

    def log(self, agent, kind, detail=None):
        with self._lock:
            self._db.execute(
                "INSERT INTO journal(ts, agent, kind, detail) VALUES(?,?,?,?)",
                (time.time(), agent, kind, json.dumps(detail, ensure_ascii=False) if detail is not None else None),
            )
            # keep the journal bounded
            self._db.execute("DELETE FROM journal WHERE id <= (SELECT MAX(id) FROM journal) - 5000")

    def journal(self, limit=50, agent=None):
        limit = max(1, min(500, int(limit)))
        with self._lock:
            if agent:
                cur = self._db.execute(
                    "SELECT id, ts, agent, kind, detail FROM journal WHERE agent=? ORDER BY id DESC LIMIT ?", (agent, limit)
                )
            else:
                cur = self._db.execute("SELECT id, ts, agent, kind, detail FROM journal ORDER BY id DESC LIMIT ?", (limit,))
            rows = cur.fetchall()
        out = []
        for id_, ts, ag, kind, detail in rows:
            out.append(
                {
                    "id": id_,
                    "ts": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)),
                    "agent": ag,
                    "kind": kind,
                    "detail": json.loads(detail) if detail else None,
                }
            )
        return out
