# FreeRoam

Ambiente locale, scalabile e **senza API key esterne** per l'automazione desktop su Windows in stile **Pi Roam**:
- **Accessibility Tree (UIA)** prima degli screenshot (`opensky_list_windows`, `opensky_ui_tree`, `opensky_ui_action`)
- **Action Batching** in un solo round-trip (`opensky_batch`)
- **Fallback per-finestra** (`opensky_window_screenshot`) solo quando UIA non basta
- **Hub locale + Plugin dichiarativi + Cursor Arena** (`hub/roam_hub.py`)

## Struttura
```text
D:\freeroam\
├── mcp\
│   ├── mcp-server.js          # Server MCP stdio (17 tool)
│   └── uia_helper.py          # Bridge Windows UIA (uiautomation + win32gui)
├── hub\
│   ├── roam_hub.py            # Hub durable + dashboard web + cursor arena
│   └── plugins\               # Workflow/plugin dichiarativi JSON
├── skill\
│   └── SKILL.md               # Istruzioni e regole operative
├── vendor\opensky\            # Runtime upstream saadkamal/opensky (gitignored)
└── freeroam.code-workspace    # Workspace VS Code
```

## Setup su un nuovo PC
```powershell
git clone https://github.com/nicostanzo/freeroam.git D:\freeroam
git clone --depth 1 https://github.com/saadkamal/opensky.git D:\freeroam\vendor\opensky
cd D:\freeroam\vendor\opensky; npm install --omit=dev
```
Dipendenze Python per `uia_helper.py` e `roam_hub.py`:
```powershell
pip install uiautomation pywin32 mss pillow
```

## Avvio Hub locale
```powershell
python D:\freeroam\hub\roam_hub.py serve 3847
```
Poi apri `http://127.0.0.1:3847`.
