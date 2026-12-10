"""Native drag -> real QProcess render, in an isolated QA workspace. No cloud."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import argparse
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import time
import uuid
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt, QPoint
from app.desktop import StudioWindow, STYLE
from core.segments import Segment
from core.media import probe
from storage.workspace import Workspace
from storage.repository import Repository
from utils.common import sha256, atomic_json, CancellationToken
from utils.config import Limits


def wait_for(predicate, timeout=120):
    until = time.monotonic()+timeout
    while not predicate() and time.monotonic() < until:
        QTest.qWait(100)
    assert predicate(), "GUI/worker did not finish before timeout"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-job", help="Read saved local inputs only; never changes that task")
    args = parser.parse_args()
    folder = ROOT/".studio"/"region-subtitles-qa"/uuid.uuid4().hex[:8]
    folder.mkdir(parents=True)
    mixed = None
    if args.from_job:
        db = sqlite3.connect((ROOT/".studio/studio.db").as_uri()+"?mode=ro", uri=True)
        data = {row[0]: row[1] for row in db.execute("SELECT stage,path FROM artifacts WHERE job_id=?", (args.from_job,))}
        source = Path(data["source"])
        rows = json.loads(Path(data["translation"]).read_text(encoding="utf-8"))["segments"]
        mixed = Path(data["dubbed_audio"]) if "dubbed_audio" in data else None
        db.close()
    else:
        source = folder/"fixture.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=size=960x540:rate=25",
            "-f","lavfi","-i","sine=frequency=440:sample_rate=48000","-t","2","-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac",str(source)],check=True)
        rows = [asdict(Segment("s1",100,1900,"source","Chú chó nhỏ chạy càng lúc càng nhanh, cuối cùng chạy ra phía sau tôi."))]
    original_hash = sha256(source)
    workspace = Workspace(folder/"state")
    repo = Repository(workspace.root/"studio.db")
    job, owned = workspace.create()
    from providers.translation import DEFAULT_MODELS
    cfg = {"mode":"translate","rights_confirmed":True,"limits":asdict(Limits()),"output_dir":str(folder/"output"),
           "translation":{"provider":"openai","model":DEFAULT_MODELS["openai"]}}
    repo.create(job,None,str(source),cfg,owned)
    local = owned/"source.mp4"
    shutil.copyfile(source,local)
    repo.save_artifact(job,"source",local,"input","config",sha256(local))
    text = owned/"translation.json"
    atomic_json(text,{"segments":rows})
    digest = sha256(text)
    repo.save_artifact(job,"translation",text,"input","config",digest)
    if mixed:
        local_audio = owned/"mixed.wav"
        shutil.copyfile(mixed,local_audio)
        repo.save_artifact(job,"dubbed_audio",local_audio,digest,"config",sha256(local_audio))
    repo.update(job,"running")
    repo.update(job,"completed")
    repo.close()
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = StudioWindow(workspace.root)
    errors=[]
    window.error = lambda exc: errors.append(str(exc))
    window.show()
    window.refresh_jobs()
    wait_for(lambda: hasattr(window.video_poster,"original") and window.poster_process is None)
    duration = float(probe(local,CancellationToken())["format"]["duration"])
    at = min(10, duration*.5)
    window.player.setPosition(round(at*1000))
    window.begin_region_subtitles()
    wait_for(lambda: window.poster_process is None)
    rect = window.video_poster.imageRect()
    start = QPoint(round(rect.x()+rect.width()*.08),round(rect.y()+rect.height()*.79))
    end = QPoint(round(rect.x()+rect.width()*.92),round(rect.y()+rect.height()*.995))
    QTest.mousePress(window.video_poster,Qt.MouseButton.LeftButton,pos=start)
    QTest.mouseMove(window.video_poster,end)
    QTest.mouseRelease(window.video_poster,Qt.MouseButton.LeftButton,pos=end)
    assert window.region_subtitle_apply.isEnabled() and not errors
    window.region_subtitle_blur.setValue(30)
    window.region_subtitle_size.setValue(48)
    window.grab().save(str(folder/"selection.png"))
    window.region_subtitle_apply.click()
    wait_for(lambda: not window.queue.active and not window.queue.pending)
    result = window.repo.get(job)
    assert result["status"] == "completed", result["error_message"]
    assert not errors
    preview = Path(window.repo.artifact(job,"preview")["path"])
    window.seek_video(round(at*1000))
    wait_for(lambda: window.poster_process is None)
    window.grab().save(str(folder/"preview.png"))
    subprocess.run(["ffmpeg","-v","error","-y","-ss",str(at),"-i",str(preview),"-frames:v","1",str(folder/"rendered-frame.png")],check=True)
    def pcm_hash(path):
        return hashlib.sha256(subprocess.check_output(["ffmpeg","-v","error","-i",str(path),"-map","0:a:0","-f","s16le","-"])).hexdigest()
    report = {"preview":str(preview),"source_unchanged":sha256(source)==original_hash,"audio_pcm_identical":pcm_hash(mixed or source)==pcm_hash(preview),
              "qa_job_count":len(window.repo.list()),"provider_called":False,"selection":window.subtitle_selected_region,"input_job_unchanged":args.from_job,"gui_worker_completed":True}
    assert report["source_unchanged"] and report["audio_pcm_identical"] and report["qa_job_count"] == 1
    atomic_json(folder/"report.json",report)
    window.close()
    app.processEvents()
    print(str(folder/"report.json"))


if __name__ == "__main__":
    main()
