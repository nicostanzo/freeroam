"""Durable SQLite store for agents, settings (meta), and a privacy-minded journal.

Privacy / GDPR defaults:
- Detail minimization (FREEROAM_LOG_DETAIL=minimal): free text, element names,
  paths, plugin params, and errors are redacted instead of stored verbatim.
- Automatic retention (FREEROAM_RETENTION_DAYS, default 30): old rows are deleted
  automatically (set to 0 to disable auto-deletion).
- Hash chain: every journal row links to the previous row using SHA-256 so tampering
  can be detected with verify_chain().
- Right to erasure: erase() deletes rows and re-seals the remaining hash chain.
- Portability: export_data() returns everything as plain JSON.
"""

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from urllib.parse import urlparse

MAX_JOURNAL_ROWS = 5000
GENESIS_HASH = "GENESIS"
PRIVACY_SCHEMA_VERSION = "2"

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


def _canonical_json(obj):
    """Serialize data deterministically so SHA-256 hashes always match."""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class Store:
    """Thread-safe SQLite database wrapper for FreeRoam."""

    _SAFE_SHORT_NAME = re.compile(r"^[A-Za-z0-9 ._-]{1,40}$")
    _REDACTED_KEYS = ("text", "error", "value", "element")

    def __init__(self, path, retention_days=None, detail_mode=None):
        self._lock = threading.Lock()
        self._is_purging = False
        self._head_cache = None  # Cached (last_hash, last_id); None means reload from DB.
        self._last_purge_check = 0.0

        # Step 1: Read retention policy from arguments or environment variable.
        if retention_days is None:
            raw_days = os.environ.get("FREEROAM_RETENTION_DAYS", "30").strip()
            try:
                retention_days = int(raw_days)
            except ValueError:
                retention_days = 30
        self.retention_days = max(0, int(retention_days))

        # Step 2: Read detail minimization mode ("minimal" or "full").
        if detail_mode is None:
            detail_mode = os.environ.get("FREEROAM_LOG_DETAIL", "minimal").strip().lower()
        self.detail_mode = detail_mode if detail_mode in ("minimal", "full") else "minimal"

        # Step 3: Open SQLite in WAL mode with secure_delete so erased text is overwritten on disk.
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute("PRAGMA secure_delete=ON")
        self._db.executescript(SCHEMA)

        # Step 4: Add hash-chain columns if opening an older database file.
        existing_columns = {row[1] for row in self._db.execute("PRAGMA table_info(journal)")}
        with self._lock:
            if "prev_hash" not in existing_columns:
                self._db.execute("ALTER TABLE journal ADD COLUMN prev_hash TEXT")
            if "hash" not in existing_columns:
                self._db.execute("ALTER TABLE journal ADD COLUMN hash TEXT")

        self._migrate_legacy_rows()
        self._maybe_purge_old_rows()

    def close(self):
        with self._lock:
            try:
                self._db.close()
            except Exception:
                pass

    # ------------------------------------------------------------ agents table

    def load_agents(self):
        with self._lock:
            cursor = self._db.execute(
                "SELECT name, color, status, created_at, last_seen, actions, x, y FROM agents"
            )
            column_names = [col[0] for col in cursor.description]
            return [dict(zip(column_names, row)) for row in cursor.fetchall()]

    def save_agent(self, agent):
        with self._lock:
            self._db.execute(
                "INSERT INTO agents(name, color, status, created_at, last_seen, actions, x, y) "
                "VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET color=excluded.color, status=excluded.status, "
                "last_seen=excluded.last_seen, actions=excluded.actions, x=excluded.x, y=excluded.y",
                (
                    agent["name"], agent["color"], agent["status"],
                    agent["created_at"], agent["last_seen"], agent["actions"],
                    agent.get("x"), agent.get("y"),
                ),
            )

    def delete_agent(self, name):
        with self._lock:
            self._db.execute("DELETE FROM agents WHERE name=?", (name,))

    def rename_agent(self, old_name, new_name):
        with self._lock:
            self._db.execute("UPDATE agents SET name=? WHERE name=?", (new_name, old_name))

    # ------------------------------------------------------------ meta table

    def get_meta(self, key, default=None):
        with self._lock:
            row = self._db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_meta(self, key, value):
        with self._lock:
            self._set_meta_locked(key, value)

    def _set_meta_locked(self, key, value):
        self._db.execute(
            "INSERT INTO meta(key, value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )

    # ------------------------------------------------------------ privacy minimization

    def _redact_text(self, value):
        return {"redacted": True, "chars": len(str(value))}

    def _redact_path_or_url(self, value):
        """Keep URL scheme + host or safe app names, while hiding local user paths."""
        if not isinstance(value, str):
            return value
        text = value.strip()
        if "://" in text:
            try:
                parsed = urlparse(text)
                return {"kind": "url", "scheme": parsed.scheme, "host": parsed.hostname or ""}
            except Exception:
                return {"kind": "url"}
        if self._SAFE_SHORT_NAME.match(text):
            return text
        return {"kind": "folder" if os.path.isdir(text) else "local_path"}

    def _minimize_object(self, obj):
        """Recursively redact sensitive fields in a journal detail object."""
        if isinstance(obj, list):
            return [self._minimize_object(item) for item in obj]
        if not isinstance(obj, dict):
            return obj

        clean = {}
        for key, value in obj.items():
            if key in self._REDACTED_KEYS:
                clean[key] = self._redact_text(value) if isinstance(value, str) else value
            elif key in ("target", "opened"):
                clean[key] = self._redact_path_or_url(value)
            elif key == "params":
                if isinstance(value, dict):
                    clean[key] = {"keys": sorted(str(k) for k in value.keys())}
                elif value is not None:
                    clean[key] = self._redact_text(value)
            else:
                clean[key] = self._minimize_object(value)
        return clean

    def _minimize(self, detail):
        if self.detail_mode != "minimal" or detail is None:
            return detail
        return self._minimize_object(detail)

    def _migrate_legacy_rows(self):
        """One-time cleanup for journal rows created before minimization existed."""
        if self.detail_mode != "minimal":
            return
        if self.get_meta("privacy_schema") == PRIVACY_SCHEMA_VERSION:
            return

        with self._lock:
            rows = self._db.execute("SELECT id, detail FROM journal WHERE detail IS NOT NULL").fetchall()
            for row_id, raw_json in rows:
                try:
                    parsed = json.loads(raw_json)
                except Exception:
                    continue
                cleaned_json = json.dumps(self._minimize(parsed), ensure_ascii=False)
                self._db.execute("UPDATE journal SET detail=? WHERE id=?", (cleaned_json, row_id))
            self._set_meta_locked("privacy_schema", PRIVACY_SCHEMA_VERSION)
            self._vacuum_and_checkpoint_locked()

    def _vacuum_and_checkpoint_locked(self):
        """Rebuild DB and truncate WAL so erased/redacted text is physically gone."""
        self._head_cache = None
        try:
            self._db.execute("VACUUM")
            self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception:
            pass

    # ------------------------------------------------------------ hash chain

    @staticmethod
    def _compute_row_hash(row_id, ts, agent, kind, detail, prev_hash):
        payload = _canonical_json([row_id, ts, agent, kind, detail, prev_hash])
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _get_anchor_locked(self):
        """Return the hash of the last trimmed/purged row (or GENESIS if none)."""
        row = self._db.execute("SELECT value FROM meta WHERE key='audit_anchor'").fetchone()
        return row[0] if row else GENESIS_HASH

    def _get_head_locked(self):
        """Return cached (last_hash, last_id), loading from SQLite once if needed."""
        if self._head_cache is None:
            row = self._db.execute(
                "SELECT hash, id FROM journal WHERE hash IS NOT NULL ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if row:
                self._head_cache = (row[0], row[1])
            else:
                self._head_cache = (self._get_anchor_locked(), 0)
        return self._head_cache

    def _trim_prefix_locked(self, cutoff_id):
        """Delete old rows with id <= cutoff_id while saving the last deleted hash as anchor."""
        last_row = self._db.execute(
            "SELECT hash FROM journal WHERE id <= ? AND hash IS NOT NULL ORDER BY id DESC LIMIT 1",
            (cutoff_id,),
        ).fetchone()
        deleted = self._db.execute("DELETE FROM journal WHERE id <= ?", (cutoff_id,)).rowcount
        if last_row:
            self._set_meta_locked("audit_anchor", last_row[0])
        return deleted

    def _reseal_chain_locked(self):
        """Recompute hashes for all remaining chained rows (used after erasure)."""
        rows = self._db.execute(
            "SELECT id, ts, agent, kind, detail FROM journal WHERE hash IS NOT NULL ORDER BY id"
        ).fetchall()
        prev_hash = self._get_anchor_locked()
        for row_id, ts, agent, kind, detail in rows:
            new_hash = self._compute_row_hash(row_id, ts, agent, kind, detail, prev_hash)
            self._db.execute("UPDATE journal SET prev_hash=?, hash=? WHERE id=?", (prev_hash, new_hash, row_id))
            prev_hash = new_hash
        return len(rows)

    # ------------------------------------------------------------ journal logging

    def log(self, agent, kind, detail=None, _skip_maintenance=False):
        """Append one hash-chained event to the journal table."""
        clean_detail = self._minimize(detail) if detail is not None else None
        detail_json = json.dumps(clean_detail, ensure_ascii=False) if clean_detail is not None else None

        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                ts = time.time()
                prev_hash, _ = self._get_head_locked()
                cursor = self._db.execute(
                    "INSERT INTO journal(ts, agent, kind, detail, prev_hash) VALUES(?,?,?,?,?)",
                    (ts, agent, kind, detail_json, prev_hash),
                )
                row_id = cursor.lastrowid
                row_hash = self._compute_row_hash(row_id, ts, agent, kind, detail_json, prev_hash)
                self._db.execute("UPDATE journal SET hash=? WHERE id=?", (row_hash, row_id))

                if row_id > MAX_JOURNAL_ROWS:
                    self._trim_prefix_locked(row_id - MAX_JOURNAL_ROWS)

                self._db.execute("COMMIT")
                self._head_cache = (row_hash, row_id)
            except Exception:
                self._db.execute("ROLLBACK")
                self._head_cache = None
                raise

        if not _skip_maintenance:
            self._maybe_purge_old_rows()

    def journal(self, limit=50, agent=None):
        """Return the latest journal rows (newest first)."""
        safe_limit = max(1, min(500, int(limit)))
        with self._lock:
            if agent:
                cursor = self._db.execute(
                    "SELECT id, ts, agent, kind, detail FROM journal WHERE agent=? ORDER BY id DESC LIMIT ?",
                    (agent, safe_limit),
                )
            else:
                cursor = self._db.execute(
                    "SELECT id, ts, agent, kind, detail FROM journal ORDER BY id DESC LIMIT ?",
                    (safe_limit,),
                )
            rows = cursor.fetchall()

        results = []
        for row_id, ts, row_agent, kind, detail_json in rows:
            results.append({
                "id": row_id,
                "ts": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)),
                "agent": row_agent,
                "kind": kind,
                "detail": json.loads(detail_json) if detail_json else None,
            })
        return results

    # ------------------------------------------------------------ retention

    def purge_old(self, days=None):
        """Delete journal rows older than `days` (0 keeps everything)."""
        retention = self.retention_days if days is None else int(days)
        if retention <= 0:
            return {"purged": 0, "retention_days": 0, "kept": True}

        cutoff_ts = time.time() - retention * 86400
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                last_row = self._db.execute(
                    "SELECT hash FROM journal WHERE ts < ? AND hash IS NOT NULL ORDER BY id DESC LIMIT 1",
                    (cutoff_ts,),
                ).fetchone()
                deleted = self._db.execute("DELETE FROM journal WHERE ts < ?", (cutoff_ts,)).rowcount
                if last_row:
                    self._set_meta_locked("audit_anchor", last_row[0])
                self._set_meta_locked("last_purge_ts", time.time())
                self._db.execute("COMMIT")
                self._head_cache = None
            except Exception:
                self._db.execute("ROLLBACK")
                raise

        if deleted:
            self.log(None, "retention_purge", {"removed": deleted, "older_than_days": retention}, _skip_maintenance=True)
        return {"purged": deleted, "retention_days": retention, "cutoff": cutoff_ts}

    def _maybe_purge_old_rows(self):
        """Run automatic retention cleanup at most once per hour."""
        if self.retention_days <= 0 or self._is_purging:
            return
        now = time.time()
        if now - self._last_purge_check < 60:
            return
        self._last_purge_check = now
        try:
            last_purge_ts = float(self.get_meta("last_purge_ts") or 0)
        except ValueError:
            last_purge_ts = 0.0
        if now - last_purge_ts < 3600:
            return

        self._is_purging = True
        try:
            self.purge_old()
        finally:
            self._is_purging = False

    # ------------------------------------------------------------ GDPR rights

    def verify_chain(self):
        """Walk every chained row and confirm no row was altered or removed."""
        with self._lock:
            rows = self._db.execute(
                "SELECT id, ts, agent, kind, detail, prev_hash, hash FROM journal "
                "WHERE hash IS NOT NULL ORDER BY id"
            ).fetchall()
            anchor = self._get_anchor_locked()

        expected_prev = anchor
        checked = 0
        for row_id, ts, agent, kind, detail, prev_hash, stored_hash in rows:
            if prev_hash != expected_prev:
                return {"ok": False, "checked": checked, "bad_id": row_id, "reason": "broken_chain", "anchor": anchor}
            expected_hash = self._compute_row_hash(row_id, ts, agent, kind, detail, prev_hash)
            if stored_hash != expected_hash:
                return {"ok": False, "checked": checked, "bad_id": row_id, "reason": "hash_mismatch", "anchor": anchor}
            expected_prev = stored_hash
            checked += 1

        return {"ok": True, "checked": checked, "anchor": anchor, "head": expected_prev}

    def export_data(self):
        """Export all local agents, journal rows, and chain status as JSON."""
        with self._lock:
            rows = self._db.execute(
                "SELECT id, ts, agent, kind, detail, prev_hash, hash FROM journal ORDER BY id"
            ).fetchall()

        exported_journal = []
        for row_id, ts, agent, kind, detail_json, prev_hash, stored_hash in rows:
            exported_journal.append({
                "id": row_id,
                "ts": round(ts, 6),
                "time": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(ts)),
                "agent": agent,
                "kind": kind,
                "detail": json.loads(detail_json) if detail_json else None,
                "prev_hash": prev_hash,
                "hash": stored_hash,
            })

        return {
            "format": "freeroam-privacy-export/1",
            "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime()),
            "controller_note": "Local export of FreeRoam data. It never leaves this machine unless you share it.",
            "retention_days": self.retention_days,
            "detail_mode": self.detail_mode,
            "agents": self.load_agents(),
            "journal": exported_journal,
            "audit": self.verify_chain(),
        }

    def erase(self, agent=None):
        """Delete one agent's records (or everything), re-seal the chain, and scrub disk."""
        subject_hash = None
        if agent is not None:
            subject_hash = hashlib.sha256(f"freeroam:{agent}".encode("utf-8")).hexdigest()[:12]

        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                if agent is None:
                    removed_journal = self._db.execute("DELETE FROM journal").rowcount
                    removed_agents = self._db.execute("DELETE FROM agents").rowcount
                else:
                    removed_journal = self._db.execute("DELETE FROM journal WHERE agent=?", (agent,)).rowcount
                    removed_agents = self._db.execute("DELETE FROM agents WHERE name=?", (agent,)).rowcount
                resealed_count = self._reseal_chain_locked()
                self._db.execute("COMMIT")
                self._vacuum_and_checkpoint_locked()
            except Exception:
                self._db.execute("ROLLBACK")
                raise

        receipt = {
            "scope": "all" if agent is None else "agent",
            "subject": subject_hash,
            "removed_journal": removed_journal,
            "removed_agents": removed_agents,
            "resealed": resealed_count,
        }
        self.log(None, "erasure", receipt, _skip_maintenance=True)
        return {"erased": True, **receipt}
