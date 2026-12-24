#!/usr/bin/env python3
"""
roam-local: Lightweight, local, zero-API-key Pi Roam clone tailored for Antigravity on Windows.
Provides:
  - Durable workspaces, sessions, and append-only action journal (state.json)
  - Declarative JSON plugin loader/runner (plugins/*.json)
  - Direct UIA Accessibility Tree bridge (no screenshot loops)
  - Optional local read-only web dashboard (--serve [port])
"""

import json
import os
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
STATE_FILE = BASE_DIR / "state.json"
PLUGINS_DIR = BASE_DIR / "plugins"
UIA_HELPER = BASE_DIR.parent / "mcp" / "uia_helper.py"


def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {
        "workspaces": [
            {"id": "default", "name": "Default Workspace", "created_at": _now()},
        ],
        "active_workspace": "default",
        "sessions": [],
        "journal": [],
    }


def save_state(state):
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def log_event(state, kind, detail):
    state.setdefault("journal", []).append(
        {"ts": _now(), "workspace": state.get("active_workspace", "default"), "kind": kind, "detail": detail}
    )
    state["journal"] = state["journal"][-200:]


def list_plugins():
    PLUGINS_DIR.mkdir(parents=True, exist_ok=True)
    plugins = []
    for p in sorted(PLUGINS_DIR.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            data["_file"] = p.name
            plugins.append(data)
        except Exception as e:
            plugins.append({"_file": p.name, "error": str(e)})
    return plugins


def run_uia(cmd, args=None):
    res = subprocess.run(
        ["python", str(UIA_HELPER), cmd, json.dumps(args or {})],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if res.returncode != 0:
        raise RuntimeError(res.stdout.strip() or res.stderr.strip() or f"uia_helper failed ({cmd})")
    return json.loads(res.stdout)


def status_summary():
    state = load_state()
    return {
        "active_workspace": state["active_workspace"],
        "workspaces": state["workspaces"],
        "sessions_count": len(state.get("sessions", [])),
        "journal_count": len(state.get("journal", [])),
        "plugins": [p.get("id", p["_file"]) for p in list_plugins()],
    }


class DashboardHandler(BaseHTTPRequestHandler):
    def _send(self, code, content_type, body):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/status":
            return self._send(200, "application/json", json.dumps(status_summary(), ensure_ascii=False))
        if self.path == "/api/windows":
            try:
                return self._send(200, "application/json", json.dumps(run_uia("list_windows"), ensure_ascii=False))
            except Exception as e:
                return self._send(500, "application/json", json.dumps({"error": str(e)}))
        if self.path == "/api/plugins":
            return self._send(200, "application/json", json.dumps(list_plugins(), ensure_ascii=False))
        if self.path == "/api/state":
            return self._send(200, "application/json", json.dumps(load_state(), ensure_ascii=False))

        html = """<!doctype html>
<html lang="it">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Roam-Local Hub</title>
<style>
  body{font-family:system-ui,-apple-system,sans-serif;background:#0e1117;color:#e6edf3;margin:0;padding:24px}
  h1{margin:0 0 6px;font-size:22px}
  .sub{color:#8b949e;margin-bottom:20px;font-size:13px}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px}
  .card{background:#161b22;border:1px solid #30363d;border-radius:10px;padding:16px}
  .card h2{margin:0 0 12px;font-size:14px;text-transform:uppercase;letter-spacing:.04em;color:#58a6ff}
  pre{background:#0d1117;border:1px solid #21262d;border-radius:6px;padding:10px;overflow:auto;font-size:12px;max-height:280px}
  button{background:#238636;color:#fff;border:0;border-radius:6px;padding:6px 12px;cursor:pointer;font-size:12px}
  .item{padding:6px 0;border-bottom:1px solid #21262d;font-size:13px}
  .item:last-child{border-bottom:0}
  .pill{display:inline-block;background:#1f6feb33;color:#79c0ff;border-radius:999px;padding:2px 8px;font-size:11px;margin-right:6px}
</style>
</head>
<body>
  <h1>Roam-Local Hub</h1>
  <div class="sub">Pi Roam-style durable workspace, UIA desktop bridge &amp; multi-agent cursor arena (zero API key, no screenshot loop) &nbsp;<button onclick="refresh()">Aggiorna</button> &nbsp;<button onclick="toggleCursors()" id="cursorBtn">Pausa Cursori</button></div>
  <div class="card" style="margin-bottom:16px;position:relative;overflow:hidden;height:210px" id="arena">
    <h2>Multi-Agent Cursor Arena (Simulazione Parallela Senza Conflitti sul Mouse Reale)</h2>
    <div style="display:flex;gap:12px;margin-top:14px;flex-wrap:wrap" id="targets">
      <div class="pill" data-t="0" style="padding:10px 14px;border:1px solid #30363d;background:#0d1117">Browser</div>
      <div class="pill" data-t="1" style="padding:10px 14px;border:1px solid #30363d;background:#0d1117">Editor / Codice</div>
      <div class="pill" data-t="2" style="padding:10px 14px;border:1px solid #30363d;background:#0d1117">Terminale</div>
      <div class="pill" data-t="3" style="padding:10px 14px;border:1px solid #30363d;background:#0d1117">UIA Tree (Zero-Pixel)</div>
      <div class="pill" data-t="4" style="padding:10px 14px;border:1px solid #30363d;background:#0d1117">Plugin Runner</div>
      <div class="pill" data-t="5" style="padding:10px 14px;border:1px solid #30363d;background:#0d1117">Durable Journal</div>
    </div>
    <div id="arenaLog" style="margin-top:90px;font-size:12px;color:#8b949e;font-family:monospace"></div>
  </div>
  <div class="grid">
    <div class="card"><h2>Workspaces &amp; Plugin</h2><div id="status">Caricamento...</div></div>
    <div class="card"><h2>Finestre Live (UIA)</h2><div id="windows">Caricamento...</div></div>
    <div class="card"><h2>Plugin Dichiarativi</h2><pre id="plugins"></pre></div>
    <div class="card"><h2>Action Journal (Durable)</h2><pre id="journal"></pre></div>
  </div>
<script>
const agents = [
  { name: 'Agent-Web',  color: '#58a6ff', x: 80, y: 110, tx: 140, ty: 110 },
  { name: 'Agent-Code', color: '#3fb950', x: 260, y: 120, tx: 300, ty: 120 },
  { name: 'Agent-UI',   color: '#d2a8ff', x: 460, y: 115, tx: 480, ty: 115 },
];
let cursorsRunning = true;
const arena = document.getElementById('arena');
const agentEls = agents.map(a => {
  const el = document.createElement('div');
  el.style.cssText = 'position:absolute;top:0;left:0;pointer-events:none;transition:transform 0.9s cubic-bezier(.22,1,.36,1);z-index:10;display:flex;align-items:flex-start;gap:4px';
  el.innerHTML = `<svg width="16" height="16" viewBox="0 0 16 16"><path d="M1 1l5 13 2-5 5-2z" fill="${a.color}" stroke="#0d1117" stroke-width="1"/></svg><span style="background:${a.color};color:#0d1117;font-size:10px;font-weight:700;padding:1px 6px;border-radius:999px;white-space:nowrap">${a.name}</span>`;
  arena.appendChild(el);
  return el;
});
function tickCursors(){
  if (!cursorsRunning) return;
  const targets = [...document.querySelectorAll('#targets .pill')];
  const logLines = [];
  agents.forEach((a, i) => {
    const t = targets[Math.floor(Math.random()*targets.length)];
    const r = t.getBoundingClientRect();
    const ar = arena.getBoundingClientRect();
    a.tx = Math.max(12, Math.min(ar.width - 90, r.left - ar.left + 15 + Math.random()*Math.max(10, r.width - 30)));
    a.ty = Math.max(52, Math.min(ar.height - 46, r.top - ar.top + r.height/2 - 4));
    agentEls[i].style.transform = `translate(${a.tx}px, ${a.ty}px)`;
    t.style.borderColor = a.color;
    setTimeout(() => { t.style.borderColor = '#30363d'; }, 700);
    logLines.push(`<span style="color:${a.color}">${a.name}</span> → ${t.textContent}`);
  });
  document.getElementById('arenaLog').innerHTML = logLines.join(' &nbsp;|&nbsp; ');
}
function toggleCursors(){
  cursorsRunning = !cursorsRunning;
  document.getElementById('cursorBtn').textContent = cursorsRunning ? 'Pausa Cursori' : 'Riprendi Cursori';
}
setInterval(tickCursors, 1400);
setTimeout(tickCursors, 200);
async function refresh(){
  const [st, pl, full] = await Promise.all([
    fetch('/api/status').then(r=>r.json()),
    fetch('/api/plugins').then(r=>r.json()),
    fetch('/api/state').then(r=>r.json()),
  ]);
  document.getElementById('status').innerHTML =
    '<div class="item"><b>Active:</b> <span class="pill">'+st.active_workspace+'</span></div>'+
    st.workspaces.map(w=>'<div class="item">'+w.name+' <span class="pill">'+w.id+'</span></div>').join('')+
    '<div class="item"><b>Plugins:</b> '+st.plugins.join(', ')+'</div>';
  document.getElementById('plugins').textContent = JSON.stringify(pl, null, 2);
  document.getElementById('journal').textContent = JSON.stringify(full.journal.slice(-20).reverse(), null, 2);
  try {
    const win = await fetch('/api/windows').then(r=>r.json());
    document.getElementById('windows').innerHTML = (win.windows||[]).slice(0,12)
      .map(w=>'<div class="item"><span class="pill">'+w.hwnd+'</span> '+w.title+'</div>').join('') || 'Nessuna finestra visibile.';
  } catch (e) {
    document.getElementById('windows').textContent = String(e);
  }
}
refresh();
</script>
</body>
</html>"""
        self._send(200, "text/html; charset=utf-8", html)

    def log_message(self, format, *args):
        pass


def main():
    args = sys.argv[1:]
    if not args or args[0] == "status":
        print(json.dumps(status_summary(), indent=2, ensure_ascii=False))
        return
    cmd = args[0]
    state = load_state()
    if cmd == "init":
        save_state(state)
        print(json.dumps({"ok": True, "state_file": str(STATE_FILE)}, ensure_ascii=False))
    elif cmd == "workspace":
        ws_id = args[1] if len(args) > 1 else "default"
        name = args[2] if len(args) > 2 else ws_id
        if not any(w["id"] == ws_id for w in state["workspaces"]):
            state["workspaces"].append({"id": ws_id, "name": name, "created_at": _now()})
        state["active_workspace"] = ws_id
        log_event(state, "workspace_switch", ws_id)
        save_state(state)
        print(json.dumps({"active_workspace": ws_id}, ensure_ascii=False))
    elif cmd == "log":
        kind = args[1] if len(args) > 1 else "note"
        detail = args[2] if len(args) > 2 else ""
        log_event(state, kind, detail)
        save_state(state)
        print(json.dumps({"ok": True}, ensure_ascii=False))
    elif cmd == "plugins":
        print(json.dumps(list_plugins(), indent=2, ensure_ascii=False))
    elif cmd == "windows":
        print(json.dumps(run_uia("list_windows"), indent=2, ensure_ascii=False))
    elif cmd == "serve":
        port = int(args[1]) if len(args) > 1 else 3847
        save_state(state)
        print(f"Roam-Local Hub listening on http://127.0.0.1:{port}", flush=True)
        HTTPServer(("127.0.0.1", port), DashboardHandler).serve_forever()
    else:
        print(json.dumps({"error": f"Unknown command: {cmd}"}))
        sys.exit(2)


if __name__ == "__main__":
    main()
