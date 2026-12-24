#!/usr/bin/env node
"use strict";

// Lightweight stdio MCP server wrapping Opensky's local native modules
// (no external AI API keys, no Electron required).

const { execFile } = require("node:child_process");
const path = require("node:path");
const readline = require("node:readline");

const OPENSKY_DIR = path.resolve(__dirname, "..", "vendor", "opensky");
const native = require(path.join(OPENSKY_DIR, "app", "native"));
const { createScreen } = require(path.join(OPENSKY_DIR, "app", "headless", "capture"));
const { createOpen } = require(path.join(OPENSKY_DIR, "app", "headless", "open"));
const { folders, programs } = require(path.join(OPENSKY_DIR, "app", "commands"));

const screen = createScreen();
const openTarget = createOpen();

const CLI_PATH = path.join(OPENSKY_DIR, "bin", "opensky-cli.js");

function parseDataUrl(dataUrl) {
  const match = /^data:([^;]+);base64,(.+)$/s.exec(dataUrl);
  if (!match) throw Error("Unexpected image data URL format.");
  return { mimeType: match[1], data: match[2] };
}

async function resolvePoint(args) {
  const bounds = await screen.bounds();
  const x = Number(args.x);
  const y = Number(args.y);
  if (!Number.isFinite(x) || !Number.isFinite(y)) {
    throw Error("x and y must be finite numbers.");
  }
  const space = args.space || "grid"; // "grid" (0..1000) or "pixels"
  if (space === "pixels") {
    return {
      x: Math.round(x),
      y: Math.round(y),
      bounds,
    };
  }
  return {
    x: Math.min(bounds.width - 1, Math.max(0, Math.round((bounds.width * x) / 1000))),
    y: Math.min(bounds.height - 1, Math.max(0, Math.round((bounds.height * y) / 1000))),
    bounds,
  };
}

function runOpenskyCli(command, timeoutMs = 15000) {
  return new Promise((resolve, reject) => {
    execFile(
      process.execPath,
      [CLI_PATH, "--json", command],
      { cwd: OPENSKY_DIR, timeout: timeoutMs, maxBuffer: 8 * 1024 * 1024 },
      (err, stdout, stderr) => {
        const events = stdout
          .split(/\r?\n/)
          .filter(Boolean)
          .map((line) => {
            try {
              return JSON.parse(line);
            } catch {
              return { type: "raw", text: line };
            }
          });
        resolve({
          exitCode: err ? err.code ?? 1 : 0,
          events,
          stderr: stderr.trim() || undefined,
        });
      },
    );
  });
}

