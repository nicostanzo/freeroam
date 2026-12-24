#!/usr/bin/env node
"use strict";

// FreeRoam MCP bridge (stdio). Antigravity starts this; it forwards every tool
// call to the local FreeRoam hub (Python), starting the hub if needed. The
// hub owns the agents, their on-screen cursors and the desktop. No external
// API keys: the intelligence is Antigravity's own agent.

const { spawn } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const readline = require("node:readline");

const ROOT = path.resolve(__dirname, "..");
const DATA = process.env.FREEROAM_DATA || path.join(ROOT, "data");
const HUB_FILE = path.join(DATA, "hub.json");
const CLIENT = `mcp-${process.pid}`;
const PYTHONS = [process.env.FREEROAM_PYTHON, "pythonw", "python"].filter(Boolean);

let hub = null; // { port, token }

function readHubFile() {
  try {
    return JSON.parse(fs.readFileSync(HUB_FILE, "utf8"));
  } catch {
    return null;
  }
}

async function healthy(info) {
  if (!info) return false;
  try {
    const res = await fetch(`http://127.0.0.1:${info.port}/api/health`, { signal: AbortSignal.timeout(1500) });
    return res.ok && (await res.json()).pid === info.pid;
  } catch {
    return false;
  }
}

async function spawnHub() {
  for (const py of PYTHONS) {
    const started = await new Promise((resolve) => {
      try {
        const child = spawn(py, ["-m", "freeroam", "serve"], {
          cwd: ROOT,
          detached: true,
          stdio: "ignore",
          windowsHide: true,
        });
        child.once("spawn", () => {
          child.unref();
          resolve(true);
        });
        child.once("error", () => resolve(false));
      } catch {
        resolve(false);
      }
    });
    if (started) return true;
  }
  return false;
}

let starting = null;
async function ensureHub() {
  const info = readHubFile();
  if (await healthy(info)) {
    hub = info;
    return hub;
  }
  if (!starting) {
    starting = (async () => {
      if (!(await spawnHub())) throw Error("Impossibile avviare Python per l'hub FreeRoam (imposta FREEROAM_PYTHON).");
      for (let i = 0; i < 60; i++) {
        await new Promise((r) => setTimeout(r, 250));
        const next = readHubFile();
        if (await healthy(next)) return next;
      }
      throw Error(`L'hub FreeRoam non si è avviato: guarda ${path.join(DATA, "hub.log")}`);
    })().finally(() => {
      starting = null;
    });
  }
  hub = await starting;
  return hub;
}

async function hubRequest(method, route, body, retry = true) {
  const info = hub || (await ensureHub());
  try {
    const res = await fetch(`http://127.0.0.1:${info.port}${route}`, {
      method,
      headers: { "X-FreeRoam-Token": info.token, "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(180000),
    });
    if (res.status === 401 && retry) {
      hub = null; // the hub restarted with a new token
      return hubRequest(method, route, body, false);
    }
    return await res.json();
  } catch (err) {
    if (!retry) throw err;
    hub = null;
    await ensureHub();
    return hubRequest(method, route, body, false);
  }
}

function send(msg) {
  process.stdout.write(JSON.stringify(msg) + "\n");
}

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });

rl.on("line", async (line) => {
  if (!line.trim()) return;
  let req;
  try {
    req = JSON.parse(line);
  } catch {
    return;
  }
  const { id, method, params } = req;
  if (id === undefined || id === null) return; // notification

  try {
    if (method === "initialize") {
      ensureHub().catch(() => {}); // warm up: the hub and its overlay start now
      send({
        jsonrpc: "2.0",
        id,
        result: {
          protocolVersion: params?.protocolVersion || "2024-11-05",
          capabilities: { tools: {} },
          serverInfo: { name: "freeroam", version: "0.2.0" },
          instructions:
            "FreeRoam: desktop Windows multi-agente. Chiama roam_join con un nome unico, poi passa agent=<nome> in ogni " +
            "chiamata. Osserva con roam_windows/roam_ui_tree (niente screenshot), agisci con roam_ui_action, raggruppa " +
            "con roam_batch; roam_screenshot solo come ultima risorsa.",
        },
      });
    } else if (method === "tools/list") {
      const { tools } = await hubRequest("GET", "/api/tools");
      send({ jsonrpc: "2.0", id, result: { tools } });
    } else if (method === "tools/call") {
      const result = await hubRequest("POST", "/api/call", {
        tool: params?.name,
        args: params?.arguments || {},
        client: CLIENT,
      });
      send({ jsonrpc: "2.0", id, result });
    } else if (method === "ping") {
      send({ jsonrpc: "2.0", id, result: {} });
    } else {
      send({ jsonrpc: "2.0", id, error: { code: -32601, message: `Method not found: ${method}` } });
    }
  } catch (err) {
    const message = String(err?.message || err);
    if (method === "tools/call") {
      send({ jsonrpc: "2.0", id, result: { isError: true, content: [{ type: "text", text: message }] } });
    } else {
      send({ jsonrpc: "2.0", id, error: { code: -32603, message } });
    }
  }
});
