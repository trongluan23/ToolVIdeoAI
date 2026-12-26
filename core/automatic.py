"""Process an already imported video into a revised preview; export is manual."""
import json
from pathlib import Path

from core.pipeline import config_hash, run_job
from storage.repository import now
from storage.narration_settings import validate_settings, validate_mix
from utils.common import Cancelled, StudioError, atomic_json, sha256

PHASES = ("speech", "narration", "subtitles", "export", "done")
PHASE_LABELS = {"speech":"Nhận diện và dịch","narration":"Tạo và ghép thuyết minh",
                "subtitles":"Chọn vùng và chèn phụ đề","export":"Hoàn tất Bản sửa","done":"Hoàn tất"}


def automatic_settings(voice, mix, subtitles="auto", subtitle_style=None):
    from utils.subtitle_style import validate_style
    if subtitles not in ("auto", "bands", "off"):
        raise StudioError("automatic_settings", "Chọn phụ đề tự động, dải đen hoặc không phụ đề.")
    return {"enabled":True,"phase":"speech","consent":False,"tts":validate_settings(voice),
            "mix":validate_mix(mix),"subtitles":subtitles,"subtitle_style":validate_style(subtitle_style)}


def set_phase(repo, job_id, phase):
    job = repo.get(job_id); config = json.loads(job["config_json"])
    config["automatic"]["phase"] = phase
    if phase != "done" or config.get("next_action")=="export": config.pop("next_action",None)
    if phase != "speech": config["automatic"].pop("force_speech",None)
    with repo.db:
        repo.db.execute("UPDATE jobs SET config_json=?,updated_at=? WHERE id=?",(json.dumps(config),now(),job_id))
        repo.db.execute("UPDATE artifacts SET config_hash=? WHERE job_id=? AND stage='source'",
                        (config_hash(config),job_id))


def prepare_existing(repo, workspace, job_id, settings, translation, stt=None):
    job=repo.get(job_id)
    if job["status"] in ("running","queued") or settings.get("consent") is not True:
        raise StudioError("automatic_state", "Dừng task và xác nhận tự động trước khi tiếp tục.")
    if not valid_artifact(repo,job_id,"source"):
        raise StudioError("automatic_source", "Cần video đã nhập/tải hợp lệ trên task này.")
    if job["mode"] == "transcribe" and job["status"] in ("completed","awaiting_review") and valid_artifact(repo,job_id,"transcript"):
        from core.speech_pipeline import prepare_translation
        prepare_translation(repo,workspace,job_id,translation)
        job=repo.get(job_id)
    config=json.loads(job["config_json"])
    settings=dict(settings)
    if job["mode"] == "translate" and valid_artifact(repo,job_id,"translation"):
        settings["phase"]="narration"
        settings["approved_translation_hash"]=repo.artifact(job_id,"translation")["content_hash"]
    config.update(mode="translate",cloud_consent=True,automatic=settings)
    if settings["phase"] == "speech":
        settings["force_speech"]=True
        config["translation"]={"uncertainty_mode":"approximate",**translation}
        if stt is not None and not valid_artifact(repo,job_id,"transcript"):
            config["stt"]=stt
        config.setdefault("stt",{})["ocr"]=True
        config.pop("next_action",None)
    with repo.db:
        repo.db.execute("UPDATE jobs SET mode='translate',config_json=?,status='queued',stage='automatic',error_code=NULL,error_message=NULL,updated_at=? WHERE id=?",(json.dumps(config),now(),job_id))
        repo.db.execute("UPDATE artifacts SET config_hash=? WHERE job_id=? AND stage='source'",(config_hash(config),job_id))


def valid_artifact(repo, job_id, stage, reference=None):
    artifact = repo.artifact(job_id,stage)
    return bool(artifact and (reference is None or artifact["input_hash"] == reference)
                and Path(artifact["path"]).is_file() and sha256(artifact["path"]) == artifact["content_hash"])


def preparation_boundary(repo, job_id):
    # A reused completed stage may leave the overall job queued. The existing
    # stage preparers intentionally require an idle/review state.
    with repo.db:
        repo.db.execute("UPDATE jobs SET status='awaiting_review',stage='automatic' WHERE id=? AND status IN ('queued','running')",(job_id,))


