# Apply a new step zip safely (team NeuroProp).
# Usage, from the project folder:   powershell -ExecutionPolicy Bypass -File .\update.ps1 C:\path\to\NeuroProp_Sx.zip
# Keeps .git, .venv, .env, data, ui\node_modules, ui\package-lock.json and ui\.vite; replaces everything else with the zip's content.
param([Parameter(Mandatory = $true)][string]$Zip)

$ErrorActionPreference = "Stop"
$here = Get-Location
if (-not (Test-Path (Join-Path $here ".git"))) { throw "Run this inside the project folder (the one with .git)." }
if (-not (Test-Path $Zip)) { throw "Zip not found: $Zip" }

$dirty = git status --porcelain
if ($dirty) { throw "You have uncommitted changes. Commit or stash them first:`n$dirty" }

$keep = @(".git", ".venv", ".env", "data", "ui")
Get-ChildItem -Force | Where-Object { $keep -notcontains $_.Name } | Remove-Item -Recurse -Force
if (Test-Path "ui") { Get-ChildItem "ui" -Force | Where-Object { @("node_modules", "package-lock.json", ".vite") -notcontains $_.Name } | Remove-Item -Recurse -Force }

$tmp = Join-Path $env:TEMP ("np_" + [guid]::NewGuid().ToString("N"))
Expand-Archive -Path $Zip -DestinationPath $tmp
$inner = Get-ChildItem $tmp | Select-Object -First 1
Copy-Item -Path (Join-Path $inner.FullName "*") -Destination $here -Recurse -Force
Copy-Item -Path (Join-Path $inner.FullName ".*") -Destination $here -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item $tmp -Recurse -Force

Write-Host "Update applied. Open VS Code Source Control to review, then follow .plan\COMMITS.md" -ForegroundColor Green
git status --short
