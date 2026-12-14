$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
$python = Join-Path (Get-Location) ".venv/Scripts/python.exe"
if (!(Test-Path -LiteralPath $python)) { throw "Run python -m venv .venv and install backend/requirements.txt first" }
if (!$env:EVENTMIND_MYSQL_PASSWORD) {
    $prompt = Read-Host "MySQL application password" -AsSecureString
    $env:EVENTMIND_MYSQL_PASSWORD = [System.Net.NetworkCredential]::new("", $prompt).Password
}
if (!$env:EVENTMIND_DEMO_PASSWORD) {
    $prompt = Read-Host "Initial demo password (leave blank for an existing demo)" -AsSecureString
    $env:EVENTMIND_DEMO_PASSWORD = [System.Net.NetworkCredential]::new("", $prompt).Password
}
& $python -m uvicorn backend.core.api:app --host 127.0.0.1 --port 8000 --workers 1
exit $LASTEXITCODE
