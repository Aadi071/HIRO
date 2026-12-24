# HIRO — one-time installer.
# Sets up the virtualenv + dependencies and drops a Desktop shortcut so you can
# launch HIRO like a normal app. Run once:  .\install.ps1
#
# Prereqs: Python 3.12, Docker Desktop, and Ollama installed.

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\python.exe"

Write-Host "HIRO installer" -ForegroundColor Magenta

# 1. Virtualenv
if (-not (Test-Path $py)) {
    Write-Host "Creating virtualenv (.venv)..." -ForegroundColor Cyan
    python -m venv (Join-Path $root ".venv")
}

# 2. Dependencies (server + desktop launcher)
Write-Host "Installing dependencies..." -ForegroundColor Cyan
& $py -m pip install --upgrade pip
& $py -m pip install -r (Join-Path $root "requirements.txt")
& $py -m pip install -r (Join-Path $root "requirements-desktop.txt")

# 3. .env
$envFile = Join-Path $root ".env"
if (-not (Test-Path $envFile)) {
    Copy-Item (Join-Path $root ".env.example") $envFile
    Write-Host "Created .env (edit it to add optional keys)." -ForegroundColor DarkGray
}

# 4. Ollama models (best-effort)
Write-Host "Pulling Ollama models (skip if already present)..." -ForegroundColor Cyan
try { ollama pull llama3.1:8b; ollama pull nomic-embed-text } catch { Write-Host "  (Ollama not found — install from ollama.com and pull models later.)" -ForegroundColor Yellow }

# 5. Desktop shortcut -> HIRO.bat
Write-Host "Creating Desktop shortcut..." -ForegroundColor Cyan
$desktop = [Environment]::GetFolderPath("Desktop")
$lnk = Join-Path $desktop "HIRO.lnk"
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnk)
$sc.TargetPath = Join-Path $root "HIRO.bat"
$sc.WorkingDirectory = $root
$sc.Description = "HIRO — your local second brain"
$icon = Join-Path $root "web\public\hiro.ico"
if (Test-Path $icon) { $sc.IconLocation = $icon }
$sc.Save()

Write-Host ""
Write-Host "Done. Launch HIRO from the Desktop shortcut, or double-click HIRO.bat." -ForegroundColor Green
Write-Host "(Make sure Docker Desktop and Ollama are running first.)" -ForegroundColor DarkGray
