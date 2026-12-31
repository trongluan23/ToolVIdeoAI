import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from app.desktop import StudioWindow


@pytest.fixture
def window(tmp_path, monkeypatch, qt_app):
    app = qt_app
    window = StudioWindow(tmp_path / "studio")
    monkeypatch.setattr(window, "ensure_stt_model", lambda wanted: wanted)  # no modal download question
    from PySide6.QtWidgets import QDialog
    # No modal voice picker: keep the preselected service (the one chosen in Cài đặt → Giọng đọc).
    monkeypatch.setattr("app.voice_dialog.VoiceProviderDialog.exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(window, "error", lambda exc: pytest.fail(f"Unexpected UI error: {type(exc).__name__}: {exc}"))
    yield window
    if window.queue.active:
        window.queue.cancel_all()
        until = time.monotonic() + 15
        while window.queue.active and time.monotonic() < until:
            QTest.qWait(50)
    window.close()
    from PySide6.QtCore import QCoreApplication, QEvent
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def wait_until(predicate, seconds=30):
    end = time.monotonic() + seconds
    while not predicate() and time.monotonic() < end:
        QTest.qWait(50)
    assert predicate()


def test_band_mode_applies_without_dragging_a_region(window,media,monkeypatch):
    import shutil
    from dataclasses import asdict
    from core.segments import Segment
    from core.pipeline import run_job
    from utils.common import atomic_json,sha256,CancellationToken
    jid,folder=window.workspace.create();cfg=window.build_config();cfg['mode']='translate'
    window.repo.create(jid,None,str(media),cfg,folder)
    source=folder/'source.mp4';shutil.copy2(media,source)
    window.repo.save_artifact(jid,'source',source,'input','config',sha256(source))
    text=folder/'translation.json';atomic_json(text,{'segments':[asdict(Segment('s1',100,900,'原文','Xin chào'))]})
    window.repo.save_artifact(jid,'translation',text,'input','config',sha256(text))
    window.repo.update(jid,'running');window.repo.update(jid,'completed')
    window.show();window.refresh_jobs();window.region_subtitle_tools.setExpanded(True)
    window.region_subtitle_mask.setCurrentIndex(window.region_subtitle_mask.findData('bands'))
    window.region_band_top.setValue(8);window.region_band_bottom.setValue(20)
    assert not window.region_select_button.isVisible() and window.subtitle_bands.isVisible()
    assert window.region_subtitle_apply.isEnabled() and not window.subtitle_selected_region
    queued=[];monkeypatch.setattr(window.queue,'enqueue',queued.append)
    window.region_subtitle_apply.click()
    assert queued==[jid]
    plan=json.loads(window.repo.get(jid)['config_json'])['region_subtitles']
    assert plan['mask_mode']=='bands' and plan['band_top']==8 and plan['band_bottom']==20
    run_job(window.repo,window.workspace,jid,CancellationToken())
    window.refresh_jobs()
    assert window.preview_variant.currentData()=='revised'


def test_import_local_voice_without_translation_or_credentials(window,media,tmp_path,monkeypatch):
    import shutil,subprocess
    from PySide6.QtWidgets import QFileDialog
    from core.pipeline import run_job
    from utils.common import sha256,CancellationToken
    voice=tmp_path/'voice.mp3'
    subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=880:duration=0.5',str(voice)],check=True)
    jid,folder=window.workspace.create();cfg=window.build_config()
    cfg.update(mode='download',output_dir=str(tmp_path/'results'))
    window.repo.create(jid,None,str(media),cfg,folder)
    source=folder/'source.mp4';shutil.copy2(media,source)
    window.repo.save_artifact(jid,'source',source,'input','config',sha256(source))
    window.repo.update(jid,'running');window.repo.update(jid,'completed')
    window.show();window.refresh_jobs()
    assert window.import_voice_button.isEnabled()
    monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *a:(str(voice),'Audio'))
    monkeypatch.setattr('storage.credentials.get_key',lambda *a:pytest.fail('Local import must not need API key'))
    queued=[];monkeypatch.setattr(window.queue,'enqueue',queued.append)
    window.import_voice_button.click()
    assert queued==[jid] and len(window.repo.list())==1
    run_job(window.repo,window.workspace,jid,CancellationToken())
    window.refresh_jobs()
    assert window.preview_variant.currentData()=='revised' and window.export_button.isEnabled()
    assert window.timeline.canvas.external_voice and not window.review_rows
    assert 'file' in window.task_status(window.repo.get(jid))


def test_unclear_narration_selects_exact_cell_before_credentials_or_cloud(window,monkeypatch):
    from dataclasses import asdict
    from core.segments import Segment
    from utils.common import atomic_json,sha256
    from PySide6.QtWidgets import QMessageBox
    job,folder=window.workspace.create()
    cfg=window.build_config();cfg['mode']='translate'
    window.repo.create(job,None,'test.mp4',cfg,folder)
    rows=[asdict(Segment('s1',0,900,'甲','Xin chào')),
          asdict(Segment('s2',66880,68820,'乙','[không rõ lời gốc]'))]
    path=folder/'translation.json';atomic_json(path,{'segments':rows})
    window.repo.save_artifact(job,'translation',path,'input','config',sha256(path))
    window.repo.update(job,'running');window.repo.update(job,'awaiting_review')
    messages=[];monkeypatch.setattr(QMessageBox,'warning',lambda parent,title,message:messages.append(message))
    monkeypatch.setattr(window,'error',StudioWindow.error.__get__(window))
    monkeypatch.setattr(window,'seek_segment',lambda row,col:None)
    window.narrate_job(job)
    assert len(messages)==1 and '01:06.880' in messages[0] and 's2' in messages[0]
    assert window.review_job==job and window.editor.currentRow()==1 and window.editor.currentColumn()==3
    assert not window.editor.isColumnHidden(3)
    assert window.repo.get(job)['status']=='awaiting_review' and not window.queue.active


@pytest.mark.parametrize("accept", [False, True])
def test_retranslate_button_confirms_cost_and_queues_same_task(window, media, monkeypatch, accept):
    from dataclasses import asdict
    from core.segments import Segment
    from utils.common import atomic_json, sha256
    from PySide6.QtWidgets import QMessageBox
    jid, folder = window.workspace.create()
    cfg = window.build_config(); cfg['mode'] = 'translate'
    window.repo.create(jid, None, str(media), cfg, folder)
    for stage in ('transcript', 'translation'):
        path = folder / (stage + '.json')
        atomic_json(path, {'segments': [asdict(Segment('s1', 0, 900, '你好', '[không rõ lời gốc]' if stage == 'translation' else ''))]})
        window.repo.save_artifact(jid, stage, path, 'input', 'config', sha256(path))
    window.repo.save_artifact(jid, 'source', media, 'input', 'config', sha256(media))
    window.repo.update(jid, 'running'); window.repo.update(jid, 'awaiting_review')
    window.show(); window.refresh_jobs(); window.task_advanced.setExpanded(True)
    assert window.retranslate_button.isVisible() and window.retranslate_button.isEnabled()
    messages = []
    def confirm(parent, title, text, *args):
        messages.append(text)
        return QMessageBox.StandardButton.Yes if accept else QMessageBox.StandardButton.No
    monkeypatch.setattr(QMessageBox, 'question', confirm)
    monkeypatch.setattr('storage.credentials.get_key', lambda *a: 'test-key')
    queued = []; monkeypatch.setattr(window.queue, 'enqueue', queued.append)
    window.retranslate_button.click()
    assert len(messages) == 1 and 'phí' in messages[0] and 'sao lưu' in messages[0]
    assert queued == ([jid] if accept else [])
    assert len(window.repo.list()) == 1
    assert window.repo.get(jid)['status'] == ('queued' if accept else 'awaiting_review')


