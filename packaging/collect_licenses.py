"""Copy the user guide, the FFmpeg license and every bundled package's license next to the app."""
import importlib.metadata
import os
import shutil
import sys
from pathlib import Path

target = Path(sys.argv[1])
if target.suffix == ".app":
    # Files added at the top of a macOS bundle break its signature; documents belong in Contents/Resources.
    target = target / "Contents" / "Resources"
here = Path(__file__).resolve().parent
shutil.copyfile(here / ("HUONG_DAN_MAC.txt" if sys.platform == "darwin" else "HUONG_DAN.txt"), target / "HUONG_DAN.txt")
licenses = target / "licenses"
shutil.rmtree(licenses, ignore_errors=True)
ffmpeg = Path(os.path.realpath(shutil.which("ffmpeg"))).parents[1]
(licenses / "ffmpeg").mkdir(parents=True)
# Windows builds ship LICENSE + README.txt; Homebrew keeps LICENSE.md, COPYING.* and README.md in its Cellar folder.
notices = [f for f in ffmpeg.iterdir() if f.is_file() and f.name.upper().startswith(("LICENSE", "COPYING", "README"))]
if not notices:
    raise SystemExit(f"No FFmpeg license found in {ffmpeg}")
for notice in notices:
    shutil.copyfile(notice, licenses / "ffmpeg" / notice.name)
python_license = Path(sys.base_prefix) / "LICENSE.txt"
if python_license.is_file():
    shutil.copyfile(python_license, licenses / "Python-LICENSE.txt")
summary = []
for dist in sorted(importlib.metadata.distributions(), key=lambda d: d.metadata["Name"].lower()):
    name, meta = dist.metadata["Name"], dist.metadata
    if name in ("ai-video-studio", "pip", "pytest"):
        continue
    summary.append(f"{name} {dist.version}: {meta.get('License-Expression') or (meta.get('License') or '').splitlines()[:1] or 'see files'}")
    for file in dist.files or []:
        if any(k in file.name.upper() for k in ("LICENSE", "LICENCE", "COPYING", "NOTICE")) and ".dist-info" in str(file):
            source = Path(dist.locate_file(file))
            if source.is_file():
                folder = licenses / name
                folder.mkdir(exist_ok=True)
                shutil.copyfile(source, folder / source.name)
(licenses / "PACKAGES.txt").write_text("\n".join(summary), encoding="utf-8")
print(f"{len(summary)} packages listed")
