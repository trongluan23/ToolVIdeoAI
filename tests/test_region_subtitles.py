import json
import shutil
import subprocess
from dataclasses import asdict

import pytest
from PIL import Image
import io

from core.region_subtitles import prepare_region_subtitles, build_ass, validate_region, pixel_region
from core.pipeline import run_job
from core.segments import Segment
from core.video_export import prepare_export
from core.media import probe
from utils.common import atomic_json, sha256, CancellationToken, StudioError, Cancelled


@pytest.mark.parametrize('name',['Segoe UI','Arial','Tahoma','Times New Roman'])
def test_installed_font_and_color_are_preserved_in_ass(name):
    import pysubs2
    from utils.subtitle_style import resolve_font
    assert resolve_font(name)[0].is_file()
    rows=[asdict(Segment('s1',100,900,'你好','Xin chào Việt Nam'))]
    document=pysubs2.SSAFile.from_string(build_ass(rows,{'x':0,'y':.7,'w':1,'h':.3},640,360,52,name,'#FFD400'))
    style=document.styles['Default']
    from PIL import ImageFont
    a,d=ImageFont.truetype(str(resolve_font(name)[0]),52).getmetrics()
    from utils.subtitle_style import portable_font
    assert style.fontname==portable_font(name) and style.fontsize==a+d  # libass line height that renders a true 52 px font
    assert (style.primarycolor.r,style.primarycolor.g,style.primarycolor.b)==(255,212,0)
    assert document[0].start==100 and document[0].end==900


@pytest.mark.parametrize('bad',[[],{'font_color':'red'},{'font_name':'Arial,evil'},{'font_size':100},{'font_size':True}])
def test_subtitle_style_rejects_invalid_settings(bad):
    from utils.subtitle_style import validate_style
    with pytest.raises(StudioError):validate_style(bad)


def test_custom_yellow_subtitles_render_on_real_video(caption_job):
    import numpy as np
    repo,ws,jid,source=caption_job
    prepare_region_subtitles(repo,ws,jid,mask_mode='bands',band_top=0,band_bottom=24,
                            font_name='Arial',font_size=52,font_color='#FFD400')
    output=run_job(repo,ws,jid,CancellationToken())
    image=np.array(frame(output,.5))
    yellow=(image[274:,:,0]>180)&(image[274:,:,1]>140)&(image[274:,:,2]<70)
    assert yellow.sum()>20
    assert pcm(source)[:len(pcm(output))]==pcm(output)


def test_crop_geometry_validation_and_region_fully_removed(caption_job):
    from core.region_subtitles import caption_geometry
    repo,ws,jid,source=caption_job
    r={"x":.1,"y":.65,"w":.8,"h":.35}
    assert caption_geometry({"region":r},640,360)[:2]==(0,360)
    for bad in ({"mask_mode":"other"},{"crop_top":41},{"crop_bottom":-1},{"crop_top":True}):
        with pytest.raises(StudioError):prepare_region_subtitles(repo,ws,jid,r,**bad)
    with pytest.raises(StudioError) as error:
        caption_geometry({"region":{"x":0,"y":.9,"w":1,"h":.1},"crop_bottom":20},640,360)
    assert error.value.code=="subtitle_crop"


@pytest.mark.parametrize("top",[0,10])
def test_black_bands_keep_full_frame_and_place_captions_in_bottom(caption_job,tmp_path,top):
    import numpy as np
    repo,ws,jid,source=caption_job
    before_hash=sha256(source)
    prepare_region_subtitles(repo,ws,jid,mask_mode='bands',band_top=top,band_bottom=20,crop_top=30,crop_bottom=30)
    plan=json.loads(repo.get(jid)['config_json'])['region_subtitles']
    assert plan['crop_top']==plan['crop_bottom']==0
    preview=run_job(repo,ws,jid,CancellationToken())
    before=np.array(frame(source,.05),dtype=float)
    image=np.array(frame(preview,.05),dtype=float)
    assert image.shape==before.shape==(360,640,3)
    if top:assert image[4:32,4:-4].max()<8
    assert image[292:356,4:-4].max()<8
    assert np.abs(before[44:278]-image[44:278]).mean()<8
    during=np.array(frame(preview,.5))
    assert ((during[288:,:,0]>210)&(during[288:,:,1]>210)&(during[288:,:,2]>210)).any()
    assert pcm(source)[:len(pcm(preview))]==pcm(preview)
    assert sha256(source)==before_hash
    export=tmp_path/'bands.mp4'
    prepare_export(repo,ws,jid,export);run_job(repo,ws,jid,CancellationToken())
    v=next(s for s in probe(export,CancellationToken())['streams'] if s['codec_type']=='video')
    assert (v['width'],v['height'])==(640,360)


