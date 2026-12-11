<#
.SYNOPSIS
    Assemble a portable, offline-ready Firebase Firestore Emulator runtime for Windows.

.DESCRIPTION
    Creates <OutputDir> (default: dist\firebase-runtime) containing:
      - node\           Portable Node.js (win-x64)
      - jre\            Portable Eclipse Temurin JRE 21 (win-x64)
      - firebase-tools\ firebase-tools npm package
      - emulators-cache\ Pre-downloaded Firestore emulator JARs for offline startup
      - project\        firebase.json, firestore.rules, firestore.indexes.json
#>

[CmdletBinding()]
param(
    [string]$OutputDir = ""
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
if (-not $OutputDir) {
    $OutputDir = Join-Path $RepoRoot "dist\firebase-runtime"
}

$WorkDir = Join-Path $RepoRoot "build\firebase-bundle"
New-Item -ItemType Directory -Force -Path $WorkDir | Out-Null

if (Test-Path $OutputDir) {
    Remove-Item $OutputDir -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null

# 1. Portable Node.js (v22 LTS win-x64)
Write-Host "[1/4] Downloading portable Node.js (win-x64)..." -ForegroundColor Cyan
$NodeVersion = "v22.14.0"
try {
    $index = Invoke-RestMethod -Uri "https://nodejs.org/dist/index.json" -TimeoutSec 15
    $lts = $index | Where-Object { $_.version -like "v22.*" -and $_.files -contains "win-x64-zip" } | Select-Object -First 1
    if ($lts) { $NodeVersion = $lts.version }
}
catch {
    Write-Warning "Could not query nodejs.org/dist/index.json, falling back to $NodeVersion"
}

$NodeZip = Join-Path $WorkDir "node-$NodeVersion-win-x64.zip"
if (-not (Test-Path $NodeZip)) {
    Invoke-WebRequest -Uri "https://nodejs.org/dist/$NodeVersion/node-$NodeVersion-win-x64.zip" -OutFile $NodeZip
}
$NodeExtract = Join-Path $WorkDir "node-extract"
if (Test-Path $NodeExtract) { Remove-Item $NodeExtract -Recurse -Force }
Expand-Archive -Path $NodeZip -DestinationPath $NodeExtract -Force
$NodeInner = Get-ChildItem $NodeExtract -Directory | Select-Object -First 1
Move-Item -Path $NodeInner.FullName -Destination (Join-Path $OutputDir "node")

$NodeDir = Join-Path $OutputDir "node"
$NodeExe = Join-Path $NodeDir "node.exe"
$NpmCmd = Join-Path $NodeDir "npm.cmd"

# 2. Portable Eclipse Temurin JRE 21 (win-x64)
Write-Host "[2/4] Downloading portable Eclipse Temurin JRE 21 (win-x64)..." -ForegroundColor Cyan
$JreZip = Join-Path $WorkDir "temurin-jre21-win-x64.zip"
if (-not (Test-Path $JreZip)) {
    Invoke-WebRequest -Uri "https://api.adoptium.net/v3/binary/latest/21/ga/windows/x64/jre/hotspot/normal/eclipse" -OutFile $JreZip
}
$JreExtract = Join-Path $WorkDir "jre-extract"
if (Test-Path $JreExtract) { Remove-Item $JreExtract -Recurse -Force }
Expand-Archive -Path $JreZip -DestinationPath $JreExtract -Force
$JreInner = Get-ChildItem $JreExtract -Directory | Select-Object -First 1
Move-Item -Path $JreInner.FullName -Destination (Join-Path $OutputDir "jre")

$JreDir = Join-Path $OutputDir "jre"
$JreBin = Join-Path $JreDir "bin"

# 3. Install firebase-tools locally
Write-Host "[3/4] Installing firebase-tools..." -ForegroundColor Cyan
$FirebaseToolsDir = Join-Path $OutputDir "firebase-tools"
New-Item -ItemType Directory -Force -Path $FirebaseToolsDir | Out-Null

$prevPath = $env:PATH
$prevJavaHome = $env:JAVA_HOME
try {
    $env:JAVA_HOME = $JreDir
    $env:PATH = "$NodeDir;$JreBin;$prevPath"

    & $NpmCmd install --prefix $FirebaseToolsDir --no-save --omit=dev --no-audit --no-fund firebase-tools
    if ($LASTEXITCODE -ne 0) {
        throw "npm install firebase-tools failed with exit code $LASTEXITCODE"
    }

    # 4. Pre-download Firestore emulator JAR for offline usage
    Write-Host "[4/4] Pre-downloading Firestore emulator binary..." -ForegroundColor Cyan
    $FirebaseJs = Join-Path $FirebaseToolsDir "node_modules\firebase-tools\lib\bin\firebase.js"
    & $NodeExe $FirebaseJs setup:emulators:firestore
    if ($LASTEXITCODE -ne 0) {
        throw "firebase setup:emulators:firestore failed with exit code $LASTEXITCODE"
    }
}
finally {
    $env:PATH = $prevPath
    $env:JAVA_HOME = $prevJavaHome
}

$UserEmuCache = Join-Path $env:USERPROFILE ".cache\firebase\emulators"
$DestEmuCache = Join-Path $OutputDir "emulators-cache"
if (Test-Path $UserEmuCache) {
    Copy-Item -Path $UserEmuCache -Destination $DestEmuCache -Recurse -Force
}
else {
    Write-Warning "Expected emulator cache at $UserEmuCache was not found."
}

# 5. Copy Firebase project config files
$ProjectDir = Join-Path $OutputDir "project"
New-Item -ItemType Directory -Force -Path $ProjectDir | Out-Null
foreach ($file in @("firebase.json", "firestore.rules", "firestore.indexes.json")) {
    $src = Join-Path $RepoRoot $file
    if (Test-Path $src) {
        Copy-Item -Path $src -Destination (Join-Path $ProjectDir $file) -Force
    }
}

Write-Host "Portable Firebase runtime assembled at: $OutputDir" -ForegroundColor Green
