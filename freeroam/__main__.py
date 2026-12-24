"""python -m freeroam <serve|status|stop|demo|dashboard>"""

import argparse
import json
import subprocess
import sys
import time
import urllib.request
import webbrowser

from .hub import DEFAULT_PORT, HUB_FILE, ROOT, serve


def _hub_info():
    try:
        return json.loads(HUB_FILE.read_text(encoding="utf-8"))
    except Exception:
        return None


def _request(method, path, body=None, timeout=5):
    info = _hub_info()
    if not info:
        raise RuntimeError("FreeRoam is not running.")
    req = urllib.request.Request(
        f"http://127.0.0.1:{info['port']}{path}",
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"X-FreeRoam-Token": info["token"], "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read())


def _running():
    try:
        return _request("GET", "/api/health", timeout=1.5).get("ok")
    except Exception:
        return False


def _start_background():
    if _running():
        return True
    pyw = sys.executable.replace("python.exe", "pythonw.exe")
    subprocess.Popen([pyw, "-m", "freeroam", "serve"], cwd=str(ROOT), creationflags=0x00000008 | 0x00000200,
                     close_fds=True)
    for _ in range(60):
        time.sleep(0.25)
        if _running():
            return True
    return False


def main(argv=None):
    p = argparse.ArgumentParser(prog="freeroam", description="FreeRoam: multi-agent cursors on the Windows desktop")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("serve", help="run the hub in the foreground (overlay + API + dashboard)")
    s.add_argument("--port", type=int, default=DEFAULT_PORT)
    s.add_argument("--speed", type=float, default=1.0, help="animation duration factor (0.5 = twice as fast)")
    s.add_argument("--no-overlay", action="store_true")
    sub.add_parser("start", help="start the hub in the background (unless it is running)")
    sub.add_parser("status", help="hub and agent status")
    sub.add_parser("stop", help="stop the hub")
    d = sub.add_parser("demo", help="simulated agents moving over real windows (hover only)")
    d.add_argument("--agents", type=int, default=3)
    d.add_argument("--seconds", type=int, default=40)
    sub.add_parser("dashboard", help="open the dashboard in the browser")
    sub.add_parser("audit", help="verify the integrity of the journal hash chain")
    ex = sub.add_parser("export", help="export all stored data as JSON (access / portability)")
    ex.add_argument("--out", help="write to this file instead of stdout")
    er = sub.add_parser("erase", help="delete stored data (right to erasure)")
    er.add_argument("--agent", help="only this agent's data; omit to erase everything")
    er.add_argument("--yes", action="store_true", help="confirm the deletion")
    pg = sub.add_parser("purge", help="delete journal rows older than the retention period")
    pg.add_argument("--days", type=int, help="override the configured retention (FREEROAM_RETENTION_DAYS)")
    a = p.parse_args(argv)

    if a.cmd == "serve":
        return serve(a.port, a.speed, overlay=not a.no_overlay)
    if a.cmd == "start":
        ok = _start_background()
        print("FreeRoam is running." if ok else "Start failed: see data/hub.log")
        return 0 if ok else 1
    if a.cmd == "status" or a.cmd is None:
        if not _running():
            print("FreeRoam is not running. Start it with: python -m freeroam start")
            return 1
        print(json.dumps({"health": _request("GET", "/api/health"), "state": _request("GET", "/api/state")},
                         indent=2, ensure_ascii=False))
        return 0
    if a.cmd == "stop":
        if not _running():
            print("FreeRoam is not running.")
            return 0
        _request("POST", "/api/shutdown", {})
        print("FreeRoam stopped.")
        return 0
    if a.cmd == "demo":
        if not _start_background():
            print("Could not start FreeRoam.")
            return 1
        print(json.dumps(_request("POST", "/api/demo", {"agents": a.agents, "seconds": a.seconds})))
        return 0
    if a.cmd == "dashboard":
        if not _start_background():
            print("Could not start FreeRoam.")
            return 1
        webbrowser.open(f"http://127.0.0.1:{_hub_info()['port']}/")
        return 0
    if a.cmd == "audit":
        if not _running():
            print("FreeRoam is not running. Start it with: python -m freeroam start")
            return 1
        res = _request("GET", "/api/privacy/audit")
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1
    if a.cmd == "export":
        if not _running():
            print("FreeRoam is not running. Start it with: python -m freeroam start")
            return 1
        data = _request("GET", "/api/privacy/export", timeout=30)
        text = json.dumps(data, indent=2, ensure_ascii=False)
        if a.out:
            open(a.out, "w", encoding="utf-8").write(text)
            print(f"Exported {len(data['journal'])} journal rows to {a.out}")
        else:
            print(text)
        return 0
    if a.cmd == "erase":
        if not _running():
            print("FreeRoam is not running. Start it with: python -m freeroam start")
            return 1
        if not a.yes:
            scope = f"agent '{a.agent}'" if a.agent else "ALL agents and journal rows"
            print(f"This will permanently delete {scope}. Re-run with --yes to confirm.")
            return 1
        body = {"confirm": True}
        if a.agent:
            body["agent"] = a.agent
        print(json.dumps(_request("POST", "/api/privacy/erase", body, timeout=30), indent=2))
        return 0
    if a.cmd == "purge":
        if not _running():
            print("FreeRoam is not running. Start it with: python -m freeroam start")
            return 1
        body = {}
        if a.days is not None:
            body["days"] = a.days
        print(json.dumps(_request("POST", "/api/privacy/purge", body), indent=2))
        return 0
    p.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main() or 0)
