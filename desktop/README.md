# HIRO as a desktop app

Run HIRO like a normal app — double-click, no terminal, no login.

## One-time setup
```powershell
cd path\to\HIRO
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -r requirements-desktop.txt
```
You also need **Docker Desktop** and **Ollama** installed and running
(`ollama pull llama3.1:8b` and `ollama pull nomic-embed-text` once).

## Launch
Double-click **`HIRO.bat`** (in the project root).

It starts everything in the background, drops a 🧠 icon in your **system tray**, and
opens **http://localhost:8000** — straight into the chat, no login (LOCAL_MODE).

Tray menu:
- **Open HIRO** — reopen the browser tab.
- **Quit** — stop the worker + API (infra keeps running; `docker compose down` to stop it too).

Tip: right-click `HIRO.bat` → *Send to → Desktop (create shortcut)*, then set the
shortcut's icon to `web/public/hiro-logo.svg` (converted to .ico) for a proper app feel.

## Notes
- First launch takes ~10–30s while infra starts and the API comes up.
- Logs are written to `src_worker.log` / `src_api.log` in the project root if you need to debug.
- To make a single distributable `.exe`, PyInstaller works, but the launcher runs the
  app via `python -m src...`, so ship it alongside the project + venv rather than fully
  frozen. The `.bat` is the simplest, most reliable option.
