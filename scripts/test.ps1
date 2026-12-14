# Runs the backend and frontend tests.
. "$PSScriptRoot\_common.ps1"
Push-Location backend; & .venv\Scripts\python.exe -m pytest -q; Pop-Location
Push-Location frontend; npm test; Pop-Location
