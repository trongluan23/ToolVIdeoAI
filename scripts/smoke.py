"""Offline real-media smoke test. No cloud API or third-party video download."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from utils.common import atomic_json, sha256


def main():
    target = ROOT / ".studio" / "smoke"
    target.mkdir(parents=True, exist_ok=True)
    source = target / "mẫu tự tạo 中文.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100", "-t", "2",
                    "-c:v", "libx264", "-c:a", "aac", str(source)], check=True)
    command = [sys.executable, str(ROOT / "main.py"), "--workspace", str(target / "state")]
    completed = subprocess.run([*command, "import", str(source), "--confirm-rights", "--output", str(target / "output")],
                               capture_output=True, check=True, cwd=ROOT)
    result = json.loads(completed.stdout)
    output = Path(result["output"])
    assert sha256(source) == sha256(output)
    report = json.loads(output.with_suffix(".metadata.json").read_text(encoding="utf-8"))
    video = next(s for s in report["ffprobe"]["streams"] if s["codec_type"] == "video")
    assert (video["width"], video["height"], video["r_frame_rate"]) == (320, 180, "25/1")
    result["checks"] = {"hash_identical": True, "width": 320, "height": 180, "fps": "25/1"}
    atomic_json(target / "result.json", result)
    print(json.dumps(result, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
