<#
.SYNOPSIS
    Build the Windows Langhar bundle and Inno Setup installer (Langhar-Setup.exe).

.DESCRIPTION
    1. Builds the Angular frontend (npm ci && npm run build).
    2. Creates/updates a Python virtual environment and installs backend[packaging].
    3. Runs PyInstaller on packaging/windows/langhar.spec (--onedir) to produce dist/langhar/.
    4. Optionally bundles the portable Firebase runtime (-BundleFirebase).
    5. Compiles packaging/windows/installer.iss with Inno Setup 6 to produce dist/langhar-windows-x64-setup.exe.
    6. Optionally packages dist/langhar/ into dist/langhar-windows-x64.zip (-Zip).

.EXAMPLE
    .\packaging\windows\build.ps1
    .\packaging\windows\build.ps1 -BundleFirebase
    .\packaging\windows\build.ps1 -SkipInstaller -Zip
#>

[CmdletBinding()]
param(
    [string]$Python = "python",
    [string]$AppVersion = "0.1.0",
    [switch]$SkipFrontend,
    [switch]$BundleFirebase,
    [switch]$SkipInstaller,
    [switch]$Zip
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

function Assert-LastExitCode {
    param([string]$Step)
    if ($LASTEXITCODE -ne 0) {
        throw "$Step failed with exit code $LASTEXITCODE."
    }
}

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$FrontendDir = Join-Path $RepoRoot "frontend"
$BackendDir = Join-Path $RepoRoot "backend"
$SpecPath = Join-Path $RepoRoot "packaging\windows\langhar.spec"
$VenvDir = Join-Path $BackendDir ".venv-packaging"
$DistDir = Join-Path $RepoRoot "dist"
$WorkDir = Join-Path $RepoRoot "build\pyinstaller"

Write-Host "Repo root: $RepoRoot" -ForegroundColor Cyan

if (-not $SkipFrontend) {
    Write-Host "`n[1/3] Building Angular frontend..." -ForegroundColor Cyan
    Push-Location $FrontendDir
    try {
        npm ci
        Assert-LastExitCode "npm ci"
        npm run build
        Assert-LastExitCode "npm run build"
    }
    finally {
        Pop-Location
    }
}
else {
    Write-Host "`n[1/3] Skipping Angular frontend build (-SkipFrontend)." -ForegroundColor Yellow
}

$FrontendBrowserDist = Join-Path $FrontendDir "dist\frontend\browser"
if (-not (Test-Path $FrontendBrowserDist)) {
    throw "Expected Angular build output not found at: $FrontendBrowserDist"
}

Write-Host "`n[2/3] Setting up Python packaging environment..." -ForegroundColor Cyan
if (-not (Test-Path $VenvDir)) {
    & $Python -m venv $VenvDir
    Assert-LastExitCode "python -m venv"
}

$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$VenvPyInstaller = Join-Path $VenvDir "Scripts\pyinstaller.exe"

$uvCmd = Get-Command "uv" -ErrorAction SilentlyContinue
if ($uvCmd) {
    & $uvCmd.Source pip install --python $VenvPython -e "$BackendDir[packaging]"
    Assert-LastExitCode "uv pip install backend[packaging]"
}
else {
    & $VenvPython -m pip install -e "$BackendDir[packaging]"
    Assert-LastExitCode "pip install backend[packaging]"
}

Write-Host "`n[3/3] Running PyInstaller..." -ForegroundColor Cyan
if (-not (Test-Path $SpecPath)) {
    throw "PyInstaller spec not found at: $SpecPath"
}

Push-Location $RepoRoot
try {
    & $VenvPyInstaller --noconfirm --clean --distpath $DistDir --workpath $WorkDir $SpecPath
    Assert-LastExitCode "pyinstaller"
}
finally {
    Pop-Location
}

$BundleDir = Join-Path $DistDir "langhar"
$ExePath = Join-Path $BundleDir "langhar.exe"
if (-not (Test-Path $ExePath)) {
    throw "Expected executable not found at: $ExePath"
}

Write-Host "`nPyInstaller bundle succeeded: $BundleDir" -ForegroundColor Green

if ($BundleFirebase) {
    Write-Host "`n[3.5/4] Bundling portable Firebase runtime..." -ForegroundColor Cyan
    $BundleFirebaseScript = Join-Path $PSScriptRoot "bundle-firebase.ps1"
    & $BundleFirebaseScript
    Assert-LastExitCode "bundle-firebase.ps1"
}

if (-not $SkipInstaller) {
    Write-Host "`n[4/4] Building Inno Setup installer..." -ForegroundColor Cyan
    $IssPath = Join-Path $RepoRoot "packaging\windows\installer.iss"
    if (-not (Test-Path $IssPath)) {
        throw "Inno Setup script not found at: $IssPath"
    }

    $IsccCmd = Get-Command "ISCC.exe" -ErrorAction SilentlyContinue
    $IsccPath = if ($IsccCmd) { $IsccCmd.Source } else { $null }
    if (-not $IsccPath) {
        $Candidates = @(
            (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"),
            (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe"),
            (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe")
        )
        $IsccPath = $Candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
    }
    if (-not $IsccPath) {
        throw "Inno Setup 6 (ISCC.exe) was not found. Install Inno Setup 6 or pass -SkipInstaller."
    }

    & $IsccPath "/DAppVersion=$AppVersion" $IssPath
    Assert-LastExitCode "ISCC.exe"

    $InstallerPath = Join-Path $DistDir "langhar-windows-x64-setup.exe"
    if (-not (Test-Path $InstallerPath)) {
        throw "Expected installer not found at: $InstallerPath"
    }
    Write-Host "Installer created: $InstallerPath" -ForegroundColor Green
}
else {
    Write-Host "`n[4/4] Skipping Inno Setup installer (-SkipInstaller)." -ForegroundColor Yellow
}

if ($Zip) {
    $ZipPath = Join-Path $DistDir "langhar-windows-x64.zip"
    if (Test-Path $ZipPath) {
        Remove-Item $ZipPath -Force
    }
    Compress-Archive -Path $BundleDir -DestinationPath $ZipPath
    Write-Host "Created portable archive: $ZipPath" -ForegroundColor Green
}
