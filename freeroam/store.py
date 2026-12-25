"""Durable state: agents, a hash-chained privacy-minded journal, and meta in SQLite (WAL).

Privacy/GDPR defaults:
- detail minimization (FREEROAM_LOG_DETAIL=minimal, default): free text, element names,
  targets, plugin params and errors are not stored verbatim;
- retention (FREEROAM_RETENTION_DAYS, default 30): old journal rows are purged
  automatically (0 disables automatic deletion);
- each new journal row is linked to the previous one by a SHA-256 hash chain;
- store.erase() implements the right to erasure and re-seals the chain;
- store.export_data() returns everything for access/portability.
"""

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from urllib.parse import urlparse

MAX_ROWS = 5000
GENESIS = "GENESIS"
PRIVACY_SCHEMA = "2"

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
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          REAL NOT NULL,
    agent       TEXT,
    kind        TEXT NOT NULL,
    detail      TEXT,
    prev_hash   TEXT,
    hash        TEXT
);
CREATE INDEX IF NOT EXISTS journal_agent ON journal(agent, id);
CREATE TABLE IF NOT EXISTS meta (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
"""


def _canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class Store:
    def __init__(self, path, retention_days=None, detail_mode=None):
        self._lock = threading.Lock()
        self._purging = False
        self._head = None  # (last_hash, last_id) cache; None = read from the database
        self._purge_checked = 0.0
        if retention_days is None:
            raw = os.environ.get("FREEROAM_RETENTION_DAYS", "30").strip()
            try:
                retention_days = int(raw)
            except ValueError:
                retention_days = 30
        self.retention_days = max(0, int(retention_days))  # 0 = keep until erased
        if detail_mode is None:
            detail_mode = os.environ.get("FREEROAM_LOG_DETAIL", "minimal").strip().lower()
        self.detail_mode = detail_mode if detail_mode in ("minimal", "full") else "minimal"
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute("PRAGMA secure_delete=ON")  # overwrite deleted text, not just unlink it
        self._db.executescript(SCHEMA)
        cols = {row[1] for row in self._db.execute("PRAGMA table_info(journal)")}
        with self._lock:
            if "prev_hash" not in cols:
                self._db.execute("ALTER TABLE journal ADD COLUMN prev_hash TEXT")
            if "hash" not in cols:
                self._db.execute("ALTER TABLE journal ADD COLUMN hash TEXT")
        self._migrate_privacy()
        self._maybe_purge()

    def close(self):
        with self._lock:
            try:
                self._db.close()
            except Exception:
                pass

    # ------------------------------------------------------------ agents (unchanged API)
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

    # ------------------------------------------------------------ meta
    def get_meta(self, key, default=None):
        with self._lock:
            row = self._db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_meta(self, key, value):
        with self._lock:
            self._set_meta_locked(key, value)

    def _set_meta_locked(self, key, value):
        self._db.execute(
            "INSERT INTO meta(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )

    # ------------------------------------------------------------ privacy: minimization
    _SAFE_NAME = re.compile(r"^[A-Za-z0-9 ._-]{1,40}$")

    def _min_text(self, value):
        s = str(value)
        return {"redacted": True, "chars": len(s)}

    def _min_path(self, value):
        if not isinstance(value, str):
            return value
        v = value.strip()
        if "://" in v:
            try:
                u = urlparse(v)
                return {"kind": "url", "scheme": u.scheme, "host": u.hostname or ""}
            except Exception:
                return {"kind": "url"}
        if self._SAFE_NAME.match(v):  # known folder or app name (notepad, downloads...)
            return v
        return {"kind": "folder" if os.path.isdir(v) else "local_path"}  # hides user names and paths

    def _min_detail(self, obj, key=None):
        """Minimize personal data in a log detail object (recursive)."""
        if isinstance(obj, dict):
            out = {}
            for k, v in obj.items():
                if k in ("text", "error"):
                    out[k] = self._min_text(v) if isinstance(v, str) else v
                elif k == "value":
                    out[k] = self._min_text(v) if isinstance(v, str) else v
                elif k == "element":
                    out[k] = self._min_text(v) if isinstance(v, str) else v
                elif k in ("target", "opened"):
                    out[k] = self._min_path(v)
                elif k == "params":
                    if isinstance(v, dict):
                        out[k] = {"keys": sorted(str(x) for x in v.keys())}
                    elif v is not None:
                        out[k] = self._min_text(v)
                else:
                    out[k] = self._min_detail(v, k)
            return out
        if isinstance(obj, list):
            return [self._min_detail(x) for x in obj]
        return obj

    def _minimize(self, detail):
        if self.detail_mode != "minimal" or detail is None:
            return detail
        return self._min_detail(detail)

    def _migrate_privacy(self):
        """One-time cleanup of legacy rows written before minimization existed."""
        if self.detail_mode != "minimal" or self.get_meta("privacy_schema") == PRIVACY_SCHEMA:
            return
        with self._lock:
            rows = self._db.execute("SELECT id, detail FROM journal WHERE detail IS NOT NULL").fetchall()
            for rid, raw in rows:
                try:
                    obj = json.loads(raw)
                except Exception:
                    continue
                self._db.execute("UPDATE journal SET detail=? WHERE id=?",
                                 (json.dumps(self._minimize(obj), ensure_ascii=False), rid))
            self._set_meta_locked("privacy_schema", PRIVACY_SCHEMA)
            self._scrub_locked()

    def _scrub_locked(self):
        """Rebuild the database file and empty the WAL so erased/minimized text is gone from disk."""
        self._head = None
        try:
            self._db.execute("VACUUM")
            self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception:
            pass

    # ------------------------------------------------------------ privacy: hash chain
    @staticmethod
    def _row_hash(rid, ts, agent, kind, detail, prev):
        payload = _canonical([rid, ts, agent, kind, detail, prev])
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _anchor_locked(self):
        row = self._db.execute("SELECT value FROM meta WHERE key='audit_anchor'").fetchone()
        return row[0] if row else GENESIS

    def _last_hash_locked(self):
        row = self._db.execute("SELECT hash FROM journal WHERE hash IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
        return row[0] if row else self._anchor_locked()

    def _head_locked(self):
        """(last_hash, last_id) from memory, loaded from the database once."""
        if self._head is None:
            row = self._db.execute(
                "SELECT hash, id FROM journal WHERE hash IS NOT NULL ORDER BY id DESC LIMIT 1"
            ).fetchone()
            self._head = (row[0], row[1]) if row else (self._anchor_locked(), 0)
        return self._head

    def _trim_prefix_locked(self, cutoff_id):
        """Delete journal rows with id <= cutoff_id, keeping the chain verifiable."""
        last = self._db.execute(
            "SELECT hash FROM journal WHERE id <= ? AND hash IS NOT NULL ORDER BY id DESC LIMIT 1", (cutoff_id,)
        ).fetchone()
        deleted = self._db.execute("DELETE FROM journal WHERE id <= ?", (cutoff_id,)).rowcount
        if last:
            self._set_meta_locked("audit_anchor", last[0])
        return deleted

    def _reseal_locked(self):
        """Recompute hashes of the remaining chained rows (used after erasure)."""
        rows = self._db.execute(
            "SELECT id, ts, agent, kind, detail FROM journal WHERE hash IS NOT NULL ORDER BY id"
        ).fetchall()
        prev = self._anchor_locked()
        for rid, ts, agent, kind, detail in rows:
            h = self._row_hash(rid, ts, agent, kind, detail, prev)
            self._db.execute("UPDATE journal SET prev_hash=?, hash=? WHERE id=?", (prev, h, rid))
            prev = h
        return len(rows)

    # ------------------------------------------------------------ privacy: logging
    def log(self, agent, kind, detail=None, _skip_maintenance=False):
        detail = self._minimize(detail) if detail is not None else None
        detail_json = json.dumps(detail, ensure_ascii=False) if detail is not None else None
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                ts = time.time()
                prev, _ = self._head_locked()
                cur = self._db.execute(
                    "INSERT INTO journal(ts, agent, kind, detail, prev_hash) VALUES(?,?,?,?,?)",
                    (ts, agent, kind, detail_json, prev),
                )
                rid = cur.lastrowid
                h = self._row_hash(rid, ts, agent, kind, detail_json, prev)
                self._db.execute("UPDATE journal SET hash=? WHERE id=?", (h, rid))
                if rid > MAX_ROWS:
                    self._trim_prefix_locked(rid - MAX_ROWS)
                self._db.execute("COMMIT")
                self._head = (h, rid)
            except Exception:
                self._db.execute("ROLLBACK")
                self._head = None
                raise
        if not _skip_maintenance:
            self._maybe_purge()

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

    # ------------------------------------------------------------ privacy: retention
    def purge_old(self, days=None):
        if days is None:
            days = self.retention_days
        days = int(days)
        if days <= 0:
            return {"purged": 0, "retention_days": 0, "kept": True}
        cutoff = time.time() - days * 86400
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                last = self._db.execute(
                    "SELECT hash FROM journal WHERE ts < ? AND hash IS NOT NULL ORDER BY id DESC LIMIT 1", (cutoff,)
                ).fetchone()
                deleted = self._db.execute("DELETE FROM journal WHERE ts < ?", (cutoff,)).rowcount
                if last:
                    self._set_meta_locked("audit_anchor", last[0])
                self._set_meta_locked("last_purge_ts", time.time())
                self._db.execute("COMMIT")
                self._head = None
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        if deleted:
            self.log(None, "retention_purge", {"removed": deleted, "older_than_days": days}, _skip_maintenance=True)
        return {"purged": deleted, "retention_days": days, "cutoff": cutoff}

    def _maybe_purge(self):
        if self.retention_days <= 0 or self._purging:
            return
        now = time.time()
        if now - self._purge_checked < 60:
            return
        self._purge_checked = now
        try:
            last = float(self.get_meta("last_purge_ts") or 0)
        except ValueError:
            last = 0.0
        if now - last < 3600:
            return
        self._purging = True
        try:
            self.purge_old()
        finally:
            self._purging = False

    # ------------------------------------------------------------ privacy: rights
    def verify_chain(self):
        with self._lock:
            rows = self._db.execute(
                "SELECT id, ts, agent, kind, detail, prev_hash, hash FROM journal "
                "WHERE hash IS NOT NULL ORDER BY id"
            ).fetchall()
            anchor = self._anchor_locked()
        prev = anchor
        checked = 0
        for rid, ts, agent, kind, detail, prev_hash, h in rows:
            if prev_hash != prev:
                return {"ok": False, "checked": checked, "bad_id": rid, "reason": "broken_chain", "anchor": anchor}
            expected = self._row_hash(rid, ts, agent, kind, detail, prev_hash)
            if h != expected:
                return {"ok": False, "checked": checked, "bad_id": rid, "reason": "hash_mismatch", "anchor": anchor}
            prev = h
            checked += 1
        return {"ok": True, "checked": checked, "anchor": anchor, "head": prev}

    def export_data(self):
        with self._lock:
            rows = self._db.execute(
                "SELECT id, ts, agent, kind, detail, prev_hash, hash FROM journal ORDER BY id"
            ).fetchall()
        journal = []
        for rid, ts, agent, kind, detail, prev_hash, h in rows:
            journal.append({
                "id": rid,
                "ts": round(ts, 6),
                "time": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(ts)),
                "agent": agent,
                "kind": kind,
                "detail": json.loads(detail) if detail else None,
                "prev_hash": prev_hash,
                "hash": h,
            })
        return {
            "format": "freeroam-privacy-export/1",
            "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime()),
            "controller_note": "Local export of FreeRoam data. It never leaves this machine unless you share it.",
            "retention_days": self.retention_days,
            "detail_mode": self.detail_mode,
            "agents": self.load_agents(),
            "journal": journal,
            "audit": self.verify_chain(),
        }

    def erase(self, agent=None):
        """Right to erasure: delete an agent's data and journal rows (or everything)
        and re-seal the chain. An anonymous erasure receipt is appended."""
        subject = hashlib.sha256(f"freeroam:{agent}".encode("utf-8")).hexdigest()[:12] if agent else None
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                if agent is None:
                    removed_j = self._db.execute("DELETE FROM journal").rowcount
                    removed_a = self._db.execute("DELETE FROM agents").rowcount
                else:
                    removed_j = self._db.execute("DELETE FROM journal WHERE agent=?", (agent,)).rowcount
                    removed_a = self._db.execute("DELETE FROM agents WHERE name=?", (agent,)).rowcount
                resealed = self._reseal_locked()
                self._db.execute("COMMIT")
                self._scrub_locked()
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        receipt = {"scope": "all" if agent is None else "agent", "subject": subject,
                   "removed_journal": removed_j, "removed_agents": removed_a, "resealed": resealed}
        self.log(None, "erasure", receipt, _skip_maintenance=True)
        return {"erased": True, **receipt}
