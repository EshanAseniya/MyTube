[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$ShortcutPath = "",
    [string]$ShortcutName = "MyTube.lnk"
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$launcherScript = Join-Path $PSScriptRoot "launch.pyw"
if (-not (Test-Path -LiteralPath $launcherScript)) {
    throw "Launcher script not found: $launcherScript"
}

$venvPythonw = Join-Path $repoRoot ".venv\Scripts\pythonw.exe"
$venvPython = Join-Path $repoRoot ".venv\Scripts\python.exe"
if (Test-Path -LiteralPath $venvPythonw) {
    $targetPath = $venvPythonw
} elseif (Get-Command "pyw.exe" -ErrorAction SilentlyContinue) {
    $targetPath = (Get-Command "pyw.exe").Source
} elseif (Test-Path -LiteralPath $venvPython) {
    $targetPath = $venvPython
} else {
    throw "Could not find .venv\Scripts\pythonw.exe or pyw.exe."
}

$iconPath = Join-Path $repoRoot "frontend\public\favicon.ico"
if (-not $ShortcutPath) {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $ShortcutPath = Join-Path $desktop $ShortcutName
}

$parentDir = Split-Path -Parent $ShortcutPath
if ($parentDir -and -not (Test-Path -LiteralPath $parentDir)) {
    New-Item -ItemType Directory -Path $parentDir -Force | Out-Null
}

$arguments = "`"$launcherScript`""

if ($PSCmdlet.ShouldProcess($ShortcutPath, "Create MyTube desktop shortcut")) {
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($ShortcutPath)
    $shortcut.TargetPath = $targetPath
    $shortcut.Arguments = $arguments
    $shortcut.WorkingDirectory = $repoRoot
    $shortcut.Description = "Launch MyTube"
    $shortcut.WindowStyle = 7
    if (Test-Path -LiteralPath $iconPath) {
        $shortcut.IconLocation = "$iconPath,0"
    }
    $shortcut.Save()
    Write-Output "Created shortcut: $ShortcutPath"
}