def subtitle_plan(repo, workspace, job_id, automatic, token, progress=lambda event:None):
    from core.narration import translation_input
    from core.media import probe
    from core.region_subtitles import validate_region, band_region, build_ass
    path,_ = translation_input(repo,workspace,job_id)
    data = json.loads(path.read_text(encoding="utf-8"))
    source = repo.artifact(job_id,"source")
    if not valid_artifact(repo,job_id,"source"):
        raise StudioError("automatic_source", "Video nguồn thay đổi; chưa tự chọn vùng phụ đề.")
    info = probe(Path(source["path"]),token)
    video = next(s for s in info["streams"] if s.get("codec_type")=="video")
    evidence=data.get("ocr",{})
    candidate = evidence.get("recommended_region")
    if not evidence.get("style_samples") or (automatic["subtitles"] == "auto" and not candidate):
        from core.ocr_subtitles import available, refine
        if available() and data["segments"]:
            rows=data["segments"];count=min(12,len(rows))
            indices=sorted({round(i*(len(rows)-1)/max(1,count-1)) for i in range(count)})
            _,evidence=refine(source["path"],[rows[i] for i in indices],
                              workspace.owned(job_id),token,progress,direct_seek=True)
            candidate=candidate or evidence.get("recommended_region")
    from utils.subtitle_style import validate_style
    style=validate_style(automatic.get("subtitle_style"))
    from core.source_subtitle_style import estimate
    style,style_report=estimate(source["path"],evidence.get("style_samples",[]),video["height"],style,token)
    progress({"stage":"region_subtitles","message":style_report["reason"]})
    plan = {"mask_mode":"bands","band_top":0,"band_bottom":24,**style,"blur":18}
    reason = "Dải đen dưới 24% vì không có vùng OCR đủ tin cậy."
    if automatic["subtitles"] == "auto" and candidate:
        plan.update(mask_mode="blur",region=validate_region(candidate))
        reason = "Vùng phụ đề được xác định từ các dòng OCR đã đối chiếu."
    else:
        plan["region"] = band_region(0,24)
        if automatic["subtitles"] == "bands": reason = "Dải đen dưới theo lựa chọn tự động."
    try:
        build_ass(data["segments"],plan["region"],video["width"],video["height"],plan["font_size"],plan["font_name"],plan["font_color"])
    except StudioError as exc:
        if exc.code != "subtitle_fit": raise
        plan.update(mask_mode="bands",band_bottom=30,region=band_region(0,30))
        build_ass(data["segments"],plan["region"],video["width"],video["height"],plan["font_size"],plan["font_name"],plan["font_color"])
        reason = "Tự tăng dải dưới để bản dịch dài không bị cắt chữ."
    atomic_json(workspace.owned(job_id)/"automatic-subtitles.json",{"reason":reason,"plan":plan,"source_style":style_report})
    return plan


def speech_step(repo, workspace, job_id, token, progress):
    from storage.translation_settings import initialize_service
    from utils.config import Limits
    from core.speech_pipeline import run_speech,translate_current
    config=json.loads(repo.get(job_id)["config_json"])
    service=initialize_service(workspace,repo,config.get("translation"))
    config=repo.use_translation_service(job_id,service)
    with repo.db:
        repo.db.execute("UPDATE jobs SET status='running',stage='transcript',error_code=NULL,error_message=NULL WHERE id=?",(job_id,))
    limits=Limits(**config["limits"])
    if config.get("translation_only"):
        return translate_current(repo,workspace,job_id,config,token,limits,progress)
    source=repo.artifact(job_id,"source")
    return run_speech(repo,workspace,job_id,Path(source["path"]),config,token,limits,progress)