const TOOLS = [
  {
    name: "opensky_screen_bounds",
    description: "Get primary display bounds (width/height in physical pixels) via Opensky.",
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "opensky_screenshot",
    description: "Capture the primary display via Opensky (JPEG, longest side <= 1440px). Use grid 0..1000 coordinates from this image for opensky_click/opensky_move/opensky_crop.",
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "opensky_crop",
    description: "Capture a zoomed PNG region of the primary display using normalized 0..1000 coordinates.",
    inputSchema: {
      type: "object",
      properties: {
        x: { type: "number", description: "Left edge (0..1000)" },
        y: { type: "number", description: "Top edge (0..1000)" },
        w: { type: "number", description: "Width (0..1000)" },
        h: { type: "number", description: "Height (0..1000)" },
      },
      required: ["x", "y", "w", "h"],
    },
  },
  {
    name: "opensky_cursor",
    description: "Read the current mouse cursor position in physical pixels via Opensky.",
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "opensky_move",
    description: "Move the mouse cursor via Opensky. Defaults to normalized 0..1000 grid coordinates.",
    inputSchema: {
      type: "object",
      properties: {
        x: { type: "number" },
        y: { type: "number" },
        space: { type: "string", enum: ["grid", "pixels"], default: "grid" },
      },
      required: ["x", "y"],
    },
  },
  {
    name: "opensky_click",
    description: "Move to (x, y) and click via Opensky native driver. Defaults to normalized 0..1000 grid coordinates.",
    inputSchema: {
      type: "object",
      properties: {
        x: { type: "number" },
        y: { type: "number" },
        button: { type: "string", enum: ["left", "right"], default: "left" },
        count: { type: "number", description: "1 for single click, 2 for double click", default: 1 },
        space: { type: "string", enum: ["grid", "pixels"], default: "grid" },
      },
      required: ["x", "y"],
    },
  },
  {
    name: "opensky_scroll",
    description: "Scroll vertically via Opensky native driver (positive = down, negative = up).",
    inputSchema: {
      type: "object",
      properties: {
        dy: { type: "number", description: "Scroll delta (e.g. 300 down, -300 up)" },
      },
      required: ["dy"],
    },
  },
  {
    name: "opensky_type",
    description: "Type literal text into the currently focused window via Opensky native driver.",
    inputSchema: {
      type: "object",
      properties: {
        text: { type: "string" },
      },
      required: ["text"],
    },
  },
  {
    name: "opensky_press",
    description: "Press a key or keyboard shortcut chord via Opensky (e.g. enter, escape, tab, ctrl+c, ctrl+l, alt+tab).",
    inputSchema: {
      type: "object",
      properties: {
        shortcut: { type: "string" },
      },
      required: ["shortcut"],
    },
  },
  {
    name: "opensky_open",
    description: `Open a supported folder (${folders.join(", ")}) or app (${Object.keys(programs).join(", ")}) via Opensky.`,
    inputSchema: {
      type: "object",
      properties: {
        name: { type: "string" },
      },
      required: ["name"],
    },
  },
  {
    name: "opensky_run_command",
    description: "Run a built-in local Opensky CLI command without any API key (e.g. 'open downloads', 'scroll down', 'press escape', 'type hello').",
    inputSchema: {
      type: "object",
      properties: {
        command: { type: "string" },
      },
      required: ["command"],
    },
  },
  {
    name: "opensky_list_windows",
    description: "List visible top-level Windows windows (hwnd, pid, title, class, rect) without taking a screenshot.",
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "opensky_focus_window",
    description: "Restore and focus a window by hwnd or title substring.",
    inputSchema: {
      type: "object",
      properties: {
        hwnd: { type: "number" },
        title: { type: "string" },
      },
    },
  },
  {
    name: "opensky_ui_tree",
    description: "PRIMARY observation method (replaces screenshot loops): read a compact Windows UI Automation (UIA) accessibility tree (buttons, edits, tabs, links, values, rects) as JSON.",
    inputSchema: {
      type: "object",
      properties: {
        hwnd: { type: "number" },
        title: { type: "string" },
        max_depth: { type: "number", default: 6 },
        max_items: { type: "number", default: 80 },
        include_text: { type: "boolean", default: false },
      },
    },
  },
  {
    name: "opensky_ui_action",
    description: "Semantic UIA action on a control by name (invoke, click, set_value, focus) without coordinate guessing or screenshots.",
    inputSchema: {
      type: "object",
      properties: {
        hwnd: { type: "number" },
        title: { type: "string" },
        name: { type: "string", description: "Control name (exact or substring)" },
        control_type: { type: "string", description: "Optional control type filter (Button, Edit, Tab, Link, MenuItem, etc.)" },
        action: { type: "string", enum: ["invoke", "click", "set_value", "focus"], default: "invoke" },
        value: { type: "string", description: "Text value for set_value" },
      },
      required: ["name"],
    },
  },
  {
    name: "opensky_window_screenshot",
    description: "Fallback ONLY when UIA is insufficient: capture only the target window (cropped, max 1280px JPEG) instead of the entire desktop.",
    inputSchema: {
      type: "object",
      properties: {
        hwnd: { type: "number" },
        title: { type: "string" },
      },
    },
  },
  {
    name: "opensky_batch",
    description: "Execute a sequence of desktop actions in ONE round-trip (steps: open, focus_window, ui_action, click, type, press, scroll, wait) and optionally return the final UIA tree (no screenshot loop).",
    inputSchema: {
      type: "object",
      properties: {
        steps: {
          type: "array",
          items: {
            type: "object",
            properties: {
              op: { type: "string", enum: ["open", "focus_window", "ui_action", "click", "type", "press", "scroll", "wait"] },
              args: { type: "object" },
            },
            required: ["op"],
          },
        },
        return_ui_tree: { type: "boolean", default: true },
        hwnd: { type: "number" },
        title: { type: "string" },
      },
      required: ["steps"],
    },
  },
];

const UIA_HELPER = path.join(__dirname, "uia_helper.py");

function runUiaHelper(cmd, argsObj = {}) {
  return new Promise((resolve, reject) => {
    execFile(
      "python",
      [UIA_HELPER, cmd, JSON.stringify(argsObj)],
      { cwd: __dirname, timeout: 15000, maxBuffer: 16 * 1024 * 1024 },
      (err, stdout, stderr) => {
        let parsed = null;
        try {
          parsed = JSON.parse(stdout);
        } catch {
          // ignore
        }
        if (err) {
          return reject(Error(parsed?.error || stderr.trim() || err.message));
        }
        resolve(parsed);
      },
    );
  });
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, Math.max(0, Math.min(10000, Number(ms) || 0))));
}

