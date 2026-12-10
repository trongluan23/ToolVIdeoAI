import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.youtube_seo import (
    SEO_SCHEMA,
    build_free_prompt,
    collect_video_context,
    detect_video_format,
    format_full_description,
    load_saved_seo,
    save_seo_package,
    validate_seo_package,
)
from providers.youtube_seo import GeminiSeoGenerator, OpenAISeoGenerator
from storage.repository import Repository
from storage.seo_settings import load_seo_settings, save_seo_settings
from storage.translation_settings import save_service
from storage.workspace import Workspace
from utils.common import StudioError, atomic_json


def _make_job(tmp_path, *, duration=250.0, width=1280, height=720, segments=None):
    ws = Workspace(tmp_path / ".studio")
    repo = Repository(ws.root / "studio.db")
    job_id, job_dir = ws.create()
    out_dir = tmp_path / "output"
    config = {"mode": "translate", "output_dir": str(out_dir), "display_name": "Linh Huyết Tu Tiên Tập 1"}
    repo.create(job_id, None, str(tmp_path / "ep1.mp4"), config, job_dir)
    atomic_json(job_dir / "source-metadata.json", {"title": "【灵血修仙】第1集", "duration": duration, "width": width, "height": height})
    if segments is not None:
        trans_path = job_dir / "translation.json"
        atomic_json(trans_path, {"segments": segments})
        repo.save_artifact(job_id, "translation", trans_path, "in", "cfg", "hash1")
    return ws, repo, job_id, job_dir, out_dir


def test_detect_video_format():
    assert detect_video_format(duration=45, width=1920, height=1080) == "shorts"
    assert detect_video_format(duration=120, width=1080, height=1920) == "shorts"
    assert detect_video_format(duration=250, width=1280, height=720) == "long"
    assert detect_video_format(duration=240, width=1080, height=1920) == "long"


def test_validate_seo_package_long_and_shorts():
    sample = {
        "titles": ["Linh Huyết Tu Tiên Tập 1: Linh Căn Nghìn Năm Có Một", "Thiếu Niên Phế Vật Lật Kèo Tiên Môn"],
        "hook": "Thiếu niên sở hữu linh căn nghìn năm có một bước vào tiên môn.\nChuyện gì sẽ xảy ra ở tập 1?",
        "description": "Tập 1 mở đầu hành trình tu tiên đầy bất ngờ và hài hước.\nHãy đăng ký kênh để theo dõi tập tiếp theo!",
        "chapters": [
            {"time": "02:10", "label": "Cao trào kiểm tra linh căn"},
            {"time": "00:35", "label": "Bước vào tiên môn"},
            {"time": "09:50", "label": "Ngoài thời lượng nên bị lọc"},
        ],
        "hashtags": ["hoạt hình tu tiên", "#tuTiên", "#tutien", "#reviewphim", "#phimhay", "#duThua1", "#duThua2"],
        "tags": [f"từ khóa số {i} rất dài để kiểm tra giới hạn năm trăm ký tự của YouTube Studio" for i in range(15)],
        "thumbnail_texts": ["LINH CĂN NGHÌN NĂM!", "PHẾ VẬT LẬT KÈO"],
        "pinned_comment": "Bạn đoán nhân vật chính sẽ đột phá cảnh giới nào ở tập 2?",
    }
    long_pkg = validate_seo_package(json.dumps(sample, ensure_ascii=False), video_format="long", duration=250)
    assert long_pkg["video_format"] == "long"
    assert long_pkg["chapters"][0] == {"time": "00:00", "label": "Mở đầu"}
    assert [c["time"] for c in long_pkg["chapters"]] == ["00:00", "00:35", "02:10"]
    assert len(long_pkg["hashtags"]) <= 5
    assert all(h.startswith("#") and " " not in h for h in long_pkg["hashtags"])
    assert len(", ".join(long_pkg["tags"])) <= 500

    shorts_pkg = validate_seo_package(sample, video_format="shorts", duration=45)
    assert shorts_pkg["chapters"] == []
    assert "#shorts" in [h.lower() for h in shorts_pkg["hashtags"]]

    with pytest.raises(StudioError) as err:
        validate_seo_package("{not-json")
    assert err.value.code == "invalid_seo_json"

    with pytest.raises(StudioError) as err2:
        validate_seo_package({"titles": [], "hook": "", "description": ""})
    assert err2.value.code == "invalid_seo_json"


