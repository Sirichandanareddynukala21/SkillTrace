# Shared setup for the Windows scripts: .env, Python venv, node modules, database.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$Py = "backend\.venv\Scripts\python.exe"

if (-not (Test-Path .env)) { Copy-Item .env.example .env }
$BackendPort = "8010"
foreach ($line in Get-Content .env) {
    if ($line -match '^BACKEND_PORT=(.+)$') { $BackendPort = $Matches[1] }
}
if (-not (Test-Path $Py)) {
    py -3.11 -m venv backend\.venv
    & $Py -m pip install -q -r backend\requirements.txt
}
if (-not (Test-Path frontend\node_modules)) {
    Push-Location frontend; npm ci; Pop-Location
}

function Start-Database { docker compose up -d --wait db }

function Invoke-MigrateAndSeed {
    Push-Location backend; & .venv\Scripts\alembic.exe upgrade head; Pop-Location
    & $Py scripts\seed_demo.py
}