function captureViaPython(mode, region) {
  const py = [
    "import base64, io, json, sys",
    "import mss",
    "from PIL import Image",
    "mode = sys.argv[1]",
    "with mss.mss() as sct:",
    "    mon = sct.monitors[1]",
    "    if mode == 'crop':",
    "        r = json.loads(sys.argv[2])",
    "        left = min(mon['width'] - 1, max(0, int(mon['width'] * r['x'] / 1000)))",
    "        top = min(mon['height'] - 1, max(0, int(mon['height'] * r['y'] / 1000)))",
    "        w = max(1, min(mon['width'] - left, int(mon['width'] * r['w'] / 1000)))",
    "        h = max(1, min(mon['height'] - top, int(mon['height'] * r['h'] / 1000)))",
    "        shot = sct.grab({'left': mon['left'] + left, 'top': mon['top'] + top, 'width': w, 'height': h})",
    "        img = Image.frombytes('RGB', shot.size, shot.bgra, 'raw', 'BGRX')",
    "        buf = io.BytesIO()",
    "        img.save(buf, format='PNG')",
    "        sys.stdout.write(json.dumps({'mimeType': 'image/png', 'data': base64.b64encode(buf.getvalue()).decode('ascii')}))",
    "    else:",
    "        shot = sct.grab(mon)",
    "        img = Image.frombytes('RGB', shot.size, shot.bgra, 'raw', 'BGRX')",
    "        k = min(1.0, 1440.0 / max(img.width, img.height))",
    "        if k < 1.0:",
    "            img = img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.BILINEAR)",
    "        buf = io.BytesIO()",
    "        img.save(buf, format='JPEG', quality=78)",
    "        sys.stdout.write(json.dumps({'mimeType': 'image/jpeg', 'data': base64.b64encode(buf.getvalue()).decode('ascii')}))",
  ].join("\n");
  const args = ["-c", py, mode];
  if (mode === "crop") args.push(JSON.stringify(region));
  return new Promise((resolve, reject) => {
    execFile(
      "python",
      args,
      { timeout: 15000, maxBuffer: 64 * 1024 * 1024 },
      (err, stdout, stderr) => {
        if (err) {
          return reject(Error(`Python screen capture failed: ${stderr.trim() || err.message}`));
        }
        try {
          resolve(JSON.parse(stdout));
        } catch {
          reject(Error("Invalid JSON returned by Python screen capture."));
        }
      },
    );
  });
}

