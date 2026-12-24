"""Unit tests for the privacy-minded journal in freeroam.store (no hub, no desktop)."""

import gc
import json
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from freeroam.store import Store  # noqa: E402


def fresh(tmp, **kw):
    return Store(Path(tmp) / "state.db", **kw)


def test_chain_and_append(tmp):
    st = fresh(tmp)
    st.log("Agent-1", "click", {"x": 10, "y": 20})
    st.log("Agent-2", "say", {"text": "hello secret"})
    audit = st.verify_chain()
    assert audit["ok"] and audit["checked"] == 2, audit
    st.log(None, "note", {"n": 1})
    assert st.verify_chain()["ok"]
    return True


def test_minimization(tmp):
    st = fresh(tmp)
    st.log("Agent-1", "type", {"length": 5})
    st.log("Agent-1", "say", {"text": "password123"})
    st.log("Agent-1", "ui_action", {"action": "click", "element": "Top secret field", "method": "uia"})
    st.log("Agent-1", "open", {"opened": r"C:\Users\Alice\Documents\secret.docx"})
    st.log("Agent-1", "plugin", {"id": "quick-note", "params": {"text": "private"}})
    rows = {r["kind"]: r["detail"] for r in st.journal(50)}
    assert rows["type"] == {"length": 5}
    assert rows["say"]["text"] == {"redacted": True, "chars": 11}
    assert rows["ui_action"]["element"]["redacted"] and rows["ui_action"]["action"] == "click"
    assert rows["open"]["opened"] == {"kind": "local_path"}
    assert rows["plugin"]["params"] == {"keys": ["text"]}
    raw = (Path(tmp) / "state.db").read_bytes()
    assert b"password123" not in raw and b"Alice" not in raw and b"secret.docx" not in raw
    # Full mode keeps details, for local debugging only.
    full_dir = Path(tmp) / "full"
    full_dir.mkdir()
    st2 = Store(full_dir / "state.db", detail_mode="full")
    st2.log("Agent-1", "say", {"text": "kept"})
    assert st2.journal(1)[0]["detail"]["text"] == "kept"
    return True


def test_legacy_rows_are_migrated(tmp):
    db = Path(tmp) / "state.db"
    con = sqlite3.connect(str(db))
    con.executescript("""
        CREATE TABLE agents (name TEXT PRIMARY KEY, color TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
            created_at REAL NOT NULL, last_seen REAL NOT NULL, actions INTEGER NOT NULL DEFAULT 0, x INTEGER, y INTEGER);
        CREATE TABLE journal (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, agent TEXT,
            kind TEXT NOT NULL, detail TEXT);
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """)
    con.execute("INSERT INTO journal(ts, agent, kind, detail) VALUES(?,?,?,?)",
                (time.time(), "Old", "say", json.dumps({"text": "legacy private text"})))
    con.commit()
    con.close()
    st = Store(db)
    assert st.journal(5)[0]["detail"]["text"] == {"redacted": True, "chars": 19}
    assert b"legacy private text" not in db.read_bytes()
    return True


def test_retention(tmp):
    st = fresh(tmp, retention_days=7)
    st.log("A", "click", {"x": 1, "y": 1})
    st.log("A", "click", {"x": 2, "y": 2})
    con = sqlite3.connect(str(Path(tmp) / "state.db"))
    con.execute("UPDATE journal SET ts = ts - 86400*30 WHERE kind='click'")
    con.commit()
    con.close()
    res = st.purge_old()
    assert res["purged"] == 2, res
    kinds = [r["kind"] for r in st.journal(10)]
    assert kinds == ["retention_purge"], kinds
    assert st.verify_chain()["ok"]
    # retention 0 keeps everything
    (Path(tmp) / "keep").mkdir()
    keep = fresh(Path(tmp) / "keep", retention_days=0)
    keep.log("A", "x", {"n": 1})
    con = sqlite3.connect(str(Path(tmp) / "keep" / "state.db"))
    con.execute("UPDATE journal SET ts = ts - 86400*9999")
    con.commit()
    con.close()
    assert keep.purge_old()["purged"] == 0
    assert len(keep.journal(10)) == 1
    return True


def test_export_and_erase(tmp):
    st = fresh(tmp)
    st.log("Agent-1", "click", {"x": 1, "y": 1})
    st.log("Agent-2", "click", {"x": 2, "y": 2})
    st.log("Agent-1", "click", {"x": 3, "y": 3})
    data = st.export_data()
    assert data["format"].startswith("freeroam-privacy-export/")
    assert len(data["journal"]) == 3 and data["audit"]["ok"]
    # erase one agent: its rows vanish, the chain is re-sealed and verifiable
    res = st.erase("Agent-1")
    assert res["erased"] and res["removed_journal"] == 2 and res["removed_agents"] == 0, res
    left = st.journal(50)
    assert [r["agent"] for r in left] == [None, "Agent-2"], left
    assert left[0]["kind"] == "erasure" and left[0]["detail"]["subject"] and "Agent-1" not in json.dumps(left)
    assert st.verify_chain()["ok"]
    # erase everything
    st.log("Agent-2", "say", {"text": "more private data"})
    res = st.erase()
    assert res["removed_journal"] >= 2 and res["removed_agents"] == 0, res
    rest = st.journal(50)
    assert len(rest) == 1 and rest[0]["kind"] == "erasure" and rest[0]["detail"]["scope"] == "all"
    assert b"more private data" not in (Path(tmp) / "state.db").read_bytes()
    assert st.verify_chain()["ok"]
    # chain keeps working after erasure
    st.log("New", "click", {"x": 0, "y": 0})
    assert st.verify_chain()["ok"]
    return True


def test_tamper_detected(tmp):
    st = fresh(tmp)
    st.log("Agent-1", "click", {"x": 1, "y": 1})
    st.log("Agent-1", "click", {"x": 2, "y": 2})
    con = sqlite3.connect(str(Path(tmp) / "state.db"))
    con.execute("UPDATE journal SET detail='{\"x\":99,\"y\":99}' WHERE id=1")
    con.commit()
    con.close()
    audit = st.verify_chain()
    assert not audit["ok"] and audit["bad_id"] == 1, audit
    return True


def main():
    tests = [test_chain_and_append, test_minimization, test_legacy_rows_are_migrated, test_retention,
             test_export_and_erase, test_tamper_detected]
    failed = 0
    for t in tests:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            try:
                t(tmp)
                print("ok  ", t.__name__)
            except Exception as exc:
                failed += 1
                print("FAIL", t.__name__, type(exc).__name__, exc)
            gc.collect()
    print("RESULT:", "ALL OK" if not failed else f"{failed} FAILED")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
