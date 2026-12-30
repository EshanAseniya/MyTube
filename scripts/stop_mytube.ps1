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

try {
    Invoke-RestMethod -Uri "$baseUrl/api/shutdown" -Method Post -ContentType "application/json" -Body "{}" -TimeoutSec 5 | Out-Null
} catch {
    Write-Error "Failed to send shutdown request to $baseUrl : $_"
    exit 1
}

$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 250
    try {
        Invoke-RestMethod -Uri "$baseUrl/api/health" -Method Get -TimeoutSec 1 | Out-Null
    } catch {
        Write-Output "MyTube stopped cleanly."
        exit 0
    }
}

Write-Warning "Shutdown was requested, but MyTube is still responding at $baseUrl."
exit 1
