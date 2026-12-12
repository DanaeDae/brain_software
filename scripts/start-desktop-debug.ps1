param(
  [Parameter(Mandatory = $true)]
  [string] $DragonDeskPath,
  [string] $DataDir = (Join-Path $env:ProgramData 'Aible\DigitalEEG-dev\data')
)

$ErrorActionPreference = 'Stop'
$exe = Join-Path $DragonDeskPath 'iShell.exe'
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
  throw "iShell.exe not found: $exe"
}

New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
$env:EEG_DATA_DIR = (Resolve-Path -LiteralPath $DataDir).Path
Write-Host "EEG_DATA_DIR=$env:EEG_DATA_DIR"
Write-Host 'Starting DragonDesk with the isolated desktop-debug database.'

Start-Process -FilePath $exe -WorkingDirectory $DragonDeskPath -Wait