def test_context_prompt_save_and_settings(tmp_path):
    segs = [
        {"id": "s1", "start_ms": 0, "end_ms": 4000, "source_text": "你好", "translated_text": "Chào mừng đến với tiên môn."},
        {"id": "s2", "start_ms": 65000, "end_ms": 72000, "source_text": "灵根", "translated_text": "Hắn thức tỉnh linh căn nghìn năm có một."},
    ]
    ws, repo, job_id, _, out_dir = _make_job(tmp_path, segments=segs)
    try:
        opts = save_seo_settings(ws, {
            "category": "animation", "video_format": "auto", "channel_name": "Tu Tiên Studio",
            "tone": "hài hước, kịch tính", "channel_footer": "Đăng ký kênh Tu Tiên Studio nhé!",
        })
        assert load_seo_settings(ws) == opts

        ctx = collect_video_context(repo, ws, job_id)
        assert ctx["detected_format"] == "long" and ctx["text_kind"] == "translation" and ctx["segment_count"] == 2
        assert "[01:05] Hắn thức tỉnh linh căn" in ctx["script_excerpt"]

        prompt = build_free_prompt(ctx, opts)
        assert "Tu Tiên Studio" in prompt and "Mốc thời gian" in prompt and "[01:05]" in prompt

        pkg = validate_seo_package({
            "titles": ["Tiêu đề 1"], "hook": "Dòng mở đầu.", "description": "Nội dung chính.",
            "chapters": [{"time": "00:00", "label": "Mở đầu"}, {"time": "01:05", "label": "Thức tỉnh"}],
            "hashtags": ["#tutien", "#hoathinh"], "tags": ["tu tien", "hoat hinh"],
            "thumbnail_texts": ["THỨC TỈNH!"], "pinned_comment": "Bạn thấy tập 1 thế nào?",
        }, video_format="long", duration=250)
        full_desc = format_full_description(pkg, opts["channel_footer"])
        assert "Mốc thời gian:" in full_desc and "01:05 Thức tỉnh" in full_desc and "Đăng ký kênh Tu Tiên Studio" in full_desc

        json_path, txt_path = save_seo_package(repo, ws, job_id, pkg, opts)
        assert json_path.is_file() and txt_path.is_file() and txt_path.parent == out_dir / "seo"
        loaded = load_saved_seo(ws, job_id)
        assert loaded["titles"] == ["Tiêu đề 1"]

        # Manual custom description is preserved verbatim without duplicating footer/hashtags
        pkg["custom_description"] = "Mô tả đã chỉnh sửa thủ công."
        assert format_full_description(pkg, opts["channel_footer"]) == "Mô tả đã chỉnh sửa thủ công."
    finally:
        repo.close()


