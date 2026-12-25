"""End-to-end smoke test through the MCP bridge, as Antigravity would call it.

Starts the test window (tests/fixture_form.ps1), then two agents work on it in
parallel through `node mcp/mcp-server.js`. Real keyboard input is used once
(roam_type) on the test window only.

    python tests/smoke_mcp.py
"""

import json
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def user_api(path, body=None):
    """Call the hub API as the user (token from data/hub.json)."""
    info = json.loads((ROOT / "data" / "hub.json").read_text(encoding="utf-8"))
    req = urllib.request.Request(
        f"http://127.0.0.1:{info['port']}{path}",
        method="POST" if body is not None else "GET",
        data=json.dumps(body).encode() if body is not None else None,
        headers={"X-FreeRoam-Token": info["token"], "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=5) as res:
        return json.loads(res.read())


class Bridge:
    def __init__(self):
        self.p = subprocess.Popen(["node", str(ROOT / "mcp" / "mcp-server.js")], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1)
        self.next_id = 0
        self.waiting = {}
        self.lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            msg = json.loads(line)
            ev = self.waiting.get(msg.get("id"))
            if ev:
                ev[1] = msg
                ev[0].set()

    def rpc(self, method, params=None, timeout=60):
        with self.lock:
            self.next_id += 1
            rid = self.next_id
            slot = [threading.Event(), None]
            self.waiting[rid] = slot
            self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}) + "\n")
            self.p.stdin.flush()
        if not slot[0].wait(timeout):
            raise TimeoutError(method)
        msg = slot[1]
        if "error" in msg:
            raise RuntimeError(msg["error"])
        return msg["result"]

    def tool(self, _tool, **args):
        name = _tool
        res = self.rpc("tools/call", {"name": name, "arguments": args})
        body = res["content"][0].get("text", "")
        if res.get("isError"):
            raise RuntimeError(f"{name}: {body}")
        return json.loads(body) if body.startswith(("{", "[")) else body


def check(cond, label):
    print(("PASS " if cond else "FAIL ") + label, flush=True)
    if not cond:
        check.failed = True


check.failed = False


