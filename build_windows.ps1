# Run from the repository root on Windows 10+:
#   powershell -ExecutionPolicy Bypass -File .\build_windows.ps1
$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"

if (-not (Test-Path ".venv-build")) {
  python -m venv .venv-build
}

.\.venv-build\Scripts\Activate.ps1
python -m pip install -U pip wheel
python -m pip install -r requirements.txt -r requirements-build.txt
python -m PyInstaller --noconfirm --clean bidredact-windows.spec

if (-not (Test-Path "dist\BidRedact\BidRedact.exe")) {
  throw "Build failed: dist\BidRedact\BidRedact.exe not found"
}

$iscc = Get-Command ISCC.exe -ErrorAction SilentlyContinue
if ($iscc) {
  ISCC.exe .\windows\BidRedact.iss
  if (Test-Path "dist\installer\BidRedactSetup-1.0.4.exe") {
    Write-Host "Installer complete: dist\installer\BidRedactSetup-1.0.4.exe"
  }
} else {
  Write-Host "Build complete: dist\BidRedact\BidRedact.exe"
  Write-Host "Install Inno Setup and rerun to create dist\installer\BidRedactSetup-1.0.4.exe"
}
