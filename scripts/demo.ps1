# Starts PostgreSQL, the backend and the frontend, then opens the sign-in page.
. "$PSScriptRoot\_common.ps1"
Start-Database
Invoke-MigrateAndSeed
$backend = Start-Process -PassThru -NoNewWindow -WorkingDirectory backend `
    -FilePath "backend\.venv\Scripts\uvicorn.exe" -ArgumentList "app.main:app", "--port", $BackendPort
try {
    Push-Location frontend
    npm run dev -- --open /signin
} finally {
    Pop-Location
    Stop-Process -Id $backend.Id -ErrorAction SilentlyContinue
}
