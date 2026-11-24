[CmdletBinding()]
param(
    [string]$ProjectRoot = $PSScriptRoot
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = (Resolve-Path $ProjectRoot).Path
$WebsiteRoot = Join-Path $ProjectRoot 'website'
$BackendMain = Join-Path $ProjectRoot 'backend\main.py'
$PatchRoot = Join-Path $PSScriptRoot 'patch'
$Timestamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$BackupRoot = Join-Path $ProjectRoot ".hydrosentry-v1.1-m1-backup-$Timestamp"

$Files = @(
    @{ Source = Join-Path $PatchRoot 'src\ReportForm.tsx'; Destination = Join-Path $WebsiteRoot 'src\ReportForm.tsx' },
    @{ Source = Join-Path $PatchRoot 'src\App.css'; Destination = Join-Path $WebsiteRoot 'src\App.css' },
    @{ Source = Join-Path $PatchRoot 'backend\main.py'; Destination = $BackendMain }
)

Write-Host 'HYDROSENTRY v1.1 - Milestone 1 installer' -ForegroundColor Cyan
if (!(Test-Path (Join-Path $WebsiteRoot 'package.json'))) {
    throw "Website project not found at $WebsiteRoot. Extract this ZIP into C:\Users\Dell\FloodLensAI or pass -ProjectRoot."
}
if (!(Test-Path $BackendMain)) { throw "Backend main.py not found at $BackendMain" }
foreach ($file in $Files) {
    if (!(Test-Path $file.Source)) { throw "Patch file missing: $($file.Source)" }
    if (!(Test-Path $file.Destination)) { throw "Target file missing: $($file.Destination)" }
}

New-Item -ItemType Directory -Path $BackupRoot | Out-Null
foreach ($file in $Files) {
    $relative = $file.Destination.Substring($ProjectRoot.Length).TrimStart('\')
    $backup = Join-Path $BackupRoot $relative
    New-Item -ItemType Directory -Force -Path (Split-Path $backup -Parent) | Out-Null
    Copy-Item -LiteralPath $file.Destination -Destination $backup -Force
}

try {
    foreach ($file in $Files) {
        Copy-Item -LiteralPath $file.Source -Destination $file.Destination -Force
        Write-Host "Updated $($file.Destination.Substring($ProjectRoot.Length).TrimStart('\'))" -ForegroundColor Green
    }

    Write-Host 'Running website production build...' -ForegroundColor Cyan
    Push-Location $WebsiteRoot
    try {
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw "Website build failed with exit code $LASTEXITCODE" }
    }
    finally { Pop-Location }

    Write-Host 'HYDROSENTRY v1.1 Milestone 1 installed successfully.' -ForegroundColor Green
    Write-Host "Backup retained at: $BackupRoot" -ForegroundColor Yellow
    Write-Host 'Restart FastAPI and Vite to load the changes.'
}
catch {
    Write-Host "Installation failed: $_" -ForegroundColor Red
    Write-Host 'Restoring original files...' -ForegroundColor Yellow
    foreach ($file in $Files) {
        $relative = $file.Destination.Substring($ProjectRoot.Length).TrimStart('\')
        $backup = Join-Path $BackupRoot $relative
        if (Test-Path $backup) { Copy-Item -LiteralPath $backup -Destination $file.Destination -Force }
    }
    Write-Host 'Rollback completed. Your previous files have been restored.' -ForegroundColor Green
    throw
}
