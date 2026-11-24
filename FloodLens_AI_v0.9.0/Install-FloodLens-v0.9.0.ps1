$ErrorActionPreference = "Stop"
$Root = "C:\Users\Dell\FloodLensAI"
$Package = Split-Path -Parent $MyInvocation.MyCommand.Path
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$Backup = Join-Path $Root "backups"
New-Item -ItemType Directory -Force -Path $Backup | Out-Null
$Backend = Join-Path $Root "backend\main.py"
$Admin = Join-Path $Root "website\src\Admin.tsx"
Copy-Item $Backend (Join-Path $Backup "main.py.$Stamp.v0.9.0.bak")
Copy-Item $Admin (Join-Path $Backup "Admin.tsx.$Stamp.v0.9.0.bak")
Write-Host "Backups created in $Backup"
try {
  Copy-Item (Join-Path $Package "payload\backend\main.py") $Backend -Force
  Copy-Item (Join-Path $Package "payload\website\src\Admin.tsx") $Admin -Force
  Push-Location (Join-Path $Root "backend")
  & .\.venv\Scripts\python.exe -m py_compile .\main.py
  if ($LASTEXITCODE -ne 0) { throw "Backend syntax validation failed." }
  Write-Host "Backend syntax validation passed."
  Pop-Location
  Push-Location (Join-Path $Root "website")
  & npm.cmd run build
  if ($LASTEXITCODE -ne 0) { throw "Website production build failed." }
  Pop-Location
  Write-Host "FloodLens AI v0.9.0 installed successfully."
  Write-Host "Restart the backend to activate digest and transition email features."
  Write-Host "Existing SQLite reports, notification history and uploaded photos were preserved."
} catch {
  Pop-Location -ErrorAction SilentlyContinue
  Copy-Item (Get-ChildItem $Backup -Filter "main.py.*.v0.9.0.bak" | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName $Backend -Force
  Copy-Item (Get-ChildItem $Backup -Filter "Admin.tsx.*.v0.9.0.bak" | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName $Admin -Force
  Write-Host "Installation failed. Original files restored." -ForegroundColor Red
  throw
}