@pytest.mark.parametrize("mode,top,bottom",[("black",0,0),("black",10,20),("blur",10,20)])
def test_real_black_or_blur_with_crop_keeps_audio_fps_and_exports(caption_job,tmp_path,mode,top,bottom):
    import numpy as np
    from core.region_subtitles import caption_geometry
    repo,ws,jid,source=caption_job
    r={"x":.1,"y":.5,"w":.8,"h":.5}
    prepare_region_subtitles(repo,ws,jid,r,mask_mode=mode,crop_top=top,crop_bottom=bottom)
    plan=json.loads(repo.get(jid)['config_json'])['region_subtitles']
    crop_y,height,region=caption_geometry(plan,640,360)
    preview=run_job(repo,ws,jid,CancellationToken())
    before=np.array(frame(source,.05),dtype=float)[crop_y:crop_y+height]
    after=np.array(frame(preview,.05),dtype=float)
    assert after.shape==before.shape==(height,640,3)
    x,y,w,h=pixel_region(region,640,height)
    if mode=='black':assert after[y+5:y+h-5,x+5:x+w-5].max()<8
    assert np.abs(before[:y-8]-after[:y-8]).mean()<8
    assert pcm(source)[:len(pcm(preview))]==pcm(preview)
    during=np.array(frame(preview,.5))
    assert ((during[y:,:,0]>210)&(during[y:,:,1]>210)&(during[y:,:,2]>210)).any()
    out=tmp_path/'video cropped.mp4'
    prepare_export(repo,ws,jid,out);run_job(repo,ws,jid,CancellationToken())
    info=probe(out,CancellationToken());v=next(s for s in info['streams'] if s['codec_type']=='video')
    from fractions import Fraction
    assert (v['width'],v['height'])==(640,height)
    assert float(Fraction(v['avg_frame_rate']))==pytest.approx(24,abs=.05)
    assert v['r_frame_rate']=='24/1'
    assert float(info['format']['duration'])==pytest.approx(1,abs=.1)
    prepare_region_subtitles(repo,ws,jid,enabled=False)
    restored=run_job(repo,ws,jid,CancellationToken())
    assert np.array_equal(np.array(frame(source,.5)),np.array(frame(restored,.5)))
    assert restored.exists() and not preview.exists() and out.exists()


def test_bounds_and_literal_vietnamese_fit():
    r = {"x": .1, "y": .74, "w": .8, "h": .24}
    rows = [asdict(Segment("s1", 1234, 3456, "source", "Chú chó nhỏ chạy càng lúc càng nhanh, cuối cùng chạy ra phía sau tôi. {\\pos(0,0)}"))]
    ass = build_ass(rows, r, 1080, 1080, 44)
    assert "Chú chó" in ass and r"\N" in ass
    assert r"{\pos(0,0)}" not in ass and r"\clip(" in ass
    assert pixel_region({"x": .11, "y": .7, "w": .8, "h": .3}, 160, 90) == (16, 62, 130, 28)
    for invalid in (None, {}, {"x": .9, "y": .8, "w": .8, "h": .2}, {**r, "x": float("nan")}):
        with pytest.raises(StudioError):
            validate_region(invalid)
    rows[0]["translated_text"] = "quá dài "*1000
    with pytest.raises(StudioError, match="s1"):
        build_ass(rows, r, 1080, 1080, 44)


@pytest.fixture
def caption_job(tmp_path, job_factory):
    media = tmp_path/"mẫu phụ đề.mp4"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=size=640x360:rate=24",
        "-f","lavfi","-i","sine=frequency=440:sample_rate=44100","-t","1","-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac",str(media)],check=True,timeout=30)
    repo, workspace, job = job_factory(media, mode="translate")
    folder = workspace.owned(job)
    source = folder/"source.mp4"
    shutil.copyfile(media, source)
    repo.save_artifact(job, "source", source, "input", "config", sha256(source))
    translation = folder/"translation.json"
    atomic_json(translation, {"segments": [asdict(Segment("s1", 200, 800, "原文", "Xin chào"))]})
    repo.save_artifact(job, "translation", translation, "input", "config", sha256(translation))
    repo.update(job, "running")
    repo.update(job, "completed")
    return repo, workspace, job, source