def test_ocr_checkbox_is_saved_in_recognition_settings(window):
    window.ocr_recognition.setChecked(True)
    assert window.build_config()['stt']['ocr'] is True
    window.store_settings()
    window.ocr_recognition.setChecked(False)
    window.load_settings()
    assert window.ocr_recognition.isChecked()


def test_approximation_preference_persists_and_estimated_text_is_marked(window):
    from dataclasses import asdict
    from core.segments import Segment
    from providers.translation import APPROXIMATION_WARNING
    from utils.common import atomic_json,sha256
    assert window.build_config()['translation']['uncertainty_mode']=='approximate'
    window.approximate_translation.setChecked(False);window.store_settings()
    window.approximate_translation.setChecked(True);window.load_settings()
    assert window.build_config()['translation']['uncertainty_mode']=='strict'
    jid,folder=window.workspace.create();cfg=window.build_config();cfg['mode']='translate'
    window.repo.create(jid,None,'test.mp4',cfg,folder)
    path=folder/'translation.json'
    atomic_json(path,{'segments':[asdict(Segment('s1',0,900,'原文','Một tên lính quèn',warnings=[APPROXIMATION_WARNING]))]})
    window.repo.save_artifact(jid,'translation',path,'input','config',sha256(path))
    window.repo.update(jid,'running');window.repo.update(jid,'awaiting_review')
    window.load_review(jid)
    assert window.editor.item(0,3).foreground().color().name()=='#b45309'
    assert APPROXIMATION_WARNING in window.editor.item(0,3).toolTip()
    assert '1 câu dịch gần nghĩa' in window.review_hint.text()


def test_new_project_import_is_manual_without_automatic_mode(window):
    assert window.mode.findData('auto') == -1
    assert window.mode.currentData() == 'download'
    assert 'automatic' not in window.build_config()
    assert window.current_subtitle_style()['font_color'] == '#FFFFFF'


def test_translation_wait_is_visible_without_error_dialog(window):
    window.on_event('fixture',{'stage':'translate','completed_segments':75,'total_segments':787,
        'retry_after_seconds':30,'message':'Provider giới hạn tần suất; tự tiếp tục sau 30 giây.'})
    assert '30 giây' in window.statusBar().currentMessage()
    assert 'Chờ provider 30' in window.progress.format()
    assert window.progress.value()==9
    window.on_event('fixture',{'stage':'translate','completed_segments':80,'total_segments':787})
    assert 'Chờ provider' not in window.progress.format()
    assert '80/787' in window.statusBar().currentMessage()


def test_automatic_button_is_pinned_in_draft_and_after_import(window,media):
    from core.pipeline import run_job
    from utils.common import CancellationToken
    window.show();window.source.setText(str(media))
    assert window.automatic_start.isVisible() and not window.automatic_start.isEnabled()
    assert not window.task_tools_scroll.isAncestorOf(window.automatic_start)
    assert 'Bước 1' in window.automatic_hint.text()
    jid,folder=window.workspace.create();cfg=window.build_config();cfg.update(mode='download',rights_confirmed=True)
    window.repo.create(jid,None,str(media),cfg,folder)
    run_job(window.repo,window.workspace,jid,CancellationToken())
    window.draft_active=False;window.refresh_jobs()
    window.region_subtitle_tools.setExpanded(True)
    for width,height in ((1280,850),(880,650)):
        window.resize(width,height);QTest.qWait(50)
        window.task_tools_scroll.verticalScrollBar().setValue(window.task_tools_scroll.verticalScrollBar().maximum())
        assert window.automatic_start.isVisible() and window.automatic_start.isEnabled()
        assert window.rect().contains(window.automatic_start.mapTo(window,window.automatic_start.rect().bottomRight()))


@pytest.mark.parametrize('accept',[False,True])
def test_existing_task_automatic_button_confirms_and_reuses_id(window,media,monkeypatch,accept):
    from dataclasses import asdict
    from core.segments import Segment
    from utils.common import atomic_json,sha256
    from PySide6.QtWidgets import QMessageBox
    jid,folder=window.workspace.create();cfg=window.build_config();cfg['mode']='translate'
    window.repo.create(jid,None,str(media),cfg,folder)
    window.repo.save_artifact(jid,'source',media,'input','config',sha256(media))
    path=folder/'translation.json';atomic_json(path,{'segments':[asdict(Segment('s1',100,900,'你好','Xin chào'))]})
    window.repo.save_artifact(jid,'translation',path,'input','config',sha256(path))
    window.repo.update(jid,'running');window.repo.update(jid,'awaiting_review')
    window.tts_voice.setText('fixture-voice');window.refresh_jobs()
    monkeypatch.setattr('storage.credentials.get_key',lambda *a:'not-a-real-key')
    messages=[]
    window.set_subtitle_style({'font_name':'Arial','font_size':52,'font_color':'#FFD400'})
    assert window.current_subtitle_style()=={'font_name':'Arial','font_size':52,'font_color':'#FFD400'}
    def confirm(parent,title,text,*args):
        messages.append(text)
        return QMessageBox.StandardButton.Yes if accept else QMessageBox.StandardButton.No
    monkeypatch.setattr(QMessageBox,'question',confirm)
    queued=[];monkeypatch.setattr(window.queue,'enqueue',queued.append)
    window.automatic_selected()
    assert queued==([jid] if accept else []) and len(window.repo.list())==1 and len(messages)==1
    assert 'AI33' in messages[0] and 'thủ công' in messages[0]
    if accept:
        auto=json.loads(window.repo.get(jid)['config_json'])['automatic']
        assert auto['phase']=='narration'
        assert auto['subtitle_style']==window.current_subtitle_style()


def test_quality_context_partial_remains_visible_and_rejects_changed_source(window):
    from dataclasses import asdict
    from core.segments import Segment
    from core.translation import translate_segments
    from utils.common import atomic_json,CancellationToken
    from providers.translation import QUALITY_POLICY
    job,folder=window.workspace.create()
    cfg=window.build_config();cfg.update(mode="translate")
    cfg['translation']['quality_policy']=QUALITY_POLICY
    window.repo.create(job,None,'test.mp4',cfg,folder)
    rows=[asdict(Segment('s1',0,900,'原文'))]
    atomic_json(folder/'transcript.json',{'segments':rows})
    class Translator:
        def translate(self,batch,*args):
            return json.dumps({'segments':[{'id':r['id'],'translated_text':'Bản dịch mới'} for r in batch]})
    translate_segments(rows,Translator(),cfg['translation'],folder,CancellationToken())
    window.load_review(job)
    assert window.editor.item(0,3).text()=='Bản dịch mới'
    rows[0]['source_text']='另一句'
    atomic_json(folder/'transcript.json',{'segments':rows})
    window.load_review(job)
    assert window.editor.item(0,3).text()==''


