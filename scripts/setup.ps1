$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$py311 = Get-Command py -ErrorAction SilentlyContinue
if ($py311) {
  & py -3.11 -m venv .venv 2>$null
}
if (-not (Test-Path '.\.venv\Scripts\python.exe')) {
  & python -m venv .venv
}
if ($LASTEXITCODE -ne 0 -or -not (Test-Path '.\.venv\Scripts\python.exe')) {
  throw 'Cần cài Python >= 3.11. Không tự động thay đổi Python hệ thống.'
}
& .\.venv\Scripts\python.exe -m pip install -e '.[test,desktop,speech,translation]'
if ($LASTEXITCODE -ne 0) { throw 'Không cài được dependencies.' }
& .\.venv\Scripts\python.exe main.py doctor
