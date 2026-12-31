Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$BuildReqs = Join-Path $RepoRoot "backend\requirements-build.txt"
$SpecFile = Join-Path $RepoRoot "packaging\pyinstaller\mytube_backend.spec"
$DistRoot = Join-Path $RepoRoot "build\sidecar"
$WorkRoot = Join-Path $RepoRoot "build\pyinstaller"
$OutDir = Join-Path $DistRoot "mytube-backend"
$OutExe = Join-Path $OutDir "mytube-backend.exe"
$OutInternal = Join-Path $OutDir "_internal"

if (-not (Test-Path -LiteralPath $VenvPython)) {
    throw "Virtual environment Python not found at $VenvPython. Create .venv and install backend/requirements.txt first."
}

if (-not (Test-Path -LiteralPath $SpecFile)) {
    throw "PyInstaller spec not found at $SpecFile."
}

if (-not (Test-Path -LiteralPath $BuildReqs)) {
    throw "Build requirements file not found at $BuildReqs."
}

Write-Host "[build_backend] Checking PyInstaller in .venv..."
& $VenvPython -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('PyInstaller') else 1)"
if ($LASTEXITCODE -ne 0) {
    Write-Host "[build_backend] Installing build dependencies from backend\requirements-build.txt..."
    & $VenvPython -m pip install -r $BuildReqs
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install build requirements."
    }
}

$PyInstallerVer = & $VenvPython -c "import PyInstaller; print(PyInstaller.__version__)"
if ($LASTEXITCODE -ne 0) {
    throw "Failed to query PyInstaller version."
}
Write-Host "[build_backend] Using PyInstaller $PyInstallerVer"

foreach ($Dir in @($DistRoot, $WorkRoot)) {
    if (Test-Path -LiteralPath $Dir) {
        Write-Host "[build_backend] Cleaning $Dir..."
        Remove-Item -LiteralPath $Dir -Recurse -Force
    }
}

New-Item -ItemType Directory -Path $DistRoot -Force | Out-Null
New-Item -ItemType Directory -Path $WorkRoot -Force | Out-Null

Write-Host "[build_backend] Running PyInstaller..."
& $VenvPython -m PyInstaller --noconfirm --clean --distpath $DistRoot --workpath $WorkRoot $SpecFile
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed with exit code $LASTEXITCODE."
}

if (-not (Test-Path -LiteralPath $OutExe)) {
    throw "Expected executable not produced: $OutExe"
}
if (-not (Test-Path -LiteralPath $OutInternal)) {
    throw "Expected _internal directory not produced: $OutInternal"
}

$Files = Get-ChildItem -LiteralPath $OutDir -Recurse -File
$TotalBytes = ($Files | Measure-Object -Property Length -Sum).Sum
$TotalMB = [math]::Round($TotalBytes / 1MB, 2)
$ExeMB = [math]::Round((Get-Item -LiteralPath $OutExe).Length / 1MB, 2)

Write-Host "[build_backend] Build succeeded!"
Write-Host "[build_backend] Output dir : $OutDir"
Write-Host "[build_backend] Executable : $OutExe ($ExeMB MB)"
Write-Host "[build_backend] File count : $($Files.Count)"
Write-Host "[build_backend] Total size : $TotalMB MB ($TotalBytes bytes)"
