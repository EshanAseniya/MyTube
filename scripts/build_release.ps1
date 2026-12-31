param(
    [switch]$SkipBackend,
    [switch]$SkipFrontend
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BinDir = Join-Path $RepoRoot "bin"
$FrontendDir = Join-Path $RepoRoot "frontend"
$FrontendDistIndex = Join-Path $FrontendDir "dist\index.html"
$BackendBuildScript = Join-Path $RepoRoot "scripts\build_backend.ps1"
$SidecarDir = Join-Path $RepoRoot "build\sidecar\mytube-backend"
$SidecarExe = Join-Path $SidecarDir "mytube-backend.exe"
$SidecarInternal = Join-Path $SidecarDir "_internal"
$StagingRoot = Join-Path $RepoRoot "src-tauri\resources"
$StagedBackendDir = Join-Path $StagingRoot "backend\mytube-backend"
$StagedBinDir = Join-Path $StagingRoot "bin"
$StagedMpvDir = Join-Path $StagedBinDir "mpv"
$BuildDir = Join-Path $RepoRoot "build"
$TauriConfigOverride = Join-Path $BuildDir "tauri-release-override.json"
$NsisBundleDir = Join-Path $RepoRoot "src-tauri\target\release\bundle\nsis"

function Copy-DirectoryFiltered {
    param(
        [Parameter(Mandatory = $true)][string]$SourceDir,
        [Parameter(Mandatory = $true)][string]$DestinationDir,
        [string[]]$ExcludeDirNames = @()
    )

    New-Item -ItemType Directory -Path $DestinationDir -Force | Out-Null
    $Entries = Get-ChildItem -LiteralPath $SourceDir -Force
    foreach ($Entry in $Entries) {
        if ($Entry.PSIsContainer) {
            $IsExcluded = $false
            foreach ($Excl in $ExcludeDirNames) {
                if ($Entry.Name.Equals($Excl, [System.StringComparison]::OrdinalIgnoreCase)) {
                    $IsExcluded = $true
                    break
                }
            }
            if ($IsExcluded) {
                Write-Host "[build_release] Excluding directory: $($Entry.FullName)"
                continue
            }
            $ChildDest = Join-Path $DestinationDir $Entry.Name
            Copy-DirectoryFiltered -SourceDir $Entry.FullName -DestinationDir $ChildDest -ExcludeDirNames $ExcludeDirNames
        } else {
            Copy-Item -LiteralPath $Entry.FullName -Destination (Join-Path $DestinationDir $Entry.Name) -Force
        }
    }
}

# 1. Validate required portable media binaries in ./bin/ before building/staging.
Write-Host "[build_release] Validating required media binaries in $BinDir..."
$FfmpegExe = Join-Path $BinDir "ffmpeg.exe"
$FfprobeExe = Join-Path $BinDir "ffprobe.exe"
$MpvDir = Join-Path $BinDir "mpv"
$MpvExe = Join-Path $MpvDir "mpv.exe"

$Missing = @()
if (-not (Test-Path -LiteralPath $FfmpegExe -PathType Leaf)) { $Missing += "bin\ffmpeg.exe" }
if (-not (Test-Path -LiteralPath $FfprobeExe -PathType Leaf)) { $Missing += "bin\ffprobe.exe" }
if (-not (Test-Path -LiteralPath $MpvExe -PathType Leaf)) { $Missing += "bin\mpv\mpv.exe" }

if ($Missing.Count -gt 0) {
    throw "Required portable media binaries are missing: $($Missing -join ', '). Place them in ./bin/ before running build_release.ps1."
}
Write-Host "[build_release] Verified ffmpeg.exe, ffprobe.exe, and mpv/mpv.exe."

# 2. Build frontend/dist (unless -SkipFrontend).
if ($SkipFrontend) {
    Write-Host "[build_release] Skipping frontend build (-SkipFrontend)."
    if (-not (Test-Path -LiteralPath $FrontendDistIndex -PathType Leaf)) {
        throw "Frontend build output not found at $FrontendDistIndex. Re-run without -SkipFrontend."
    }
} else {
    Write-Host "[build_release] Building frontend/dist..."
    & npm --prefix $FrontendDir run build
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend build failed with exit code $LASTEXITCODE."
    }
    if (-not (Test-Path -LiteralPath $FrontendDistIndex -PathType Leaf)) {
        throw "Expected frontend output not found at $FrontendDistIndex."
    }
}

# 3. Build frozen Python --onedir sidecar (unless -SkipBackend).
if ($SkipBackend) {
    Write-Host "[build_release] Skipping backend sidecar build (-SkipBackend)."
    if (-not (Test-Path -LiteralPath $SidecarExe -PathType Leaf) -or -not (Test-Path -LiteralPath $SidecarInternal -PathType Container)) {
        throw "Frozen backend sidecar not found at $SidecarDir. Re-run without -SkipBackend."
    }
} else {
    Write-Host "[build_release] Building frozen Python backend sidecar..."
    & powershell -ExecutionPolicy Bypass -File $BackendBuildScript
    if ($LASTEXITCODE -ne 0) {
        throw "Backend sidecar build failed with exit code $LASTEXITCODE."
    }
}