def test_provider_adapters_and_worker_with_mocks(tmp_path, monkeypatch):
    valid_json = json.dumps({
        "titles": ["Tập 1 Hay Nhất", "Tập 1 Cực Cuốn"],
        "hook": "Đừng bỏ lỡ tập 1!",
        "description": "Hành trình bắt đầu đầy bất ngờ.",
        "chapters": [{"time": "00:00", "label": "Mở đầu"}],
        "hashtags": ["#tutien"], "tags": ["tu tien"],
        "thumbnail_texts": ["CỰC CUỐN"], "pinned_comment": "Cảm nghĩ của bạn?",
    }, ensure_ascii=False)

    # OpenAI adapter
    calls = []
    class FakeOpenAI:
        def __init__(self):
            self.responses = SimpleNamespace(create=self._create)
        def _create(self, **kw):
            calls.append(kw)
            return SimpleNamespace(status="completed", output_text=valid_json)
        def close(self): pass

    oa = OpenAISeoGenerator("fake-key", "gpt-4.1-mini", client=FakeOpenAI())
    assert json.loads(oa.generate("{}"))["titles"][0] == "Tập 1 Hay Nhất"
    assert calls[0]["text"]["format"]["schema"] == SEO_SCHEMA
    oa.close()

    # Gemini adapter
    g_calls = []
    class FakeGemini:
        def __init__(self):
            self.models = SimpleNamespace(generate_content=self._gen)
        def _gen(self, **kw):
            g_calls.append(kw)
            return SimpleNamespace(text=valid_json, candidates=[SimpleNamespace(finish_reason="STOP")])
        def close(self): pass

    gm = GeminiSeoGenerator("fake-key", "gemini-3.5-flash-lite", client=FakeGemini())
    assert json.loads(gm.generate("{}"))["hashtags"] == ["#tutien"]
    assert g_calls[0]["config"]["response_json_schema"] == SEO_SCHEMA
    gm.close()

    # Worker run_seo end-to-end with mocked generator
    ws, repo, job_id, _, out_dir = _make_job(tmp_path, segments=[{"id": "s1", "start_ms": 0, "end_ms": 3000, "source_text": "a", "translated_text": "Xin chào."}])
    save_service(ws, {"provider": "gemini", "model": "gemini-3.5-flash-lite"})
    repo.close()

    from workers import seo as seo_worker
    monkeypatch.setattr(seo_worker, "make_seo_generator", lambda p, m: GeminiSeoGenerator("fake", m, client=FakeGemini()))
    res = seo_worker.run_seo(ws.root, job_id)
    assert res["ok"] is True
    assert Path(res["txt_path"]).is_file()
    assert Path(res["json_path"]).is_file()


def test_cli_seo_prompt_only_and_consent_guard(tmp_path, capsys):
    from app.cli import main as cli_main
    ws, repo, job_id, _, _ = _make_job(tmp_path, segments=[{"id": "s1", "start_ms": 0, "end_ms": 2000, "source_text": "hi", "translated_text": "Xin chào các bạn."}])
    repo.close()

    code = cli_main(["--workspace", str(ws.root), "seo", job_id, "--prompt-only"])
    assert code == 0
    out = capsys.readouterr().out
    assert "Xin chào các bạn." in out and "YouTube" in out

    # Without --cloud-consent and without --prompt-only must fail safely
    code2 = cli_main(["--workspace", str(ws.root), "seo", job_id])
    assert code2 == 1
    err = json.loads(capsys.readouterr().err)
    assert err["error_code"] == "cloud_consent"


def test_youtube_seo_dialog_gui(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from app.seo_dialog import YouTubeSeoDialog

    app = QApplication.instance() or QApplication([])
    ws, repo, job_id, _, _ = _make_job(tmp_path, segments=[{"id": "s1", "start_ms": 0, "end_ms": 4000, "source_text": "hi", "translated_text": "Chào mừng đến tập 1."}])
    try:
        pkg = validate_seo_package({
            "titles": ["Tiêu đề thử nghiệm 1", "Tiêu đề thử nghiệm 2"],
            "hook": "Mở đầu cuốn hút.", "description": "Tóm tắt nội dung.",
            "chapters": [{"time": "00:00", "label": "Mở đầu"}],
            "hashtags": ["#tutien", "#hoathinh"], "tags": ["tu tien", "hoat hinh"],
            "thumbnail_texts": ["TẬP 1 CỰC HAY"], "pinned_comment": "Bạn thích cảnh nào nhất?",
        }, video_format="long", duration=250)
        save_seo_package(repo, ws, job_id, pkg)

        dlg = YouTubeSeoDialog(repo, ws, job_id)
        assert dlg.titles_list.count() == 2
        assert "#tutien" in dlg.hashtags_edit.text()
        assert "tu tien" in dlg.tags_edit.toPlainText()

        dlg.copy_free_prompt()
        assert "Chào mừng đến tập 1." in app.clipboard().text()

        dlg.copy_selected_title()
        assert app.clipboard().text() == "Tiêu đề thử nghiệm 1"

        dlg.desc_edit.setPlainText("Mô tả tự sửa mới.")
        dlg.save_manual_edits()
        assert load_saved_seo(ws, job_id)["custom_description"] == "Mô tả tự sửa mới."
        dlg.close()
    finally:
        repo.close()
