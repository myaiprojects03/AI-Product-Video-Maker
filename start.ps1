<#
  Starts the whole app with one command:

      .\start.ps1

  It runs the backend and the website, opens the site in your browser, and stops both
  when you press Ctrl+C. Use -NoBrowser to skip opening the browser.
#>
param([switch]$NoBrowser)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
$frontend = Join-Path $root "frontend"

function Stop-WithMessage($text) {
    Write-Host ""
    Write-Host $text -ForegroundColor Red
    exit 1
}

function Test-PortInUse($port) {
    [bool](Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
}

if (-not (Test-Path $python)) {
    Stop-WithMessage "The Python environment is missing. Follow the Setup section of the README first."
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Stop-WithMessage "Node.js is not installed. Install it from https://nodejs.org, then run this again."
}
foreach ($port in 8000, 5173) {
    if (Test-PortInUse $port) {
        Stop-WithMessage "Port $port is already in use. Close whatever is using it (maybe an earlier copy of this app) and try again."
    }
}
if (-not (Test-Path (Join-Path $frontend "node_modules"))) {
    Write-Host "Installing the website's packages (first run only)..." -ForegroundColor Cyan
    npm --prefix $frontend install
    if ($LASTEXITCODE -ne 0) { Stop-WithMessage "npm install failed." }
}

Write-Host "Starting the backend..." -ForegroundColor Cyan
$backend = Start-Process -FilePath $python -ArgumentList "backend\scripts\serve.py" `
    -WorkingDirectory $root -NoNewWindow -PassThru

try {
    # Wait until the backend answers, so the site never opens onto an error.
    $ready = $false
    for ($i = 0; $i -lt 60 -and -not $ready; $i++) {
        if ($backend.HasExited) { Stop-WithMessage "The backend stopped unexpectedly. Its error is shown above." }
        try {
            Invoke-WebRequest "http://127.0.0.1:8000/api/health" -UseBasicParsing -TimeoutSec 2 | Out-Null
            $ready = $true
        } catch { Start-Sleep -Milliseconds 500 }
    }
    if (-not $ready) { Stop-WithMessage "The backend did not start within 30 seconds." }

    Write-Host "Backend is ready. Starting the website..." -ForegroundColor Cyan
    Write-Host "Open http://localhost:5173  (press Ctrl+C here to stop everything)" -ForegroundColor Green
    if (-not $NoBrowser) {
        Start-Job { Start-Sleep -Seconds 3; Start-Process "http://localhost:5173" } | Out-Null
    }
    npm --prefix $frontend run dev
}
finally {
    if ($backend -and -not $backend.HasExited) {
        Write-Host "Stopping the backend..." -ForegroundColor Cyan
        taskkill /PID $backend.Id /T /F | Out-Null
    }
}