def test_original_text_is_editable_and_saved_before_translation(window):
    from dataclasses import asdict
    from core.segments import Segment
    from utils.common import atomic_json,sha256
    from PySide6.QtCore import Qt
    job,folder=window.workspace.create()
    cfg=window.build_config();cfg.update(mode='transcribe')
    window.repo.create(job,None,'test.mp4',cfg,folder)
    path=folder/'transcript.json'
    atomic_json(path,{'segments':[asdict(Segment('s1',0,900,'狗的事叫'))]})
    window.repo.save_artifact(job,'transcript',path,'input','config',sha256(path))
    window.repo.update(job,'running');window.repo.update(job,'awaiting_review')
    window.load_review(job)
    assert window.editor.item(0,2).flags() & Qt.ItemFlag.ItemIsEditable
    window.editor.item(0,2).setText('狗的视角')
    window.save_pending_review()
    assert json.loads(path.read_text(encoding='utf-8'))['segments'][0]['source_text']=='狗的视角'


def test_drag_region_apply_same_job_and_clear(window, media, monkeypatch):
    from dataclasses import asdict
    import shutil
    from core.segments import Segment
    from core.pipeline import run_job
    from utils.common import atomic_json, sha256, CancellationToken
    from PySide6.QtCore import QPoint, Qt
    job, folder = window.workspace.create()
    config = window.build_config()
    config.update(mode="translate")
    window.repo.create(job, None, str(media), config, folder)
    source = folder/"source.mp4"
    shutil.copyfile(media,source)
    window.repo.save_artifact(job,"source",source,"input","config",sha256(source))
    path = folder/"translation.json"
    atomic_json(path,{"segments":[asdict(Segment("s1",100,900,"原文","Xin chào"))]})
    window.repo.save_artifact(job,"translation",path,"input","config",sha256(path))
    window.repo.update(job,"running")
    window.repo.update(job,"completed")
    window.show()
    window.refresh_jobs()
    window.region_subtitle_mask.setCurrentIndex(window.region_subtitle_mask.findData('black'))
    window.region_crop_top.setValue(10)
    window.region_crop_bottom.setValue(10)
    assert not window.region_subtitle_blur.isEnabled()
    window.begin_region_subtitles()
    wait_until(lambda: hasattr(window.video_poster,"original") and window.poster_process is None)
    rect = window.video_poster.imageRect()
    start = QPoint(round(rect.x()+rect.width()*.05),round(rect.y()+rect.height()*.65))
    end = QPoint(round(rect.x()+rect.width()*.95),round(rect.bottom()-1))
    QTest.mousePress(window.video_poster,Qt.MouseButton.LeftButton,pos=start)
    QTest.mouseMove(window.video_poster,end)
    QTest.mouseRelease(window.video_poster,Qt.MouseButton.LeftButton,pos=end)
    assert window.region_subtitle_apply.isEnabled()
    assert window.subtitle_region_job == job
    enqueued=[]
    monkeypatch.setattr(window.queue,"enqueue",enqueued.append)
    window.region_subtitle_apply.click()
    assert enqueued == [job] and len(window.repo.list()) == 1
    caption=json.loads(window.repo.get(job)['config_json'])['region_subtitles']
    assert caption['mask_mode']=='black' and caption['crop_top']==10 and caption['crop_bottom']==10
    run_job(window.repo,window.workspace,job,CancellationToken())
    window.refresh_jobs()
    assert window.preview_variant.currentData() == "revised"
    assert "phụ đề Việt" in window.task_status(window.repo.get(job))
    first = window.repo.artifact(job,"preview")["path"]
    assert Path(window.player.source().toLocalFile()) == Path(first)
    window.apply_region_subtitles(remove=True)
    run_job(window.repo,window.workspace,job,CancellationToken())
    window.refresh_jobs()
    assert "đã bỏ phụ đề" in window.task_status(window.repo.get(job))
    assert Path(window.repo.artifact(job,"preview")["path"]).is_file() and len(window.repo.list()) == 1
    # The superseded preview is pruned; on Windows the player still holds it open, so it is queued for a later delete.
    pending = window.workspace.root / "pending-deletes.json"
    assert not Path(first).exists() or str(Path(first).resolve()) in json.loads(pending.read_text(encoding="utf-8"))
    # A local caption retry must never request translation/TTS cloud consent.
    from core.region_subtitles import prepare_region_subtitles
    prepare_region_subtitles(window.repo,window.workspace,job,{"x":.05,"y":.65,"w":.9,"h":.35})
    window.repo.update(job,"running")
    window.repo.update(job,"cancelled")
    window.load_review(job)
    assert window.resume_review_button.text() == "Tiếp tục chèn phụ đề"
    window.resume_review()
    assert enqueued[-1] == job and window.repo.get(job)["status"] == "queued"
    run_job(window.repo,window.workspace,job,CancellationToken())


def test_gui_real_media_queue(window, media, tmp_path):
    window.source.setText(str(media))
    window.mode.setCurrentIndex(0)
    window.rights.setChecked(True)
    window.output.setText(str(tmp_path / "out"))
    window.enqueue()
    wait_until(lambda: window.queue.active is None and len(window.repo.list()) == 1)
    job = window.repo.list()[0]
    assert job["status"] == "completed", job
    assert Path(job["output_path"]).is_file()
    assert window.tabs.count() == 5


def test_settings_never_persist_credentials_or_consent(window):
    window.cloud.setChecked(True)
    window.rights.setChecked(True)
    window.model_consent.setChecked(True)
    window.api_key.setText("SECRET-NOT-FOR-DISK")
    window.store_settings()
    text = (window.workspace.root / "settings.json").read_text(encoding="utf-8")
    assert "SECRET-NOT-FOR-DISK" not in text
    data = json.loads(text)
    assert "cloud_consent" not in data and "rights_confirmed" not in data
    assert data["stt"]["allow_model_download"] is False


def test_vietnamese_font_is_available(window):
    from PySide6.QtGui import QFont, QRawFont
    font = QRawFont.fromFont(QFont("Segoe UI", 10))
    assert font.supportsCharacter(ord("ờ"))


def test_translation_switch_controls_mode_and_consent(window):
    assert window.mode.currentData() == "download"
    assert not window.cloud.isEnabled()
    assert "Chỉ tải/nhập" in window.mode_hint.text()
    window.translation_enabled.setChecked(True)
    assert window.mode.currentData() == "translate"
    assert window.cloud.isEnabled()
    window.cloud.setChecked(True)
    window.translation_enabled.setChecked(False)
    assert window.mode.currentData() == "transcribe"
    assert not window.cloud.isChecked()
    window.mode.setCurrentIndex(2)
    assert window.translation_enabled.isChecked()


def test_translation_column_can_be_hidden(window):
    window.show_translation.setChecked(False)
    assert window.editor.isColumnHidden(3)
    window.show_translation.setChecked(True)
    assert not window.editor.isColumnHidden(3)


def test_saved_translation_mode_does_not_auto_grant_cloud_consent(window):
    window.translation_enabled.setChecked(True)
    window.cloud.setChecked(True)
    window.store_settings()
    window.translation_enabled.setChecked(False)
    window.load_settings()
    assert window.mode.currentData() == "download"
    assert not window.translation_enabled.isChecked()
    assert not window.cloud.isChecked()


def test_provider_switch_clears_old_catalog_and_uses_current_default(window):
    window.translation_model.addItem("openai-only-model")
    window.provider.setCurrentText("gemini")
    assert window.translation_model.text() == "gemini-3.5-flash-lite"
    assert window.translation_model.findText("openai-only-model") == -1