def frame(path, at):
    data = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", str(at), "-i", str(path), "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"])
    return Image.open(io.BytesIO(data)).convert("RGB")


def pcm(path):
    return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-f", "s16le", "-"])


def test_real_blur_captions_audio_export_and_remove(caption_job, tmp_path, monkeypatch):
    import numpy as np
    repo, workspace, job, source = caption_job
    monkeypatch.setattr("storage.translation_settings.initialize_service", lambda *a: pytest.fail("Local action called provider"))
    original_hash = sha256(source)
    r = {"x": .1, "y": .65, "w": .8, "h": .35}
    prepare_region_subtitles(repo, workspace, job, r)
    output = run_job(repo, workspace, job, CancellationToken())
    source_frame, blurred = np.array(frame(source,.05), dtype=float), np.array(frame(output,.05), dtype=float)
    x,y,w,h = pixel_region(r,640,360)
    # Blur keeps scene color instead of drawing a solid rectangle; spatial edges reduce.
    original_edges = np.abs(np.diff(source_frame[y+8:y+h-8,x+8:x+w-8],axis=1)).mean()
    blurred_edges = np.abs(np.diff(blurred[y+8:y+h-8,x+8:x+w-8],axis=1)).mean()
    assert blurred_edges < original_edges*.6
    assert blurred[y:y+h,x:x+w].mean() > 10
    assert np.abs(source_frame[:y-8]-blurred[:y-8]).mean() < 8
    assert sha256(source) == original_hash
    assert pcm(source)[:len(pcm(output))] == pcm(output)
    during = np.array(frame(output,.5))
    assert ((during[y:,:,0]>210)&(during[y:,:,1]>210)&(during[y:,:,2]>210)).any()
    assert repo.get(job)["status"] == "completed" and len(repo.list()) == 1
    assert (workspace.owned(job)/"region-subtitles/captions.ass").is_file()
    destination = tmp_path/"xuất 中文.mp4"
    prepare_export(repo, workspace, job, destination)
    run_job(repo, workspace, job, CancellationToken())
    info = probe(destination, CancellationToken())
    assert [s["codec_name"] for s in info["streams"]] == ["h264", "aac"]
    prepare_region_subtitles(repo, workspace, job, enabled=False)
    cleared = run_job(repo, workspace, job, CancellationToken())
    assert np.array_equal(np.array(frame(source,.5)), np.array(frame(cleared,.5)))
    assert cleared.exists() and not output.exists() and destination.exists()


def test_cancel_keeps_old_preview_and_stale_mix_is_rejected(caption_job):
    repo, workspace, job, source = caption_job
    r = {"x": .1, "y": .65, "w": .8, "h": .35}
    prepare_region_subtitles(repo, workspace, job, r)
    first = run_job(repo, workspace, job, CancellationToken())
    saved = repo.artifact(job, "preview")
    prepare_region_subtitles(repo, workspace, job, r)
    token = CancellationToken()
    with pytest.raises(Cancelled):
        run_job(repo, workspace, job, token, lambda event: token.cancel() if event["stage"] == "region_subtitles" else None)
    assert repo.artifact(job,"preview") == saved and first.exists()
    assert not list((workspace.owned(job)/"region-subtitles").glob("*.mkv"))
    repo.save_artifact(job,"dubbed_audio",source,"stale-translation","config",sha256(source))
    prepare_region_subtitles(repo, workspace, job, r)
    with pytest.raises(StudioError, match="khớp bản dịch"):
        run_job(repo, workspace, job, CancellationToken())
    assert repo.artifact(job,"preview") == saved


