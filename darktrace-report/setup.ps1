$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
python -m venv .venv
.\.venv\Scripts\pip install -U pip
.\.venv\Scripts\pip install -r requirements.txt
if (-not (Test-Path .env)) {
  Copy-Item env.example .env
  Write-Host "Created .env — edit DARKTRACE_* tokens."
}
Write-Host "Setup complete. run.bat verify"