def run_automatic(repo, workspace, job_id, token, progress):
    from core.narration import translation_input, prepare_narration
    from core.region_subtitles import prepare_region_subtitles
    try:
        initial = json.loads(repo.get(job_id)["config_json"])
        auto = initial["automatic"]
        if not initial.get("rights_confirmed") or not initial.get("cloud_consent") or auto.get("consent") is not True:
            raise StudioError("automatic_consent", "Cần xác nhận quyền sử dụng, dịch cloud và tạo giọng trước khi chạy tự động.")
        if auto.get("phase") not in PHASES:
            raise StudioError("automatic_state", "Checkpoint tự động không hợp lệ.")
        validate_settings(auto["tts"]);validate_mix(auto["mix"])
        from utils.subtitle_style import validate_style, resolve_font
        style=validate_style(auto.get("subtitle_style"))
        if auto.get("subtitles") != "off": resolve_font(style["font_name"])
        if auto.get("subtitles") not in ("auto","bands","off") or initial.get("mode") != "translate":
            raise StudioError("automatic_settings", "Cấu hình xử lý tự động không hợp lệ.")
        source=repo.artifact(job_id,"source")
        if not valid_artifact(repo,job_id,"source") or not Path(source["path"]).resolve().is_relative_to(workspace.owned(job_id)):
            raise StudioError("automatic_source", "Hãy nhập/tải video thủ công trước khi chạy xử lý tự động.")
        while True:
            token.check()
            job=repo.get(job_id);config=json.loads(job["config_json"]);auto=config["automatic"];phase=auto["phase"]
            progress({"stage":"automatic","phase":phase,"message":f"Tự động: {PHASE_LABELS[phase]}"})
            if phase == "speech":
                if auto.get("force_speech") or not valid_artifact(repo,job_id,"translation"):
                    speech_step(repo,workspace,job_id,token,progress)
                set_phase(repo,job_id,"narration")
            elif phase == "narration":
                try:
                    path,_=translation_input(repo,workspace,job_id)
                except StudioError as exc:
                    tr_art=repo.artifact(job_id,"translation")
                    tr_hash=tr_art["content_hash"] if tr_art else None
                    if exc.code=="translation_uncertain" and tr_hash and auto.get("repaired_translation_hash")!=tr_hash:
                        from core.auto_repair import repair_uncertain_segments
                        rep=repair_uncertain_segments(repo,workspace,job_id,token,progress)
                        if rep.get("attempted"):
                            config=json.loads(repo.get(job_id)["config_json"]);auto=config["automatic"]
                            path,_=translation_input(repo,workspace,job_id)
                        else:
                            raise
                    else:
                        raise
                digest=sha256(path)
                previous=config.get("narration_translation_hash")
                if previous and previous!=digest and auto.get("approved_translation_hash")!=digest:
                    raise StudioError("automatic_translation_changed", "Bản dịch đã đổi sau khi tạo/yêu cầu giọng; xác nhận SRT mới trước khi tiếp tục tự động.")
                ready=valid_artifact(repo,job_id,"dubbed_audio",digest) and valid_artifact(repo,job_id,"preview",digest)
                if not ready:
                    if config.get("next_action") != "tts" or previous != digest:
                        preparation_boundary(repo,job_id)
                        prepare_narration(repo,workspace,job_id,auto["tts"],mix=auto["mix"],allow_model_download=auto.get("tts_allow_model_download") is True)
                    run_job(repo,workspace,job_id,token,progress,_automatic_step=True)
                set_phase(repo,job_id,"subtitles")
            elif phase == "subtitles":
                path,_=translation_input(repo,workspace,job_id)
                if not valid_artifact(repo,job_id,"dubbed_audio",sha256(path)):
                    set_phase(repo,job_id,"narration");continue
                if auto["subtitles"] != "off":
                    if config.get("next_action") != "region_subtitles":
                        plan=subtitle_plan(repo,workspace,job_id,auto,token,progress)
                        preparation_boundary(repo,job_id)
                        prepare_region_subtitles(repo,workspace,job_id,**plan)
                    if repo.get(job_id)["status"] != "completed":
                        run_job(repo,workspace,job_id,token,progress,_automatic_step=True)
                set_phase(repo,job_id,"done")
            elif phase == "export":
                # Old checkpoints may still point at the removed export phase.
                # Finish the preview without executing that pending export.
                set_phase(repo,job_id,"done")
            else:
                text,_=translation_input(repo,workspace,job_id)
                output=repo.artifact(job_id,"preview")
                if not valid_artifact(repo,job_id,"preview",sha256(text)):
                    raise StudioError("automatic_output", "Bản sửa bị thiếu hoặc thay đổi; cần kiểm tra trước khi xuất thủ công.")
                atomic_json(workspace.owned(job_id)/"automatic-report.json",{"completed":True,"preview":output["path"],"sha256":output["content_hash"],"export":"manual"})
                with repo.db:
                    repo.db.execute("UPDATE jobs SET status='completed',stage='completed',progress=1,output_path=?,error_code=NULL,error_message=NULL,updated_at=? WHERE id=?",(output["path"],now(),job_id))
                return Path(output["path"])
    except (Cancelled, KeyboardInterrupt):
        with repo.db:
            repo.db.execute("UPDATE jobs SET status='cancelled',stage='cancelled',error_code='cancelled',error_message=?,updated_at=? WHERE id=?",
                            ("Đã dừng tự động; có thể tiếp tục từ checkpoint.",now(),job_id))
        raise Cancelled() from None
    except Exception as exc:
        code=exc.code if isinstance(exc,StudioError) else "automatic_failed"
        message=str(exc) if isinstance(exc,StudioError) else "Xử lý tự động thất bại; kết quả trung gian được giữ để kiểm tra."
        review=code in ("translation_uncertain","empty_translation","tts_translation","automatic_translation_changed","subtitle_fit")
        with repo.db:
            repo.db.execute("UPDATE jobs SET status=?,stage=?,error_code=?,error_message=?,updated_at=? WHERE id=?",
                            ("awaiting_review" if review else "failed","review" if review else "automatic",code,message,now(),job_id))
        if review:
            progress({"stage":"review","message":message});return None
        raise StudioError(code,message) from None
