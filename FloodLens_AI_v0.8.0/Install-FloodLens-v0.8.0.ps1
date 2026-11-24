$ErrorActionPreference = 'Stop'

$projectRoot = Split-Path -Parent $PSScriptRoot
$sourceBackend = Join-Path $PSScriptRoot 'payload\backend\main.py'
$sourceAdmin = Join-Path $PSScriptRoot 'payload\website\src\Admin.tsx'
$targetBackend = Join-Path $projectRoot 'backend\main.py'
$targetAdmin = Join-Path $projectRoot 'website\src\Admin.tsx'
$websiteRoot = Join-Path $projectRoot 'website'
$backupRoot = Join-Path $projectRoot 'backups'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'

foreach ($path in @($sourceBackend, $sourceAdmin, $targetBackend, $targetAdmin, $websiteRoot)) {
    if (-not (Test-Path $path)) { throw "Required file or folder not found: $path" }
}

New-Item -ItemType Directory -Force -Path $backupRoot | Out-Null
$backendBackup = Join-Path $backupRoot "main.py.$stamp.v0.8.0.bak"
$adminBackup = Join-Path $backupRoot "Admin.tsx.$stamp.v0.8.0.bak"
Copy-Item $targetBackend $backendBackup
Copy-Item $targetAdmin $adminBackup
Write-Host "Backend backup created: $backendBackup" -ForegroundColor Green
Write-Host "Website backup created: $adminBackup" -ForegroundColor Green

try {
    Copy-Item $sourceBackend $targetBackend -Force
    Copy-Item $sourceAdmin $targetAdmin -Force
    Write-Host 'FloodLens AI v0.8.0 files copied.' -ForegroundColor Cyan

    $pythonExe = Join-Path $projectRoot 'backend\.venv\Scripts\python.exe'
    if (-not (Test-Path $pythonExe)) {
        $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
        if (-not $pythonCommand) { throw 'Python was not found. Restore backend\.venv or install Python.' }
        $pythonExe = $pythonCommand.Source
    }

    & $pythonExe -m py_compile $targetBackend
    if ($LASTEXITCODE -ne 0) { throw 'Backend Python syntax validation failed.' }
    Write-Host 'Backend syntax validation passed.' -ForegroundColor Green

    Push-Location $websiteRoot
    try {
        & npm.cmd run build
        $buildExit = $LASTEXITCODE
    }
    finally { Pop-Location }
    if ($buildExit -ne 0) { throw "Website production build failed with exit code $buildExit." }

    Write-Host ''
    Write-Host 'FloodLens AI v0.8.0 installed successfully.' -ForegroundColor Green
    Write-Host 'Restart the backend to apply SMS schema migrations and activate SMS delivery.' -ForegroundColor Yellow
    Write-Host 'Your SQLite database, existing reports, alerts, and uploaded photos were not replaced.' -ForegroundColor Green
}
catch {
    Write-Host "Installation failed: $($_.Exception.Message)" -ForegroundColor Red
    Copy-Item $backendBackup $targetBackend -Force
    Copy-Item $adminBackup $targetAdmin -Force
    Write-Host 'Previous backend and website files have been restored.' -ForegroundColor Yellow
    exit 1
}
