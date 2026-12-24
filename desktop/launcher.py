"""HIRO desktop launcher — a system-tray app.

Double-click HIRO.bat (or run this) and it:
  1. starts infra (docker compose) + applies migrations,
  2. launches the worker + API in the background (no console windows),
  3. waits for the API to be healthy, then opens your browser,
  4. sits in the system tray with an "Open HIRO" / "Quit" menu.

Runs in LOCAL_MODE (no login) — it's your personal second brain.
Requires: pystray + pillow (see requirements-desktop.txt), Docker Desktop, Ollama.
"""
import os
import pathlib
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

from PIL import Image, ImageDraw
import pystray

ROOT = pathlib.Path(__file__).resolve().parent.parent
URL = "http://localhost:8000"
os.environ.setdefault("LOCAL_MODE", "true")

_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_procs: list[subprocess.Popen] = []


def _spawn(module: str) -> None:
    """Start a background python -m <module> using THIS interpreter (the venv's)."""
    logf = open(ROOT / f"{module.replace('.', '_')}.log", "a", buffering=1)
    p = subprocess.Popen(
        [sys.executable, "-m", module],
        cwd=str(ROOT),
        stdout=logf,
        stderr=subprocess.STDOUT,
        creationflags=_NO_WINDOW,
        env=os.environ.copy(),
    )
    _procs.append(p)


def _run(cmd: list[str]) -> None:
    try:
        subprocess.run(cmd, cwd=str(ROOT), creationflags=_NO_WINDOW, timeout=120)
    except Exception:
        pass


def _startup() -> None:
    _run(["docker", "compose", "up", "-d"])           # best-effort: bring up infra
    time.sleep(3)
    _run([sys.executable, "-m", "alembic", "upgrade", "head"])
    _spawn("src.worker")
    _spawn("src.api")
    for _ in range(90):                                # wait up to ~90s for the API
        try:
            with urllib.request.urlopen(URL + "/health", timeout=1) as r:
                if r.status == 200:
                    break
        except Exception:
            time.sleep(1)
    webbrowser.open(URL)


def _icon_image() -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([8, 12, 56, 60], fill=(124, 58, 237, 255))      # head
    d.ellipse([28, 3, 37, 12], fill=(34, 211, 238, 255))       # curiosity spark
    d.ellipse([21, 30, 30, 39], fill=(255, 255, 255, 255))     # eyes
    d.ellipse([36, 30, 45, 39], fill=(255, 255, 255, 255))
    return img


def _open(icon, item):
    webbrowser.open(URL)


def _quit(icon, item):
    for p in _procs:
        try:
            p.terminate()
        except Exception:
            pass
    icon.stop()


def main() -> None:
    threading.Thread(target=_startup, daemon=True).start()
    menu = pystray.Menu(
        pystray.MenuItem("Open HIRO", _open, default=True),
        pystray.MenuItem("Quit", _quit),
    )
    pystray.Icon("HIRO", _icon_image(), "HIRO — Second Brain", menu).run()


if __name__ == "__main__":
    main()
