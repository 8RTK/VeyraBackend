$ErrorActionPreference = 'Stop'
$listeners = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
foreach ($serverId in ($listeners.OwningProcess | Select-Object -Unique)) {
    if (-not $serverId) { continue }
    $server = Get-CimInstance Win32_Process -Filter "ProcessId = $serverId"
    if ($server.CommandLine -notmatch 'uvicorn\s+app\.main:app') {
        throw "Port 8000 belongs to another program (PID $serverId); it was not stopped."
    }
    Stop-Process -Id $serverId
    Write-Output "Backend stopped (PID $serverId)."
}
if (-not $listeners) { Write-Output 'Backend is already stopped.' }