def test_drag_coordinates_respect_letterbox_reverse_and_escape(qt_app):
    from app.workbench import VideoPoster
    from PySide6.QtGui import QPixmap, QColor
    from PySide6.QtCore import Qt, QPoint
    from PySide6.QtTest import QTest
    widget = VideoPoster()
    widget.resize(800,600)
    pixmap = QPixmap(1080,1080)
    pixmap.fill(QColor("#333333"))
    widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
    widget.setImage(pixmap)
    widget.show()
    widget.setSelectionMode(True)
    regions = []
    widget.regionChanged.connect(regions.append)
    QTest.mousePress(widget,Qt.MouseButton.LeftButton,pos=QPoint(700,550))
    QTest.mouseMove(widget,QPoint(160,450))
    QTest.mouseRelease(widget,Qt.MouseButton.LeftButton,pos=QPoint(160,450))
    assert regions[-1]["x"] == pytest.approx(.1)
    assert regions[-1]["y"] == pytest.approx(.75)
    assert regions[-1]["w"] == pytest.approx(.9)
    # Pressing in a side bar cannot start selection.
    count = len(regions)
    QTest.mousePress(widget,Qt.MouseButton.LeftButton,pos=QPoint(10,500))
    QTest.mouseRelease(widget,Qt.MouseButton.LeftButton,pos=QPoint(300,550))
    assert len(regions) == count
    widget.resize(1000,600)
    assert widget.imageRect().x() == 200
    QTest.keyClick(widget,Qt.Key.Key_Escape)
    assert not widget.selecting
    widget.close()


def test_uniform_font_size_across_short_and_long_captions():
    import re
    import pysubs2
    rows = [
        asdict(Segment("s1", 0, 2000, "短句", "Thời gian trên điện thoại hiển thị 22 giờ 55 phút.")),
        asdict(Segment("s2", 2000, 5000, "长句", "Mọi người còn định nói gì đó, thì mới phát hiện ra toàn bộ thành viên đã bị cấm chat, không ai có thể nói được gì nữa.")),
        asdict(Segment("s3", 5000, 7000, "短句2", "Chúc ngủ ngon.")),
    ]
    # Long 3-second cue splits cleanly across time so every cue stays at the full uniform 60.
    ass = build_ass(rows, {"x": 0.01, "y": 0.87, "w": 0.98, "h": 0.10}, 3840, 2160, 60, "Arial")
    fs_values = set(re.findall(r"\\fs(\d+)", ass))
    doc = pysubs2.SSAFile.from_string(ass)
    from PIL import ImageFont
    from utils.subtitle_style import resolve_font
    a, d = ImageFont.truetype(str(resolve_font("Arial")[0]), 60).getmetrics()
    assert fs_values == {str(a + d)}  # True 60 px glyphs for every cue.
    assert len(doc) >= 4
    assert all(ev.end > ev.start for ev in doc)
    assert all(doc[i].end <= doc[i + 1].start for i in range(len(doc) - 1))
    assert doc[1].start == 2000 and doc[2].end == 5000

    # When a long cue is too short to split (<1.5s), every cue still shares one uniform smaller size.
    short_rows = [
        asdict(Segment("s1", 0, 1000, "短句", "Chúc ngủ ngon.")),
        asdict(Segment("s2", 1000, 2100, "长句", "Mọi người còn định nói gì đó, thì mới phát hiện ra toàn bộ thành viên đã bị cấm chat, không ai có thể nói được gì nữa.")),
    ]
    ass_short = build_ass(short_rows, {"x": 0.01, "y": 0.87, "w": 0.98, "h": 0.10}, 3840, 2160, 60, "Arial")
    short_fs = set(re.findall(r"\\fs(\d+)", ass_short))
    assert len(short_fs) == 1
    assert 44 <= int(next(iter(short_fs))) < a + d


def test_two_line_band_keeps_full_size_and_ignores_freak_short_outlier():
    import re
    rows = [
        asdict(Segment(f"s{i}", i * 2000, i * 2000 + 1800, "句", "Đây là câu phụ đề tiếng Việt bình thường dài vừa đủ hai dòng trong vùng hiển thị."))
        for i in range(1, 13)
    ]
    # One physically unreadable 140ms repeat glitch must not shrink the other 12 normal cues.
    rows.append(asdict(Segment("s13", 26000, 26140, "错", "Xác chết, " * 20)))
    ass = build_ass(rows, {"x": 0.02, "y": 0.88, "w": 0.96, "h": 0.12}, 1920, 1080, 60, "Arial")
    sizes = [int(v) for v in re.findall(r"\\fs(\d+)", ass)]
    from PIL import ImageFont
    from utils.subtitle_style import resolve_font
    a, d = ImageFont.truetype(str(resolve_font("Arial")[0]), 60).getmetrics()
    assert sizes[:-1] == [a + d] * (len(sizes) - 1) and len(sizes) >= 13
    assert 24 <= sizes[-1] < a + d
