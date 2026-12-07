$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
$runtimeDir = Join-Path $projectRoot '.runtime'
New-Item -ItemType Directory -Force -Path $runtimeDir | Out-Null
if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
    Write-Output 'Port 8000 is already in use. No additional server started.'
    exit 0
}
$serverProcess = Start-Process -FilePath (Join-Path $projectRoot '.venv/Scripts/python.exe') `
    -ArgumentList '-m uvicorn app.main:app --host 127.0.0.1 --port 8000' `
    -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $runtimeDir 'backend.stdout.log') `
    -RedirectStandardError (Join-Path $runtimeDir 'backend.stderr.log')
$serverProcess.Id | Set-Content (Join-Path $runtimeDir 'backend.pid')
Write-Output "Backend process started: $($serverProcess.Id)"
