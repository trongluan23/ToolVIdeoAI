#!/usr/bin/env bash
# Build dist/AIVideoStudio.app, the installer dist/AIVideoStudio-<ver>-macOS-<arch>.dmg and a .zip on a Mac.
# Needs: .venv with all extras + pyinstaller (scripts/setup.sh --build), FFmpeg with libass in PATH (brew install ffmpeg-full;
# Homebrew's plain ffmpeg has no libass) and dylibbundler (brew install dylibbundler).
set -euo pipefail
cd "$(dirname "$0")/.."
python=".venv/bin/python"
[ -x "$python" ] || python="python3"
"$python" -m PyInstaller --noconfirm --log-level WARN --distpath dist --workpath build packaging/studio.spec
# Bundle FFmpeg beside the app's frameworks with a private lib folder (never shared with Qt's own FFmpeg libs).
bin="dist/AIVideoStudio.app/Contents/Frameworks/bin"
rm -rf "$bin" && mkdir -p "$bin"
for tool in ffmpeg ffprobe; do cp "$(python3 -c 'import os,shutil,sys;print(os.path.realpath(shutil.which(sys.argv[1])))' "$tool")" "$bin/$tool"; chmod u+w "$bin/$tool"; done
command -v dylibbundler >/dev/null || { echo "Cần dylibbundler: brew install dylibbundler" >&2; exit 1; }
dylibbundler -of -b -cd -x "$bin/ffmpeg" -x "$bin/ffprobe" -d "$bin/libs" -p @executable_path/libs/
"$bin/ffmpeg" -hide_banner -filters | grep -q " ass " || { echo "FFmpeg thiếu bộ lọc ass (libass): cài ffmpeg-full" >&2; exit 1; }
"$python" packaging/collect_licenses.py dist/AIVideoStudio.app
# Adding the licenses changed the bundle: sign it again (ad-hoc, not notarized).
codesign --force --deep --sign - dist/AIVideoStudio.app
codesign --verify --deep --strict dist/AIVideoStudio.app
"$python" packaging/smoke_packaged.py dist/AIVideoStudio.app
# Running the app can leave caches inside the bundle (e.g. compiled files of a library); they break the seal.
stray=$(find dist/AIVideoStudio.app -newer dist/AIVideoStudio.app/Contents/_CodeSignature/CodeResources ! -path "*/_CodeSignature/*" -print)
if [ -n "$stray" ]; then
  echo "::warning title=Files written into the app by the smoke test::$(echo "$stray" | head -20 | tr '\n' ' ')"
  # Only Python byte-code caches are removed; anything else is kept and the app is re-signed below.
  find dist/AIVideoStudio.app -newer dist/AIVideoStudio.app/Contents/_CodeSignature/CodeResources -type f -name "*.pyc" -delete
  find dist/AIVideoStudio.app -depth -type d -name __pycache__ -empty -delete
fi
if ! codesign --verify --deep --strict --verbose=2 dist/AIVideoStudio.app; then
  echo "::warning title=Seal changed by the smoke test::re-signing ad-hoc"
  codesign --force --deep --sign - dist/AIVideoStudio.app
  codesign --verify --deep --strict dist/AIVideoStudio.app
fi
version=$("$python" -c "import tomllib;print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])")
zip="dist/AIVideoStudio-${version}-macOS-$(uname -m).zip"
rm -f "$zip"
ditto -c -k --sequesterRsrc --keepParent dist/AIVideoStudio.app "$zip"
ls -lh "$zip"

# Installer disk image: open it, drag AI Video Studio onto Applications.
dmg="dist/AIVideoStudio-${version}-macOS-$(uname -m).dmg"
stage="build/dmg"
rm -rf "$stage" "$dmg" && mkdir -p "$stage"
ditto dist/AIVideoStudio.app "$stage/AI Video Studio.app"
ln -s /Applications "$stage/Applications"
cp "dist/AIVideoStudio.app/Contents/Resources/HUONG_DAN.txt" "$stage/HUONG_DAN.txt" 2>/dev/null || true
hdiutil create -volname "AI Video Studio" -srcfolder "$stage" -fs APFS -format UDZO -imagekey zlib-level=9 -ov "$dmg"
# Check the image mounts and the app inside still passes signature verification.
mnt=$(mktemp -d)
hdiutil attach -nobrowse -readonly -mountpoint "$mnt" "$dmg" >/dev/null
codesign --verify --deep --strict --verbose=4 "$mnt/AI Video Studio.app" 2>&1 | grep -v "^--" || true
codesign --verify --deep --strict "$mnt/AI Video Studio.app"
[ -L "$mnt/Applications" ]
hdiutil detach "$mnt" >/dev/null
ls -lh "$dmg"
