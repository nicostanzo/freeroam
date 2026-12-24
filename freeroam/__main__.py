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
        raise RuntimeError("FreeRoam non è in esecuzione.")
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
    p = argparse.ArgumentParser(prog="freeroam", description="FreeRoam: cursori multi-agente sul desktop Windows")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("serve", help="avvia l'hub in primo piano (overlay + API + dashboard)")
    s.add_argument("--port", type=int, default=DEFAULT_PORT)
    s.add_argument("--speed", type=float, default=1.0, help="durata animazioni (0.5 = il doppio più veloce)")
    s.add_argument("--no-overlay", action="store_true")
    sub.add_parser("start", help="avvia l'hub in background (se non è già attivo)")
    sub.add_parser("status", help="stato dell'hub e degli agenti")
    sub.add_parser("stop", help="ferma l'hub")
    d = sub.add_parser("demo", help="agenti simulati che si muovono sulle finestre reali (solo hover)")
    d.add_argument("--agents", type=int, default=3)
    d.add_argument("--seconds", type=int, default=40)
    sub.add_parser("dashboard", help="apri la dashboard nel browser")
    a = p.parse_args(argv)

    if a.cmd == "serve":
        return serve(a.port, a.speed, overlay=not a.no_overlay)
    if a.cmd == "start":
        ok = _start_background()
        print("FreeRoam attivo." if ok else "Avvio non riuscito: guarda data/hub.log")
        return 0 if ok else 1
    if a.cmd == "status" or a.cmd is None:
        if not _running():
            print("FreeRoam non è in esecuzione. Avvialo con: python -m freeroam start")
            return 1
        print(json.dumps({"health": _request("GET", "/api/health"), "state": _request("GET", "/api/state")},
                         indent=2, ensure_ascii=False))
        return 0
    if a.cmd == "stop":
        if not _running():
            print("FreeRoam non è in esecuzione.")
            return 0
        _request("POST", "/api/shutdown", {})
        print("FreeRoam fermato.")
        return 0
    if a.cmd == "demo":
        if not _start_background():
            print("Impossibile avviare FreeRoam.")
            return 1
        print(json.dumps(_request("POST", "/api/demo", {"agents": a.agents, "seconds": a.seconds})))
        return 0
    if a.cmd == "dashboard":
        if not _start_background():
            print("Impossibile avviare FreeRoam.")
            return 1
        webbrowser.open(f"http://127.0.0.1:{_hub_info()['port']}/")
        return 0
    p.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main() or 0)
