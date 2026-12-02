$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"

$repositoryRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $repositoryRoot
$venvPython = Join-Path $repositoryRoot ".venv\Scripts\python.exe"
$pythonExecutable = if (Test-Path $venvPython) {
  $venvPython
} else {
  (Get-Command python -ErrorAction Stop).Source
}

function Invoke-CheckedPython {
  & $pythonExecutable @args
  if ($LASTEXITCODE -ne 0) {
    throw "Python command failed with exit code $LASTEXITCODE"
  }
}

Invoke-CheckedPython -m pytest -q
Invoke-CheckedPython -m ruff check .
Invoke-CheckedPython -m PyInstaller `
  --noconfirm `
  --clean `
  --windowed `
  --onedir `
  --name CHERRY `
  --hidden-import keyring.backends.Windows `
  --hidden-import mcp `
  --hidden-import mcp.client.stdio `
  --hidden-import mcp.client.streamable_http `
  --add-data "src/cherry/reel/davinci.lua;cherry/reel" `
  --add-data "src/cherry/scene/three.min.js;cherry/scene" `
  src/cherry/__main__.py

if (-not (Test-Path "dist\CHERRY\CHERRY.exe")) {
  throw "PyInstaller completed without producing dist\CHERRY\CHERRY.exe"
}

Write-Output "CHERRY build ready at dist\CHERRY\CHERRY.exe"