async function callTool(name, args = {}) {
  switch (name) {
    case "opensky_screen_bounds": {
      const bounds = await screen.bounds();
      return { content: [{ type: "text", text: JSON.stringify(bounds) }] };
    }
    case "opensky_screenshot": {
      const bounds = await screen.bounds();
      const { mimeType, data } = await captureViaPython("frame");
      return {
        content: [
          { type: "image", data, mimeType },
          { type: "text", text: JSON.stringify({ bounds, coordinateSpace: "grid_0_1000" }) },
        ],
      };
    }
    case "opensky_crop": {
      const region = { x: Number(args.x), y: Number(args.y), w: Number(args.w), h: Number(args.h) };
      for (const k of ["x", "y", "w", "h"]) {
        if (!Number.isFinite(region[k])) throw Error("Invalid crop region.");
      }
      const { mimeType, data } = await captureViaPython("crop", region);
      return {
        content: [
          { type: "image", data, mimeType },
          { type: "text", text: JSON.stringify({ region }) },
        ],
      };
    }
    case "opensky_cursor": {
      const pos = await screen.cursor();
      return { content: [{ type: "text", text: JSON.stringify(pos) }] };
    }
    case "opensky_move": {
      const pt = await resolvePoint(args);
      native.move(pt);
      return { content: [{ type: "text", text: JSON.stringify({ movedTo: { x: pt.x, y: pt.y } }) }] };
    }
    case "opensky_click": {
      const pt = await resolvePoint(args);
      const button = args.button === "right" ? "right" : "left";
      const count = Math.max(1, Math.min(3, Math.round(Number(args.count) || 1)));
      native.move(pt);
      native.click(pt, button, count);
      return { content: [{ type: "text", text: JSON.stringify({ clicked: { x: pt.x, y: pt.y }, button, count }) }] };
    }
    case "opensky_scroll": {
      const dy = Math.round(Number(args.dy));
      if (!Number.isFinite(dy)) throw Error("dy must be a finite number.");
      native.scroll(dy);
      return { content: [{ type: "text", text: JSON.stringify({ scrolled: dy }) }] };
    }
    case "opensky_type": {
      const text = String(args.text ?? "");
      native.type(text);
      return { content: [{ type: "text", text: JSON.stringify({ typedLength: text.length }) }] };
    }
    case "opensky_press": {
      const shortcut = String(args.shortcut ?? "").trim();
      if (!shortcut) throw Error("shortcut is required.");
      native.press(shortcut);
      return { content: [{ type: "text", text: JSON.stringify({ pressed: shortcut }) }] };
    }
    case "opensky_open": {
      const target = String(args.name ?? "").trim().toLowerCase();
      if (!target) throw Error("name is required.");
      await openTarget(target);
      return { content: [{ type: "text", text: JSON.stringify({ opened: target }) }] };
    }
    case "opensky_run_command": {
      const command = String(args.command ?? "");
      if (!command) throw Error("command is required.");
      const result = await runOpenskyCli(command);
      return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
    }
    case "opensky_list_windows": {
      const res = await runUiaHelper("list_windows");
      return { content: [{ type: "text", text: JSON.stringify(res) }] };
    }
    case "opensky_focus_window": {
      const res = await runUiaHelper("focus_window", args);
      return { content: [{ type: "text", text: JSON.stringify(res) }] };
    }
    case "opensky_ui_tree": {
      const res = await runUiaHelper("ui_tree", args);
      return { content: [{ type: "text", text: JSON.stringify(res) }] };
    }
    case "opensky_ui_action": {
      const res = await runUiaHelper("ui_action", args);
      return { content: [{ type: "text", text: JSON.stringify(res) }] };
    }
    case "opensky_window_screenshot": {
      const res = await runUiaHelper("window_screenshot", args);
      const { mimeType, data, ...meta } = res;
      return {
        content: [
          { type: "image", data, mimeType },
          { type: "text", text: JSON.stringify(meta) },
        ],
      };
    }
    case "opensky_batch": {
      const steps = Array.isArray(args.steps) ? args.steps : [];
      const results = [];
      for (const step of steps) {
        const op = step.op;
        const a = step.args || {};
        if (op === "open") {
          await openTarget(String(a.name ?? "").trim().toLowerCase());
          results.push({ op, ok: true, target: a.name });
        } else if (op === "focus_window") {
          results.push({ op, ...(await runUiaHelper("focus_window", a)) });
        } else if (op === "ui_action") {
          results.push({ op, ...(await runUiaHelper("ui_action", a)) });
        } else if (op === "click") {
          const pt = await resolvePoint(a);
          const button = a.button === "right" ? "right" : "left";
          const count = Math.max(1, Math.min(3, Math.round(Number(a.count) || 1)));
          native.move(pt);
          native.click(pt, button, count);
          results.push({ op, ok: true, x: pt.x, y: pt.y });
        } else if (op === "type") {
          const text = String(a.text ?? "");
          native.type(text);
          results.push({ op, ok: true, typedLength: text.length });
        } else if (op === "press") {
          native.press(String(a.shortcut ?? "").trim());
          results.push({ op, ok: true, shortcut: a.shortcut });
        } else if (op === "scroll") {
          const dy = Math.round(Number(a.dy) || 0);
          native.scroll(dy);
          results.push({ op, ok: true, dy });
        } else if (op === "wait") {
          await sleep(a.ms ?? 500);
          results.push({ op, ok: true, ms: a.ms ?? 500 });
        } else {
          results.push({ op, ok: false, error: `Unknown batch op: ${op}` });
        }
      }
      const out = { executed: results.length, results };
      if (args.return_ui_tree !== false) {
        try {
          out.ui_tree = await runUiaHelper("ui_tree", {
            hwnd: args.hwnd,
            title: args.title,
            max_depth: 5,
            max_items: 60,
          });
        } catch (e) {
          out.ui_tree_error = String(e?.message || e);
        }
      }
      return { content: [{ type: "text", text: JSON.stringify(out) }] };
    }
    default:
      throw Error(`Unknown tool: ${name}`);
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

  // Notifications have no id.
  if (id === undefined || id === null) return;

  try {
    if (method === "initialize") {
      send({
        jsonrpc: "2.0",
        id,
        result: {
          protocolVersion: params?.protocolVersion || "2024-11-05",
          capabilities: { tools: {} },
          serverInfo: { name: "opensky-local-mcp", version: "0.1.0" },
        },
      });
    } else if (method === "tools/list") {
      send({ jsonrpc: "2.0", id, result: { tools: TOOLS } });
    } else if (method === "tools/call") {
      const result = await callTool(params?.name, params?.arguments);
      send({ jsonrpc: "2.0", id, result });
    } else if (method === "ping") {
      send({ jsonrpc: "2.0", id, result: {} });
    } else {
      send({
        jsonrpc: "2.0",
        id,
        error: { code: -32601, message: `Method not found: ${method}` },
      });
    }
  } catch (err) {
    if (method === "tools/call") {
      send({
        jsonrpc: "2.0",
        id,
        result: {
          isError: true,
          content: [{ type: "text", text: String(err?.message || err) }],
        },
      });
    } else {
      send({
        jsonrpc: "2.0",
        id,
        error: { code: -32603, message: String(err?.message || err) },
      });
    }
  }
});
