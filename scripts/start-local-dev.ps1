$ErrorActionPreference = 'Stop'

# Keep source-code development data away from the installed workstation database.
$repoRoot = Split-Path -Parent $PSScriptRoot
$dataDir = Join-Path $repoRoot '.runtime\dev-data'
New-Item -ItemType Directory -Force -Path $dataDir | Out-Null

$env:EEG_DATA_DIR = $dataDir
Write-Host "EEG_DATA_DIR=$dataDir"
Write-Host 'Starting the local Python backend and Vite frontend...'

Push-Location $repoRoot
try {
  npm run dev
  exit $LASTEXITCODE
}
finally {
  Pop-Location
}
