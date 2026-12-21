# Build dist\AIVideoStudio and the installer. Needs: .venv with all extras + pyinstaller, FFmpeg in PATH, Inno Setup 6.
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$python = ".venv\Scripts\python.exe"
& $python -m PyInstaller --noconfirm --log-level WARN --distpath dist --workpath build packaging\studio.spec
if ($LASTEXITCODE) { throw "PyInstaller failed" }
& $python packaging\collect_licenses.py dist\AIVideoStudio
if ($LASTEXITCODE) { throw "License collection failed" }
& $python packaging\smoke_packaged.py dist\AIVideoStudio
if ($LASTEXITCODE) { throw "Packaged smoke test failed" }
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 not found" }
& $iscc /Qp packaging\installer.iss
if ($LASTEXITCODE) { throw "Installer build failed" }
Get-ChildItem dist\*.exe | Select-Object Name, Length
