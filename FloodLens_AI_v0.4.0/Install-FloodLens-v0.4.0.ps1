param(
    [switch]$SkipBuild
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = (Get-Location).Path
$TargetFile = Join-Path $ProjectRoot 'website\src\Admin.tsx'
$WebsiteDir = Join-Path $ProjectRoot 'website'
$PayloadFile = Join-Path $PSScriptRoot 'payload\website\src\Admin.tsx'
$BackupDir = Join-Path $ProjectRoot 'backups'

if (-not (Test-Path $TargetFile)) {
    throw "Cannot find $TargetFile. Open PowerShell in the FloodLensAI project root and run this installer again."
}
if (-not (Test-Path $PayloadFile)) {
    throw "Package payload is missing: $PayloadFile. Extract the complete ZIP before running the installer."
}

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
$Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$BackupFile = Join-Path $BackupDir "Admin.tsx.$Stamp.bak"
Copy-Item -LiteralPath $TargetFile -Destination $BackupFile -Force
Write-Host "Backup created: $BackupFile" -ForegroundColor Green

try {
    Copy-Item -LiteralPath $PayloadFile -Destination $TargetFile -Force
    Write-Host 'Updated website\src\Admin.tsx.' -ForegroundColor Green

    if (-not $SkipBuild) {
        if (-not (Test-Path (Join-Path $WebsiteDir 'package.json'))) {
            throw 'website\package.json was not found. The source was installed, but the build could not be started.'
        }

        Push-Location $WebsiteDir
        try {
            npm.cmd run build
            if ($LASTEXITCODE -ne 0) {
                throw "Website production build failed with exit code $LASTEXITCODE."
            }
        }
        finally {
            Pop-Location
        }
        Write-Host 'Production build passed.' -ForegroundColor Green
    }

    Write-Host 'FloodLens AI v0.4.0 update installed successfully.' -ForegroundColor Cyan
}
catch {
    Write-Warning "Installation/build failed: $($_.Exception.Message)"
    Copy-Item -LiteralPath $BackupFile -Destination $TargetFile -Force
    Write-Warning 'The previous Admin.tsx has been restored from the backup.'
    throw
}
