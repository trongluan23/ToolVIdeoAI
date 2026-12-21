#!/usr/bin/env bash
# Build dist/AIVideoStudio.app and dist/AIVideoStudio-macOS-<arch>.zip on a Mac.
# Needs: .venv with all extras + pyinstaller (scripts/setup.sh --build), FFmpeg in PATH (brew install ffmpeg).
set -euo pipefail
cd "$(dirname "$0")/.."
python=".venv/bin/python"
[ -x "$python" ] || python="python3"
"$python" -m PyInstaller --noconfirm --log-level WARN --distpath dist --workpath build packaging/studio.spec
"$python" packaging/collect_licenses.py dist/AIVideoStudio.app
# Adding the licenses changed the bundle: sign it again (ad-hoc, not notarized).
codesign --force --deep --sign - dist/AIVideoStudio.app
codesign --verify --deep --strict dist/AIVideoStudio.app
"$python" packaging/smoke_packaged.py dist/AIVideoStudio.app
version=$("$python" -c "import tomllib;print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])")
zip="dist/AIVideoStudio-${version}-macOS-$(uname -m).zip"
rm -f "$zip"
ditto -c -k --sequesterRsrc --keepParent dist/AIVideoStudio.app "$zip"
ls -lh "$zip"
