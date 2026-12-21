#!/usr/bin/env bash
# macOS/Linux setup: create .venv and install the app. Pass --build to also install PyInstaller and every extra.
set -euo pipefail
cd "$(dirname "$0")/.."
py=""
for candidate in python3.11 python3.12 python3; do
  if command -v "$candidate" >/dev/null && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then py="$candidate"; break; fi
done
[ -n "$py" ] || { echo "Cần cài Python >= 3.11 (ví dụ: brew install python@3.11). Không tự động thay đổi Python hệ thống." >&2; exit 1; }
command -v ffmpeg >/dev/null || echo "Chưa có FFmpeg trong PATH. Trên macOS: brew install ffmpeg-full (cần libass để chèn phụ đề)" >&2
[ -x .venv/bin/python ] || "$py" -m venv .venv
extras="test,desktop,speech,translation"
[ "${1:-}" = "--build" ] && extras="test,desktop,speech,translation,ocr,narration,render,separation,build"
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e ".[${extras}]"
.venv/bin/python main.py doctor