def test_apply_model_to_failed_job_does_not_enqueue(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    window.provider.setCurrentText("gemini")
    job, directory = window.workspace.create()
    config = window.build_config()
    config.update(mode="translate", cloud_consent=True)
    config["translation"]["model"] = "gemini-2.5-flash"
    window.repo.create(job, None, "sample.mp4", config, directory)
    window.repo.update(job, "running")
    window.repo.update(job, "failed")
    window.refresh_jobs()
    window.jobs.selectRow(0)
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    window.change_job_model()
    assert json.loads(window.repo.get(job)["config_json"])["translation"]["model"] == "gemini-3.5-flash-lite"
    assert window.queue.active is None and not window.queue.pending


@pytest.mark.parametrize("refresh_before_close", [False, True])
def test_reset_task_while_open_does_not_loop_or_block_close(window, tmp_path, refresh_before_close):
    from dataclasses import asdict
    from core.segments import Segment
    from utils.common import atomic_json
    job, folder = window.workspace.create()
    config = window.build_config()
    config["mode"] = "translate"
    window.repo.create(job, None, str(tmp_path / "old.mp4"), config, folder)
    window.repo.update(job, "running")
    window.repo.update(job, "awaiting_review")
    atomic_json(folder / "translation.json", {"segments": [asdict(Segment("s1", 0, 900, "source", "old"))]})
    window.show()
    window.refresh_jobs()
    window.editor.item(0, 3).setText("stale editor after explicit reset")
    with window.repo.db:
        for table in ("artifacts", "archived_jobs", "task_names", "jobs"):
            window.repo.db.execute("DELETE FROM " + table)
    if refresh_before_close:
        window.refresh_jobs()
    assert window.close()
    assert window.window_closed and not window.timer.isActive()
    assert window.review_job is None


def test_shutdown_force_stops_owned_process_without_close_recursion(window):
    import sys
    from PySide6.QtCore import QProcess, QTimer
    window.show()
    window.catalog = QProcess(window)
    window.catalog.finished.connect(lambda *args: QTimer.singleShot(0, window.close) if window.closing else None)
    window.catalog.start(sys.executable, ["-c", "import time; time.sleep(60)"])
    wait_until(lambda: window.catalog.state() == QProcess.ProcessState.Running)
    window.close()
    assert window.closing and not window.timer.isActive()
    window.force_shutdown()
    wait_until(lambda: window.window_closed, seconds=10)
    assert window.catalog.state() == QProcess.ProcessState.NotRunning


def test_error_dialog_is_not_reentered_from_nested_event_loop(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from utils.common import StudioError
    calls = []
    def warning(*args):
        calls.append(args)
        window.error(StudioError("fixture", "nested warning"))
        window.refresh_jobs()
    monkeypatch.setattr(QMessageBox, "warning", warning)
    # Use the real controller method instead of the fixture's fail-fast handler.
    monkeypatch.setattr(window, "error", StudioWindow.error.__get__(window))
    window.error(StudioError("fixture", "first warning"))
    assert len(calls) == 1
    assert not window.showing_error


def test_partial_translation_can_be_viewed_while_running_and_after_failure(window):
    from core.segments import Segment
    from dataclasses import asdict
    from core.incremental_translation import translation_signature
    from utils.common import atomic_json
    job, directory = window.workspace.create()
    config = window.build_config()
    config["translation"].pop("quality_policy",None)
    config["mode"] = "translate"
    window.repo.create(job, None, "sample.mp4", config, directory)
    window.repo.update(job, "running", stage="translation")
    partial = {"translation_config_hash": translation_signature(config["translation"]), "partial": True,
               "completed_segments": 1, "segments": [asdict(Segment("s1", 0, 900, "你好", "Xin chào")),
                                                        asdict(Segment("s2", 1000, 1900, "再见"))]}
    atomic_json(directory / "translation.partial.json", partial)
    window.refresh_jobs()
    window.jobs.selectRow(0)
    window.open_review()
    assert window.editor.item(0, 3).text() == "Xin chào"
    assert window.editor.item(1, 3).text() == ""
    assert "1/2" in window.review_hint.text()
    assert not window.save_review_button.isEnabled()
    window.tabs.setCurrentIndex(1)
    window.on_event(job, {"stage": "translate", "completed_segments": 1, "total_segments": 2,
                          "partial_path": str(directory / "translation.partial.json")})
    assert window.tabs.currentIndex() == 1
    partial["segments"][1]["translated_text"] = "Tạm biệt"
    partial["completed_segments"] = 2
    atomic_json(directory / "translation.partial.json", partial)
    window.refresh_jobs()
    assert window.editor.item(1, 3).text() == "Tạm biệt"
    window.repo.update(job, "failed")
    window.refresh_jobs()
    assert window.editor.item(0, 3).text() == "Xin chào"


def test_stale_partial_is_not_shown_for_changed_transcript(window):
    from core.segments import Segment
    from dataclasses import asdict
    from core.incremental_translation import translation_signature
    from utils.common import atomic_json
    job, directory = window.workspace.create()
    config = window.build_config()
    config["translation"].pop("quality_policy",None)
    config["mode"] = "translate"
    window.repo.create(job, None, "sample.mp4", config, directory)
    window.repo.update(job, "running")
    window.repo.update(job, "failed")
    atomic_json(directory / "transcript.json", {"segments": [asdict(Segment("s1", 0, 1000, "new text"))]})
    atomic_json(directory / "translation.partial.json", {"translation_config_hash": translation_signature(config["translation"]),
                "source_hash": "old-hash", "segments": [asdict(Segment("s1", 0, 1000, "old text", "obsolete translation"))]})
    window.refresh_jobs()
    window.jobs.selectRow(0)
    window.open_review()
    assert window.editor.item(0, 2).text() == "new text"
    assert window.editor.item(0, 3).text() == ""


def test_quota_pause_has_resume_button_and_displays_error(window, monkeypatch):
    from core.segments import Segment
    from dataclasses import asdict
    from core.incremental_translation import translation_signature
    from utils.common import atomic_json
    job, directory = window.workspace.create()
    config = window.build_config()
    config["translation"].pop("quality_policy",None)
    config.update(mode="translate", cloud_consent=True)
    window.repo.create(job, None, "sample.mp4", config, directory)
    window.repo.update(job, "running")
    window.repo.update(job, "failed", error_code="provider_quota", error_message="HTTP 429")
    atomic_json(directory / "translation.partial.json", {"translation_config_hash": translation_signature(config["translation"]),
        "completed_segments": 1, "segments": [asdict(Segment("s1", 0, 1000, "你好", "Xin chào")),
                                               asdict(Segment("s2", 1000, 2000, "再见"))]})
    window.refresh_jobs()
    window.jobs.selectRow(0)
    window.open_review()
    assert window.resume_review_button.isEnabled()
    assert "hạn mức" in window.review_error.text()
    assert "provider_quota" in window.review_error.toolTip()
    assert not window.resume_review_button.isHidden()
    assert window.stop_review_button.isHidden()
    assert window.translate_button.isHidden()
    assert window.save_review_button.isHidden()
    assert "Còn 1 đoạn" in window.review_hint.text()
    assert not window.stop_review_button.isEnabled()
    # A different selection in history must not redirect the editor's resume action.
    other, other_dir = window.workspace.create()
    window.repo.create(other, None, "other.mp4", config, other_dir)
    window.refresh_jobs()
    # Simulate a background selection change without navigating the workspace.
    window.jobs.blockSignals(True)
    window.jobs.selectRow(0)
    window.jobs.blockSignals(False)
    assert window.selected_job() == other
    calls = []
    def enqueue(job_id):
        calls.append(job_id)
        window.queue.pending.append(job_id)
    monkeypatch.setattr(window.queue, "enqueue", enqueue)
    window.resume_review()
    window.resume_review()
    assert calls == [job]
    assert not window.resume_review_button.isEnabled()
    assert window.stop_review_button.isEnabled()
    assert window.resume_review_button.isHidden()
    assert not window.stop_review_button.isHidden()
    window.queue.pending.clear()


def test_editor_status_updates_without_new_partial_file(window):
    from core.segments import Segment
    from dataclasses import asdict
    from utils.common import atomic_json
    from core.incremental_translation import translation_signature
    job, directory = window.workspace.create()
    config = window.build_config()
    config.update(mode="translate", cloud_consent=True)
    window.repo.create(job, None, "sample.mp4", config, directory)
    window.repo.update(job, "running")
    atomic_json(directory / "translation.partial.json", {"translation_config_hash": translation_signature(config["translation"]),
                "completed_segments": 0, "segments": [asdict(Segment("s1", 0, 1000, "你好"))]})
    window.refresh_jobs()
    window.open_review()
    assert not window.resume_review_button.isEnabled()
    window.repo.update(job, "failed", error_code="provider_quota", error_message="HTTP 429")
    window.refresh_jobs()
    assert window.resume_review_button.isEnabled()
    assert "provider_quota" in window.review_error.toolTip()


def test_transcript_editor_explains_missing_translation(window, tmp_path):
    from core.segments import Segment
    from dataclasses import asdict
    from utils.common import atomic_json
    job, directory = window.workspace.create()
    config = window.build_config()
    config["mode"] = "transcribe"
    window.repo.create(job, None, "test.mp4", config, directory)
    window.repo.update(job, "running")
    window.repo.update(job, "awaiting_review")
    atomic_json(directory / "transcript.json", {"language": "zh", "segments": [asdict(Segment("s1", 0, 1000, "你好"))]})
    window.refresh_jobs()
    window.jobs.selectRow(0)
    window.open_review()
    assert "Chưa có bản dịch" in window.review_hint.text()
    assert window.translate_button.isEnabled()
    assert window.editor.item(0, 3).text() == ""


def test_project_only_shows_translation_options_when_needed(window):
    assert window.translation_options.isHidden()
    assert window.cloud.isHidden()
    window.mode.setCurrentIndex(2)
    assert not window.translation_options.isHidden()
    assert not window.cloud.isHidden()
    window.mode.setCurrentIndex(0)
    assert window.translation_options.isHidden()
    assert window.cloud.isHidden()


def test_job_filter_clears_stale_selection_and_actions(window):
    job, directory = window.workspace.create()
    window.repo.create(job, None, "sample.mp4", window.build_config(), directory)
    window.refresh_jobs()
    assert window.selected_job() == job
    window.job_filter.setCurrentIndex(window.job_filter.findData("done"))
    assert window.jobs.rowCount() == 0
    assert window.selected_job() is None
    assert not window.jobs_primary.isEnabled()
    assert not window.jobs_more.isEnabled()
    window.job_filter.setCurrentIndex(window.job_filter.findData("active"))
    assert window.selected_job() == job


def test_job_settings_pin_target_and_restore_defaults_on_navigation(window):
    config = window.build_config()
    config["mode"] = "translate"
    config["translation"].update(batch_size=2, max_words=120)
    job, directory = window.workspace.create()
    window.repo.create(job, None, "sample.mp4", config, directory)
    window.repo.update(job, "running")
    window.repo.update(job, "failed")
    original = window.translation_fields()
    window.refresh_jobs()
    window.open_job_settings()
    assert window.tabs.currentIndex() == 4
    assert window.batch_size.value() == 2
    assert not window.job_settings_box.isHidden()
    assert window.save_settings_button.isHidden()
    other, directory = window.workspace.create()
    window.repo.create(other, None, "other.mp4", config, directory)
    window.refresh_jobs()
    window.jobs.selectRow(0)
    assert window.selected_job() == other
    window.batch_size.setValue(3)
    window.apply_translation_limits()
    assert json.loads(window.repo.get(job)["config_json"])["translation"]["batch_size"] == 3
    assert json.loads(window.repo.get(other)["config_json"])["translation"]["batch_size"] == 2
    window.tabs.setCurrentIndex(0)
    assert window.settings_job_id is None
    assert window.translation_fields() == original
    assert window.queue.active is None and not window.queue.pending


def test_shared_provider_applies_to_all_stopped_jobs_without_enqueue(window):
    from storage.translation_settings import read_service
    jobs = []
    for name in ("first.mp4", "second.mp4"):
        job, directory = window.workspace.create()
        config = window.build_config()
        config["mode"] = "translate"
        window.repo.create(job, None, name, config, directory)
        window.repo.update(job, "running")
        window.repo.update(job, "failed")
        jobs.append(job)
    window.provider.setCurrentText("gemini")
    window.store_settings()
    assert read_service(window.workspace)["provider"] == "gemini"
    for job in jobs:
        assert json.loads(window.repo.get(job)["config_json"])["translation"]["provider"] == "gemini"
        assert window.repo.get(job)["status"] == "failed"
    assert window.queue.active is None and not window.queue.pending


def test_shared_provider_change_blocked_during_execution(window):
    from storage.translation_settings import read_service
    from utils.common import StudioError
    previous = read_service(window.workspace)
    window.queue.active = "active-fixture"
    window.provider.setCurrentText("gemini")
    try:
        with pytest.raises(StudioError, match="Tạm dừng"):
            window.store_shared_service()
        assert read_service(window.workspace) == previous
    finally:
        window.queue.active = None


def test_translate_button_keeps_task_and_double_click_does_not_duplicate(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from core.segments import Segment
    from dataclasses import asdict
    from utils.common import atomic_json, sha256
    job, directory = window.workspace.create()
    config = window.build_config()
    config["mode"] = "transcribe"
    window.repo.create(job, None, "sample.mp4", config, directory)
    window.repo.update(job, "running")
    window.repo.update(job, "awaiting_review")
    path = directory / "transcript.json"
    atomic_json(path, {"segments": [asdict(Segment("s1", 0, 1000, "你好"))]})
    window.repo.save_artifact(job, "transcript", path, "input", "config", sha256(path))
    window.refresh_jobs()
    window.open_review()
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr("storage.credentials.get_key", lambda *a: "fixture-key")
    calls = []
    def enqueue(job_id):
        calls.append(job_id)
        window.queue.pending.append(job_id)
    monkeypatch.setattr(window.queue, "enqueue", enqueue)
    window.translate_review()
    window.translate_review()
    assert calls == [job]
    assert [j["id"] for j in window.repo.list()] == [job]
    assert window.repo.get(job)["mode"] == "translate"
    assert json.loads(window.repo.get(job)["config_json"])["output_dir"] == config["output_dir"]
    window.queue.pending.clear()


def test_row_action_targets_id_and_archive_is_reversible(window, monkeypatch):
    ids = []
    for name in ("first.mp4", "second.mp4"):
        job, directory = window.workspace.create()
        window.repo.create(job, None, name, window.build_config(), directory)
        window.repo.update(job, "running")
        window.repo.update(job, "failed")
        ids.append(job)
    window.refresh_jobs()
    assert window.jobs.isColumnHidden(0) and window.jobs.isColumnHidden(2)
    assert not window.jobs.isColumnHidden(1) and window.jobs.isColumnHidden(3)
    widget = window.jobs.cellWidget(0, 4)
    window.refresh_jobs()
    assert window.jobs.cellWidget(0, 4) is widget
    calls = []
    monkeypatch.setattr(window, "perform_job_action", lambda: calls.append(window.selected_job()))
    window.jobs.selectRow(0)
    window.task_action(ids[0], "open")
    assert calls == [ids[0]]
    window.task_action(ids[0], "archive")
    assert window.jobs.rowCount() == 1
    assert len(window.repo.list()) == 2
    window.job_filter.setCurrentIndex(window.job_filter.findData("archived"))
    assert window.selected_job() == ids[0]
    window.task_action(ids[0], "restore")
    assert window.jobs.rowCount() == 0
    window.job_filter.setCurrentIndex(window.job_filter.findData("all"))
    assert window.jobs.rowCount() == 2
    assert not window.repo.archived_ids()
    from PySide6.QtWidgets import QInputDialog
    original_source = window.repo.get(ids[0])["local_source"]
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: ("Video kể chuyện số 1", True))
    window.task_action(ids[0], "rename")
    assert window.repo.task_names()[ids[0]] == "Video kể chuyện số 1"
    assert window.repo.get(ids[0])["local_source"] == original_source
    assert len(window.repo.list()) == 2


def test_repeated_start_for_active_video_does_not_create_task(window, media, monkeypatch):
    window.source.setText(str(media))
    window.mode.setCurrentIndex(0)
    window.rights.setChecked(True)
    calls = []
    def enqueue(job_id):
        calls.append(job_id)
        window.queue.pending.append(job_id)
    monkeypatch.setattr(window.queue, "enqueue", enqueue)
    window.enqueue()
    window.enqueue()
    assert len(window.repo.list()) == 1
    assert len(calls) == 1
    window.queue.pending.clear()


def test_ai33_uses_same_task_requires_consent_and_keeps_key_out_of_files(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from core.segments import Segment
    from dataclasses import asdict
    from utils.common import atomic_json, sha256
    window.tts_voice.setText("vbee:fixture-voice")
    window.tts_key.setText("AI33-SECRET-NEVER-TO-DISK")
    window.background_source.setCurrentIndex(window.background_source.findData("demucs"))
    window.keep_background.setChecked(True)
    window.background_gain.setValue(30)
    window.background_model_consent.setChecked(True)
    window.save_tts_settings()
    window.store_settings()
    for name in ("settings.json", "narration-settings.json", "translation-provider.json"):
        assert "AI33-SECRET" not in (window.workspace.root / name).read_text(encoding="utf-8")
    from storage.narration_settings import load_mix
    assert not load_mix(window.workspace)["allow_model_download"]
    job, folder = window.workspace.create()
    config = window.build_config()
    config["mode"] = "translate"
    window.repo.create(job, None, "sample.mp4", config, folder)
    window.repo.update(job, "running")
    window.repo.update(job, "completed")
    path = folder / "translation.json"
    atomic_json(path, {"segments": [asdict(Segment("s1", 0, 1000, "你好", "Xin chào"))]})
    window.repo.save_artifact(job, "translation", path, "input", "config", sha256(path))
    monkeypatch.setattr("storage.credentials.get_key", lambda provider: "fixture-key" if provider == "ai33" else None)
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.No)
    window.narrate_job(job)
    assert window.repo.get(job)["status"] == "completed"
    assert not window.queue.pending and window.queue.active is None
    calls = []
    def enqueue(job_id):
        calls.append(job_id)
        window.queue.pending.append(job_id)
    monkeypatch.setattr(window.queue, "enqueue", enqueue)
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    window.narrate_job(job)
    window.narrate_job(job)
    assert calls == [job]
    assert [j["id"] for j in window.repo.list()] == [job]
    saved = json.loads(window.repo.get(job)["config_json"])
    assert saved["next_action"] == "tts" and saved["tts_consent"]
    assert saved["tts_mode"] == "srt" and saved["tts"]["speed"] == 1.0
    assert saved["tts"]["provider"] == "ai33"
    assert saved["tts_mix"]["enabled"] and saved["tts_mix"]["gain"] == 0.3
    assert saved["tts_mix"]["allow_model_download"]
    assert "AI33-SECRET" not in window.repo.get(job)["config_json"]
    window.queue.pending.clear()


def test_add_file_previews_in_center_without_creating_task(window, media):
    window.show()
    window.source.setText(str(media))
    wait_until(lambda: Path(window.player.source().toLocalFile()) == media.resolve() and
               window.video_poster.pixmap() is not None and not window.video_poster.pixmap().isNull())
    wait_until(lambda: window.timeline.canvas.duration > 0)
    assert window.preview_stack.currentWidget() is window.video_poster
    assert window.draft_active
    assert window.start_button.isVisible()
    assert window.repo.list() == []
    assert not window.queue.active and not window.queue.pending
    assert window.center_splitter.isAncestorOf(window.preview_stack)
    assert window.center_splitter.isAncestorOf(window.editor)
    assert not isinstance(window.tabs, __import__('PySide6.QtWidgets', fromlist=['QTabWidget']).QTabWidget)


def test_task_selection_and_settings_keep_one_workspace(window, media, tmp_path):
    import shutil
    from dataclasses import asdict
    from core.segments import Segment
    from utils.common import atomic_json
    other_file = tmp_path / "second.mp4"
    shutil.copyfile(media, other_file)
    records = []
    for source, text in ((media, "第一段"), (other_file, "第二段")):
        job, folder = window.workspace.create()
        config = window.build_config()
        config["mode"] = "transcribe"
        window.repo.create(job, None, str(source), config, folder)
        window.repo.update(job, "running")
        window.repo.update(job, "awaiting_review")
        atomic_json(folder / "transcript.json", {"segments": [asdict(Segment("s1", 0, 900, text))]})
        records.append((job, source, text))
    window.show()
    window.refresh_jobs()
    for job, source, text in records:
        window.task_action(job, "open")
        assert window.workspace_job == window.review_job == job
        assert Path(window.player.source().toLocalFile()) == source.resolve()
        assert window.editor.item(0, 2).text() == text
        assert window.work_translate.isEnabled()
        assert not window.work_narrate.isEnabled()
    first_id = records[0][0]
    window.task_action(first_id, "open")
    window.editor.item(0, 3).setText("Bản sửa được giữ khi chuyển task")
    window.task_action(records[1][0], "open")
    first_file = window.workspace.owned(first_id) / "transcript.json"
    assert json.loads(first_file.read_text(encoding="utf-8"))["segments"][0]["translated_text"] == "Bản sửa được giữ khi chuyển task"
    url = window.player.source()
    window.tabs.setCurrentIndex(4)
    assert window.tool_stack.currentIndex() == 1
    assert window.player.source() == url
    assert window.center_splitter.isVisible()
    assert len(window.repo.list()) == 2


def test_revised_preview_auto_attaches_and_edit_invalidates_it(window, media, tmp_path, monkeypatch):
    from dataclasses import asdict
    import wave
    from core.segments import Segment
    from core.timeline_narration import make_preview
    from utils.common import CancellationToken, atomic_json, sha256
    from utils.config import Limits
    audio = tmp_path / "aligned.wav"
    with wave.open(str(audio), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(48000)
        stream.writeframes(b"\0\0" * 48000)
    revised = tmp_path / "revised.mkv"
    make_preview(media, audio, revised, CancellationToken(), Limits(min_free_bytes=1))
    job, folder = window.workspace.create()
    config = window.build_config()
    config.update(mode="translate", next_action="tts", tts_mode="timeline", output_dir=str(tmp_path / "kết quả"))
    window.repo.create(job, None, str(media), config, folder)
    window.repo.update(job, "running")
    window.repo.update(job, "awaiting_review")
    path = folder / "translation.json"
    atomic_json(path, {"segments": [asdict(Segment("s1", 100, 900, "你好", "Xin chào"))]})
    digest = sha256(path)
    window.repo.save_artifact(job, "translation", path, "input", "config", digest)
    window.repo.save_artifact(job, "preview", revised, digest, "config", sha256(revised))
    atomic_json(folder / "narration-timeline.json", {"synchronized_to_video": True, "input_hash": digest,
                "segments": [{"id": "s1", "actual_end_ms": 800}]})
    window.show()
    window.refresh_jobs()
    assert window.preview_variant.currentData() == "revised"
    assert Path(window.player.source().toLocalFile()) == revised
    assert window.work_listen.isHidden()  # Playback uses the viewer's common controls.
    assert window.export_button.isEnabled()
    from PySide6.QtWidgets import QFileDialog
    from core.pipeline import run_job
    saved_video = Path(config["output_dir"]) / "videos" / (media.stem + "_thuyet_minh.mp4")
    def save_dialog(*args):
        assert Path(args[2]) == saved_video
        assert saved_video.parent.is_dir()
        return str(saved_video), "Video MP4 (*.mp4)"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", save_dialog)
    enqueued = []
    monkeypatch.setattr(window.queue, "enqueue", enqueued.append)
    window.export_button.click()
    assert enqueued == [job]
    run_job(window.repo, window.workspace, job, CancellationToken())
    window.refresh_jobs()
    assert saved_video.is_file() and window.repo.artifact(job, "render")
    assert window.timeline.canvas.voices == {"s1": 800}
    window.open_timeline_segment(0)
    assert window.edit_dock.currentIndex() == 1
    assert window.editor.currentRow() == 0
    window.preview_variant.setCurrentIndex(0)
    assert Path(window.player.source().toLocalFile()) == media.resolve()
    window.preview_variant.setCurrentIndex(1)
    # GUI export auto-cleans the preview artifact; "Bản sửa" then plays the verified exported MP4.
    assert Path(window.player.source().toLocalFile()) in (revised, saved_video)
    window.editor.item(0, 3).setText("Bản dịch đã thay đổi")
    window.save_translation(False)
    assert window.repo.artifact(job, "preview") is None
    assert window.repo.artifact(job, "render") is None
    assert saved_video.is_file()
    assert not window.timeline.canvas.voices
    assert window.preview_variant.currentData() == "original"
    assert not window.preview_variant.model().item(1).isEnabled()
    assert Path(window.player.source().toLocalFile()) == media.resolve()
    assert len(window.repo.list()) == 1
    window.repo.update(job, "running")
    window.refresh_jobs()
    from PySide6.QtCore import Qt
    assert not window.editor.item(0, 3).flags() & Qt.ItemFlag.ItemIsEditable
    window.repo.update(job, "failed")


def test_editor_search_filters_rows_without_breaking_indices_or_save(window):
    from dataclasses import asdict
    from core.segments import Segment
    from utils.common import atomic_json, sha256
    job, folder = window.workspace.create()
    cfg = window.build_config()
    cfg["mode"] = "translate"
    window.repo.create(job, None, "sample.mp4", cfg, folder)
    rows = [
        asdict(Segment("s1", 0, 1000, "你好", "Xin chào buổi sáng")),
        asdict(Segment("s2", 1200, 2200, "再见", "Tạm biệt nhé")),
    ]
    path = folder / "translation.json"
    atomic_json(path, {"segments": rows})
    window.repo.save_artifact(job, "translation", path, "in", "cfg", sha256(path))
    window.repo.update(job, "running")
    window.repo.update(job, "awaiting_review")
    window.show()
    window.refresh_jobs()
    assert window.job_count_badge.text() == "1"
    assert not window.library_empty.isVisible()
    window.editor_search.setText("tạm biệt")
    assert window.editor.isRowHidden(0)
    assert not window.editor.isRowHidden(1)
    window.editor.item(1, 3).setText("Hẹn gặp lại")
    window.save_translation(False)
    saved = json.loads(path.read_text(encoding="utf-8"))["segments"]
    assert saved[0]["translated_text"] == "Xin chào buổi sáng"
    assert saved[1]["translated_text"] == "Hẹn gặp lại"
    window.editor_search.clear()
    assert not window.editor.isRowHidden(0) and not window.editor.isRowHidden(1)


def test_url_button_toggles_source_bar_and_empty_library_hint(window):
    window.show()
    window.refresh_jobs()
    assert window.job_count_badge.text() == "0"
    assert window.library_empty.isVisible()
    assert not window.source_bar.isVisible()
    window.url_button.click()
    assert window.source_bar.isVisible()
    window.url_button.click()
    assert not window.source_bar.isVisible()


def test_gui_cookie_settings_and_douyin_share_text_enqueue(window, tmp_path, monkeypatch):
    from storage.download_settings import load_download_settings
    cookie = tmp_path / "douyin-cookies.txt"
    cookie.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    window.cookie_source.setCurrentIndex(window.cookie_source.findData("file"))
    window.cookie_file.setText(str(cookie))
    assert window.cookie_file.isEnabled()
    window.store_settings()
    window.cookie_source.setCurrentIndex(window.cookie_source.findData("none"))
    window.cookie_file.clear()
    window.load_settings()
    assert window.cookie_source.currentData() == "file"
    assert Path(window.cookie_file.text()) == cookie.resolve()
    assert load_download_settings(window.workspace)["cookie_source"] == "file"
    queued = []
    monkeypatch.setattr(window.queue, "enqueue", queued.append)
    window.source.setText("4.89 复制打开抖音，看看【测试】 https://www.douyin.com/?modal_id=7692401737549876530")
    window.rights.setChecked(True)
    window.enqueue()
    assert len(queued) == 1
    assert window.repo.get(queued[0])["source_url"] == "https://www.douyin.com/video/7692401737549876530"


def test_in_app_browser_login_updates_cookie_source_and_can_clear(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    import app.browser_login as bl
    from storage.download_settings import load_download_settings, save_app_cookies
    assert "QtWebEngine" not in bl._desktop_user_agent("Mozilla/5.0 Chrome/131.0 QtWebEngine/6.8.0 Safari/537.36")
    opened = []
    class FakeDialog:
        def __init__(self, workspace, initial_url, parent=None):
            opened.append(initial_url)
            self.workspace = workspace
            self.saved = False
        def exec(self):
            save_app_cookies(self.workspace, [
                (".douyin.com", "/", True, 0, "s_v_web_id", "v1"),
                (".bilibili.com", "/", True, 1893456000, "SESSDATA", "s1"),
            ])
            self.saved = True
            return 1
    monkeypatch.setattr(bl, "BrowserLoginDialog", FakeDialog)
    window.source.setText("https://www.bilibili.com/video/BV1xx411c7mD")
    window.open_browser_login()
    assert opened == ["https://www.bilibili.com/"]
    assert window.cookie_source.currentData() == "app"
    assert load_download_settings(window.workspace)["cookie_source"] == "app"
    assert "Douyin" in window.app_cookie_status.text() and "Bilibili" in window.app_cookie_status.text()
    assert window.clear_app_cookies_button.isEnabled()
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    window.clear_browser_session()
    assert window.cookie_source.currentData() == "none"
    assert not window.clear_app_cookies_button.isEnabled()


def test_voice_settings_switch_to_vieneu_and_reload(window, tmp_path):
    window.tts_provider.setCurrentIndex(window.tts_provider.findData("vieneu"))
    assert window.vieneu_box.isHidden() is False and window.ai33_box.isHidden()
    window.vieneu_voice.setCurrentText("Mai Anh"); window.vieneu_device.setCurrentIndex(window.vieneu_device.findData("auto"))
    window.save_tts_settings()
    from storage.narration_settings import load_settings
    assert load_settings(window.workspace) == {"provider": "vieneu", "voice_id": "Mai Anh", "speed": 1.0, "device": "auto"}
    window.tts_provider.setCurrentIndex(window.tts_provider.findData("ai33"))
    assert window.ai33_box.isHidden() is False and window.vieneu_box.isHidden()


def test_generation_asks_service_each_time_and_remembers_both_voices(window, monkeypatch):
    from dataclasses import asdict
    from PySide6.QtWidgets import QDialog, QMessageBox
    from app.voice_dialog import VoiceProviderDialog
    from core.segments import Segment
    from storage.narration_settings import load_settings, load_voices
    from utils.common import atomic_json, sha256
    job, folder = window.workspace.create()
    cfg = window.build_config(); cfg["mode"] = "translate"
    window.repo.create(job, None, "sample.mp4", cfg, folder)
    path = folder / "translation.json"; atomic_json(path, {"segments": [asdict(Segment("s1", 0, 1000, "你好", "Xin chào"))]})
    window.repo.save_artifact(job, "translation", path, "input", "config", sha256(path))
    window.repo.update(job, "running"); window.repo.update(job, "completed")
    window.tts_voice.setText("vbee:fixture")
    monkeypatch.setattr("storage.credentials.get_key", lambda provider: None)   # VieNeu needs no AI33 key
    seen = []
    def pick_vieneu(dialog):
        seen.append((dialog.ai33_voice.text(), dialog.ai33_note.isHidden()))
        dialog.vieneu.setChecked(True); dialog.vieneu_voice.setCurrentText("Mai Anh")
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(VoiceProviderDialog, "exec", pick_vieneu)
    messages = []
    monkeypatch.setattr(QMessageBox, "question", lambda parent, title, text, *a: messages.append(text) or QMessageBox.StandardButton.Yes)
    queued = []; monkeypatch.setattr(window.queue, "enqueue", queued.append)
    window.narrate_job(job)
    assert seen == [("vbee:fixture", False)]          # AI33 voice offered, missing key shown
    assert queued == [job] and "VieNeu" in messages[0] and "Mai Anh" in messages[0]
    config = json.loads(window.repo.get(job)["config_json"])
    assert config["tts"]["provider"] == "vieneu" and config["tts_mode"] == "timeline"
    assert load_settings(window.workspace)["provider"] == "vieneu" and window.tts_provider.currentData() == "vieneu"
    voices = load_voices(window.workspace)
    assert voices["ai33"]["voice_id"] == "vbee:fixture" and voices["vieneu"]["voice_id"] == "Mai Anh"
    monkeypatch.setattr(VoiceProviderDialog, "exec", lambda dialog: QDialog.DialogCode.Rejected)
    window.repo.update(job, "running"); window.repo.update(job, "completed")
    queued.clear(); window.narrate_job(job)
    assert queued == []                                 # cancelling the picker starts nothing


def test_mac_menu_shortcuts_drive_the_real_window(window):
    """Cmd shortcuts of the macOS menu bar: navigation, find, save of the translation being typed, settings."""
    from dataclasses import asdict
    from PySide6.QtGui import QKeySequence
    from PySide6.QtWidgets import QApplication, QLineEdit
    from app.mac_menu import install_mac_menu, shortcut_table
    from core.segments import Segment
    from utils.common import atomic_json, sha256
    bar = install_mac_menu(window)
    actions = {a.text(): a for top in bar.actions() for a in top.menu().actions()}
    expect = {"Dự án mới": QKeySequence.StandardKey.New, "Mở file video…": QKeySequence.StandardKey.Open,
              "Lưu bản dịch": QKeySequence.StandardKey.Save, "Đóng cửa sổ": QKeySequence.StandardKey.Close,
              "Thoát AI Video Studio": QKeySequence.StandardKey.Quit, "Sao chép": QKeySequence.StandardKey.Copy,
              "Dán": QKeySequence.StandardKey.Paste, "Hoàn tác": QKeySequence.StandardKey.Undo,
              "Chọn tất cả": QKeySequence.StandardKey.SelectAll, "Tìm trong lời thoại": QKeySequence.StandardKey.Find}
    for text, key in expect.items():
        assert actions[text].shortcut() == QKeySequence(key), text
    assert actions["Công việc"].shortcut() == QKeySequence("Ctrl+2") and actions["Thu nhỏ"].shortcut() == QKeySequence("Ctrl+M")
    assert actions["Cài đặt…"].menuRole() == actions["Cài đặt…"].MenuRole.PreferencesRole
    assert len({s for _, _, s in shortcut_table(bar)}) == len(shortcut_table(bar)), "two actions share a shortcut"

    actions["Cài đặt…"].trigger(); assert window.tabs.currentIndex() == 4
    actions["Công việc"].trigger(); assert window.tabs.currentIndex() == 1
    actions["Dự án mới"].trigger(); assert window.tabs.currentIndex() == 0
    window.show(); QApplication.processEvents()
    actions["Lưu bản dịch"].trigger()  # nothing open: a hint, no error
    assert "Chưa mở bản dịch" in window.statusBar().currentMessage()

    job, folder = window.workspace.create()
    cfg = window.build_config(); cfg["mode"] = "translate"
    window.repo.create(job, None, "sample.mp4", cfg, folder)
    path = folder / "translation.json"
    atomic_json(path, {"segments": [asdict(Segment("s1", 0, 1000, "你好", "Xin chào"))]})
    window.repo.save_artifact(job, "translation", path, "in", "cfg", sha256(path))
    window.repo.update(job, "running"); window.repo.update(job, "awaiting_review")
    window.refresh_jobs(); window.load_review(job)
    actions["Tìm trong lời thoại"].trigger(); assert window.tabs.currentIndex() == 2
    window.editor.setFocus(); window.editor.editItem(window.editor.item(0, 3)); QApplication.processEvents()
    cell = QApplication.focusWidget()
    if isinstance(cell, QLineEdit) and window.editor.isAncestorOf(cell):
        cell.setText("Chào buổi sáng")  # still typing: not yet in the table item
    else:
        window.editor.item(0, 3).setText("Chào buổi sáng")  # offscreen platform without keyboard focus
    actions["Lưu bản dịch"].trigger()
    assert json.loads(path.read_text(encoding="utf-8"))["segments"][0]["translated_text"] == "Chào buổi sáng"
