param(
    [string]$HostName = "127.0.0.1",
    [int]$Port = 8765,
    [int]$TimeoutSeconds = 10
)

$ErrorActionPreference = "Stop"
$baseUrl = "http://${HostName}:${Port}"

try {
    $health = Invoke-RestMethod -Uri "$baseUrl/api/health" -Method Get -TimeoutSec 2
} catch {
    Write-Output "MyTube is not running at $baseUrl."
    exit 0
}

if ($health.app_name -ne "MyTube" -or $health.status -ne "ok") {
    Write-Error "Service at $baseUrl is not MyTube; refusing to stop it."
    exit 1
}

$serverPid = $null
if ($health.PSObject.Properties.Name -contains "pid" -and $health.pid) {
    $serverPid = [int]$health.pid
}

try {
    Invoke-RestMethod -Uri "$baseUrl/api/shutdown" -Method Post -ContentType "application/json" -Body "{}" -TimeoutSec 5 | Out-Null
} catch {
    Write-Error "Failed to send shutdown request to $baseUrl : $_"
    exit 1
}

function Test-PortOpen {
    param([string]$TargetHost, [int]$TargetPort)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect($TargetHost, $TargetPort, $null, $null)
        if (-not $iar.AsyncWaitHandle.WaitOne(200, $false)) {
            return $false
        }
        $client.EndConnect($iar)
        return $true
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 250
    $portOpen = Test-PortOpen -TargetHost $HostName -TargetPort $Port
    $pidAlive = $false
    if ($serverPid) {
        $pidAlive = $null -ne (Get-Process -Id $serverPid -ErrorAction SilentlyContinue)
    }
    if (-not $portOpen -and -not $pidAlive) {
        Write-Output "MyTube stopped cleanly."
        exit 0
    }
}

Write-Warning "Shutdown was requested, but MyTube is still running or holding port $Port at $baseUrl."
exit 1
