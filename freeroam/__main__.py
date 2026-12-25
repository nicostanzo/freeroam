"""Command-line interface for FreeRoam.

Usage: python -m freeroam <serve|start|status|stop|demo|dashboard|audit|export|erase|purge>
"""

import argparse
import json
import subprocess
import sys
import time
import urllib.request
import webbrowser

from .hub import DEFAULT_PORT, HUB_FILE, ROOT, serve


def read_hub_info():
    """Read data/hub.json (port, pid, token). Returns None if the hub is not running."""
    try:
        return json.loads(HUB_FILE.read_text(encoding="utf-8"))
    except Exception:
        return None


def send_request(method, path, body=None, timeout=5):
    """Send an authenticated HTTP request to the local FreeRoam hub."""
    info = read_hub_info()
    if info is None:
        raise RuntimeError("FreeRoam is not running.")

    url = f"http://127.0.0.1:{info['port']}{path}"
    payload = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {
        "X-FreeRoam-Token": info["token"],
        "Content-Type": "application/json",
    }
    request = urllib.request.Request(url, method=method, data=payload, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


def is_hub_running():
    """Return True if the local hub answers /api/health."""
    try:
        result = send_request("GET", "/api/health", timeout=1.5)
        return bool(result.get("ok"))
    except Exception:
        return False


def start_hub_in_background():
    """Start `pythonw -m freeroam serve` in the background and wait until it responds."""
    # If the hub is already up, nothing to do.
    if is_hub_running():
        return True

    # Use pythonw.exe so no extra console window pops up on Windows.
    pythonw = sys.executable.replace("python.exe", "pythonw.exe")
    DETACHED_PROCESS = 0x00000008
    NEW_PROCESS_GROUP = 0x00000200
    subprocess.Popen(
        [pythonw, "-m", "freeroam", "serve"],
        cwd=str(ROOT),
        creationflags=DETACHED_PROCESS | NEW_PROCESS_GROUP,
        close_fds=True,
    )

    # Poll for up to 15 seconds (60 x 0.25s) until the hub is ready.
    for _ in range(60):
        time.sleep(0.25)
        if is_hub_running():
            return True
    return False


def build_parser():
    """Define all command-line subcommands and their flags."""
    parser = argparse.ArgumentParser(
        prog="freeroam",
        description="FreeRoam: multi-agent cursors on the Windows desktop",
    )
    sub = parser.add_subparsers(dest="cmd")

    serve_cmd = sub.add_parser("serve", help="run the hub in the foreground (overlay + API + dashboard)")
    serve_cmd.add_argument("--port", type=int, default=DEFAULT_PORT)
    serve_cmd.add_argument("--speed", type=float, default=1.0, help="animation duration factor (0.5 = twice as fast)")
    serve_cmd.add_argument("--no-overlay", action="store_true")

    sub.add_parser("start", help="start the hub in the background (unless it is running)")
    sub.add_parser("status", help="hub and agent status")
    sub.add_parser("stop", help="stop the hub")

    demo_cmd = sub.add_parser("demo", help="simulated agents moving over real windows (hover only)")
    demo_cmd.add_argument("--agents", type=int, default=3)
    demo_cmd.add_argument("--seconds", type=int, default=40)

    sub.add_parser("dashboard", help="open the dashboard in the browser")
    sub.add_parser("audit", help="verify the integrity of the journal hash chain")

    export_cmd = sub.add_parser("export", help="export all stored data as JSON (access / portability)")
    export_cmd.add_argument("--out", help="write to this file instead of stdout")

    erase_cmd = sub.add_parser("erase", help="delete stored data (right to erasure)")
    erase_cmd.add_argument("--agent", help="only this agent's data; omit to erase everything")
    erase_cmd.add_argument("--yes", action="store_true", help="confirm the deletion")

    purge_cmd = sub.add_parser("purge", help="delete journal rows older than the retention period")
    purge_cmd.add_argument("--days", type=int, help="override configured retention (FREEROAM_RETENTION_DAYS)")

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    # Default command when running `python -m freeroam` with no arguments.
    cmd = args.cmd or "status"

    # Step 1: Commands that run or start the hub directly.
    if cmd == "serve":
        return serve(args.port, args.speed, overlay=not args.no_overlay)

    if cmd == "start":
        started = start_hub_in_background()
        print("FreeRoam is running." if started else "Start failed: see data/hub.log")
        return 0 if started else 1

    if cmd == "stop":
        if not is_hub_running():
            print("FreeRoam is not running.")
            return 0
        send_request("POST", "/api/shutdown", {})
        print("FreeRoam stopped.")
        return 0

    if cmd in ("demo", "dashboard"):
        if not start_hub_in_background():
            print("Could not start FreeRoam.")
            return 1
        if cmd == "demo":
            result = send_request("POST", "/api/demo", {"agents": args.agents, "seconds": args.seconds})
            print(json.dumps(result))
        else:
            port = read_hub_info()["port"]
            webbrowser.open(f"http://127.0.0.1:{port}/")
        return 0

    # Step 2: All remaining commands require the hub to already be running.
    if not is_hub_running():
        print("FreeRoam is not running. Start it with: python -m freeroam start")
        return 1

    if cmd == "status":
        status_payload = {
            "health": send_request("GET", "/api/health"),
            "state": send_request("GET", "/api/state"),
        }
        print(json.dumps(status_payload, indent=2, ensure_ascii=False))
        return 0

    if cmd == "audit":
        result = send_request("GET", "/api/privacy/audit")
        print(json.dumps(result, indent=2))
        return 0 if result.get("ok") else 1

    if cmd == "export":
        data = send_request("GET", "/api/privacy/export", timeout=30)
        text = json.dumps(data, indent=2, ensure_ascii=False)
        if args.out:
            with open(args.out, "w", encoding="utf-8") as f:
                f.write(text)
            print(f"Exported {len(data['journal'])} journal rows to {args.out}")
        else:
            print(text)
        return 0

    if cmd == "erase":
        if not args.yes:
            scope = f"agent '{args.agent}'" if args.agent else "ALL agents and journal rows"
            print(f"This will permanently delete {scope}. Re-run with --yes to confirm.")
            return 1
        body = {"confirm": True}
        if args.agent:
            body["agent"] = args.agent
        print(json.dumps(send_request("POST", "/api/privacy/erase", body, timeout=30), indent=2))
        return 0

    if cmd == "purge":
        body = {}
        if args.days is not None:
            body["days"] = args.days
        print(json.dumps(send_request("POST", "/api/privacy/purge", body), indent=2))
        return 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main() or 0)
