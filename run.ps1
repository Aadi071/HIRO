# HIRO — one-command local launcher (no login, single user).
# Usage:  .\run.ps1
# Starts infra, applies migrations, and launches the worker + API using the venv's
# own Python (avoids the conda-base shadowing that breaks 'python -m ...').

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path $py)) {
    Write-Host "Creating virtualenv..." -ForegroundColor Cyan
    python -m venv (Join-Path $root ".venv")
    & $py -m pip install --upgrade pip
    & $py -m pip install -r (Join-Path $root "requirements.txt")
}

# Turn on no-login local mode for this run.
$env:LOCAL_MODE = "true"

Write-Host "Starting infrastructure (Postgres + Redis + MinIO)..." -ForegroundColor Cyan
docker compose up -d | Out-Null
Start-Sleep -Seconds 3

Write-Host "Applying migrations..." -ForegroundColor Cyan
& (Join-Path $root ".venv\Scripts\alembic.exe") upgrade head

Write-Host "Launching worker + API..." -ForegroundColor Cyan
# Worker in a new window; API in this one.
Start-Process -FilePath $py -ArgumentList "-m","src.worker" -WorkingDirectory $root
Write-Host "HIRO is starting at http://localhost:8000  (Ctrl+C to stop the API)" -ForegroundColor Green
& $py -m src.api