# 4. Clean and stage resources into gitignored src-tauri/resources/.
Write-Host "[build_release] Staging resources into $StagingRoot..."
if (Test-Path -LiteralPath $StagingRoot) {
    Remove-Item -LiteralPath $StagingRoot -Recurse -Force
}
New-Item -ItemType Directory -Path (Split-Path -Parent $StagedBackendDir) -Force | Out-Null
New-Item -ItemType Directory -Path $StagedBinDir -Force | Out-Null

# Stage PyInstaller --onedir sidecar.
Copy-Item -LiteralPath $SidecarDir -Destination $StagedBackendDir -Recurse -Force

# Stage ffmpeg.exe, ffprobe.exe, and any shared *.dlls directly under ./bin/.
Copy-Item -LiteralPath $FfmpegExe -Destination (Join-Path $StagedBinDir "ffmpeg.exe") -Force
Copy-Item -LiteralPath $FfprobeExe -Destination (Join-Path $StagedBinDir "ffprobe.exe") -Force

$SharedDlls = @(Get-ChildItem -LiteralPath $BinDir -Filter "*.dll" -File -ErrorAction SilentlyContinue)
foreach ($Dll in $SharedDlls) {
    Copy-Item -LiteralPath $Dll.FullName -Destination (Join-Path $StagedBinDir $Dll.Name) -Force
}

# Stage ./bin/mpv/ while excluding any personal dev portable_config/ directory.
Copy-DirectoryFiltered -SourceDir $MpvDir -DestinationDir $StagedMpvDir -ExcludeDirNames @("portable_config")

# Verify staged structure.
$ExpectedStaged = @(
    (Join-Path $StagedBackendDir "mytube-backend.exe"),
    (Join-Path $StagedBinDir "ffmpeg.exe"),
    (Join-Path $StagedBinDir "ffprobe.exe"),
    (Join-Path $StagedMpvDir "mpv.exe")
)
foreach ($PathToCheck in $ExpectedStaged) {
    if (-not (Test-Path -LiteralPath $PathToCheck -PathType Leaf)) {
        throw "Expected staged resource missing: $PathToCheck"
    }
}
if (Test-Path -LiteralPath (Join-Path $StagedMpvDir "portable_config")) {
    throw "portable_config must not be staged into release resources."
}

$StagedFiles = @(Get-ChildItem -LiteralPath $StagingRoot -Recurse -File)
$StagedBytes = ($StagedFiles | Measure-Object -Property Length -Sum).Sum
$StagedMB = [math]::Round($StagedBytes / 1MB, 2)
Write-Host "[build_release] Staged $($StagedFiles.Count) files ($StagedMB MB) in $StagingRoot."

# 5. Run Tauri NSIS build (with beforeBuildCommand disabled because step 2 handled frontend).
New-Item -ItemType Directory -Path $BuildDir -Force | Out-Null
'{"build":{"beforeBuildCommand":""}}' | Set-Content -LiteralPath $TauriConfigOverride -Encoding UTF8

$LocalTauriCmd = Join-Path $FrontendDir "node_modules\.bin\tauri.cmd"
$CargoTauriCmd = Get-Command "cargo-tauri" -ErrorAction SilentlyContinue

Write-Host "[build_release] Running Tauri NSIS build..."
Push-Location $RepoRoot
try {
    if (Test-Path -LiteralPath $LocalTauriCmd -PathType Leaf) {
        & $LocalTauriCmd build --bundles nsis --config $TauriConfigOverride
    } elseif ($null -ne $CargoTauriCmd) {
        & cargo tauri build --bundles nsis --config $TauriConfigOverride
    } else {
        & npx --yes @tauri-apps/cli build --bundles nsis --config $TauriConfigOverride
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Tauri NSIS build failed with exit code $LASTEXITCODE."
    }
} finally {
    Pop-Location
}

# 6. Locate final NSIS installer and print path, size in MB, and SHA-256 hash.
if (-not (Test-Path -LiteralPath $NsisBundleDir -PathType Container)) {
    throw "NSIS bundle output directory not found: $NsisBundleDir"
}

$Installers = @(Get-ChildItem -LiteralPath $NsisBundleDir -Filter "*.exe" -File | Sort-Object LastWriteTime -Descending)
if ($Installers.Count -eq 0) {
    throw "No NSIS .exe installer found in $NsisBundleDir"
}

$Installer = $Installers[0]
$SizeBytes = $Installer.Length
$SizeMB = [math]::Round($SizeBytes / 1MB, 2)
$Sha256 = (Get-FileHash -LiteralPath $Installer.FullName -Algorithm SHA256).Hash

Write-Host ""
Write-Host "[build_release] Release build succeeded!"
Write-Host "[build_release] Installer : $($Installer.FullName)"
Write-Host "[build_release] Size      : $SizeMB MB ($SizeBytes bytes)"
Write-Host "[build_release] SHA-256   : $Sha256"
