# Drops and recreates the database, then migrates and seeds the demo users.
. "$PSScriptRoot\_common.ps1"
Start-Database
docker compose exec -T db psql -U skilltrace -d postgres `
    -c "DROP DATABASE IF EXISTS skilltrace WITH (FORCE)" -c "CREATE DATABASE skilltrace"
Invoke-MigrateAndSeed