def main():
    form = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                             str(ROOT / "tests" / "fixture_form.ps1")])
    b = Bridge()
    try:
        init = b.rpc("initialize", {"protocolVersion": "2024-11-05"})
        check(init["serverInfo"]["name"] == "freeroam", "initialize")
        tools = b.rpc("tools/list")["tools"]
        check(len(tools) >= 18, f"tools/list ({len(tools)} tools)")

        a1 = b.tool("roam_join", name="Test-Red", color="#FF5A5A")["agent"]
        a2 = b.tool("roam_join", name="Test-Green", color="#3FB950")["agent"]
        check(a1 == "Test-Red" and a2 == "Test-Green", "roam_join two agents")

        win = None
        for _ in range(40):
            wins = b.tool("roam_windows", agent=a1)["windows"]
            win = next((w for w in wins if w["title"] == "FreeRoam Test"), None)
            if win:
                break
            time.sleep(0.25)
        check(win is not None, "roam_windows finds the test window")
        hwnd = win["hwnd"]

        tree = b.tool("roam_ui_tree", agent=a1, hwnd=hwnd)
        names = {(e["type"], e["name"]) for e in tree["elements"]}
        check(("Button", "Confirm") in names, "roam_ui_tree sees the Confirm button")

        wf = b.tool("roam_wait_for", agent=a1, hwnd=hwnd, name="Confirm", timeout_ms=2000)
        check(wf["ok"] and wf["element"]["name"] == "Confirm", "roam_wait_for finds a control")

        # Two agents in parallel: each moves its cursor across the screen at the same time.
        t0 = time.time()
        done = []
        l, t, r, bt = win["rect"]
        th = [threading.Thread(target=lambda ag, x, y: done.append(b.tool("roam_move", agent=ag, x=x, y=y)),
                               args=(ag, x, y)) for ag, x, y in ((a1, 1700, 900), (a2, 100, 900))]
        for x in th:
            x.start()
        for x in th:
            x.join()
        par = time.time() - t0
        check(len(done) == 2, f"parallel roam_move ({par:.2f}s for two moves)")

        r1 = b.tool("roam_ui_action", agent=a1, hwnd=hwnd, name="Message", action="set_value", value="hello from the agents")
        check(r1["ok"], f"set_value via {r1['method']}")
        r2 = b.tool("roam_ui_action", agent=a2, hwnd=hwnd, name="Confirm", action="invoke")
        check(r2["ok"] and r2["method"].startswith("uia"), f"invoke via {r2['method']} (no real mouse)")
        time.sleep(0.3)
        tree = b.tool("roam_ui_tree", agent=a2, hwnd=hwnd, include_text=True)
        texts = [e["name"] for e in tree["elements"] if e["type"] == "Text"]
        check(any("Received: hello from the agents" in s for s in texts), f"label updated: {texts}")

        b.tool("roam_ui_action", agent=a1, hwnd=hwnd, name="Message", action="set_value", value="")
        b.tool("roam_ui_action", agent=a1, hwnd=hwnd, name="Message", action="focus")
        b.tool("roam_type", agent=a1, hwnd=hwnd, text="real keyboard")
        tree = b.tool("roam_ui_tree", agent=a1, hwnd=hwnd)
        val = next((e.get("value") for e in tree["elements"] if e["type"] == "Edit"), None)
        check(val == "real keyboard", f"roam_type real keyboard -> {val!r}")

        batch = b.tool("roam_batch", agent=a2, hwnd=hwnd, steps=[
            {"op": "say", "args": {"text": "Batch: pressing Confirm"}},
            {"op": "wait_for", "args": {"hwnd": hwnd, "name": "Confirm", "timeout_ms": 1000}},
            {"op": "ui_action", "args": {"hwnd": hwnd, "name": "Confirm"}},
            {"op": "wait", "args": {"ms": 200}},
        ])
        check(all(s["ok"] for s in batch["results"]) and "ui_tree" in batch, "roam_batch + final ui_tree")

        b.tool("roam_control", action="pause", target=a2)
        try:
            b.tool("roam_move", agent=a2, x=500, y=500)
            check(False, "paused agent is blocked")
        except RuntimeError as exc:
            check("paused" in str(exc), "paused agent is blocked")
        b.tool("roam_control", action="resume", target=a2)
        b.tool("roam_move", agent=a2, x=600, y=600)
        check(True, "resumed agent works again")

        st = user_api("/api/control", {"action": "kill", "target": "all"})
        check(st.get("killed") is True, "killswitch engages (user)")
        try:
            b.tool("roam_move", agent=a1, x=100, y=100)
            check(False, "agent blocked while killswitch engaged")
        except RuntimeError as exc:
            check("KILLSWITCH" in str(exc), "agent blocked while killswitch engaged")
        try:
            b.tool("roam_control", action="resume", target="all")
            check(False, "MCP cannot resume while killed")
        except RuntimeError as exc:
            check("KILLSWITCH" in str(exc), "MCP cannot resume while killed")
        st = user_api("/api/control", {"action": "rearm", "target": "all"})
        check(st.get("killed") is False, "killswitch re-armed (user)")
        b.tool("roam_move", agent=a1, x=700, y=700)
        check(True, "agent works again after rearm")

        st = b.tool("roam_agents")
        check({a1, a2} <= {a["name"] for a in st["agents"]}, "roam_agents lists both")
        j = b.tool("roam_journal", limit=10)
        check(len(j) > 0, "roam_journal")

        shot = b.rpc("tools/call", {"name": "roam_screenshot", "arguments": {"agent": a1, "hwnd": hwnd}})
        check(shot["content"][0]["type"] == "image", "roam_screenshot of one window")

        for ag in (a1, a2):
            b.tool("roam_say", agent=ag, text="Test done!", seconds=2)
        time.sleep(2.2)
        for ag in (a1, a2):
            b.tool("roam_control", action="remove", target=ag)
    finally:
        try:
            if user_api("/api/state").get("killed"):
                user_api("/api/control", {"action": "rearm", "target": "all"})
        except Exception:
            pass
        form.kill()
        b.p.kill()
    print("\nRESULT:", "FAILED" if check.failed else "ALL OK")
    return 1 if check.failed else 0


if __name__ == "__main__":
    sys.exit(main())
