import json, shutil, sqlite3, uuid
from datetime import datetime, timezone
from pathlib import Path

from utils.common import StudioError, atomic_json, sha256

DOWNSTREAM_STAGES = "('translation','tts','subtitles','render','preview','dubbed_audio','narration_srt')"
TRANSITIONS = {
    "queued": {"running", "cancelled", "interrupted"},
    "running": {"completed", "failed", "cancelled", "interrupted", "awaiting_review"},
    "interrupted": {"running", "cancelled"},
    "failed": {"running", "cancelled"},
    "cancelled": {"running"},
    "awaiting_review": {"running", "cancelled"},
    "completed": set(),
}


def now():
    return datetime.now(timezone.utc).isoformat()


def _prune_history(folder, keep=3):
    """Text-only safety snapshots; keep the newest few so reruns never accumulate."""
    snapshots = sorted((p for p in folder.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in snapshots[keep:]:
        shutil.rmtree(old, ignore_errors=True)


class Repository:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, source_url TEXT, local_source TEXT, mode TEXT NOT NULL,
                config_json TEXT NOT NULL, status TEXT NOT NULL, stage TEXT NOT NULL,
                progress REAL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                error_code TEXT, error_message TEXT, workspace_path TEXT NOT NULL, output_path TEXT);
            CREATE TABLE IF NOT EXISTS artifacts (
                job_id TEXT NOT NULL REFERENCES jobs(id), stage TEXT NOT NULL,
                path TEXT NOT NULL, input_hash TEXT NOT NULL, config_hash TEXT NOT NULL,
                content_hash TEXT NOT NULL, PRIMARY KEY(job_id, stage));
            CREATE TABLE IF NOT EXISTS archived_jobs (
                job_id TEXT PRIMARY KEY REFERENCES jobs(id));
            CREATE TABLE IF NOT EXISTS task_names (
                job_id TEXT PRIMARY KEY REFERENCES jobs(id), name TEXT NOT NULL);
            PRAGMA user_version=1;
        """)

    def close(self):
        self.db.close()

    def recover(self, *, include_queued=True):
        with self.db:
            states = "('queued','running')" if include_queued else "('running')"
            self.db.execute(f"UPDATE jobs SET status='interrupted', updated_at=? WHERE status IN {states}", (now(),))

    def create(self, job_id, source_url, local_source, config, workspace):
        with self.db:
            self.db.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (job_id, source_url, local_source, config.get("mode", "download"), json.dumps(config),
                             "queued", "queued", None, now(), now(), None, None, str(workspace), None))

    def get(self, job_id):
        row = self.db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise StudioError("job_not_found", "Không tìm thấy công việc.")
        return dict(row)

    def list(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM jobs ORDER BY created_at DESC")]

    def archived_ids(self):
        return {r[0] for r in self.db.execute("SELECT job_id FROM archived_jobs")}

    def task_names(self):
        return dict(self.db.execute("SELECT job_id, name FROM task_names"))

    def rename(self, job_id, name):
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 180:
            raise StudioError("invalid_name", "Tên task cần từ 1 đến 180 ký tự.")
        with self.db:
            self.get(job_id)
            self.db.execute("INSERT OR REPLACE INTO task_names VALUES (?,?)", (job_id, name.strip()))

    def archive(self, job_id, archived=True):
        with self.db:
            if self.get(job_id)["status"] in ("queued", "running"):
                raise StudioError("job_busy", "Tạm dừng công việc trước khi lưu trữ.")
            if archived:
                self.db.execute("INSERT OR IGNORE INTO archived_jobs VALUES (?)", (job_id,))
            else:
                self.db.execute("DELETE FROM archived_jobs WHERE job_id=?", (job_id,))

    def _revoke_downstream(self, job_id):
        self.db.execute(f"DELETE FROM artifacts WHERE job_id=? AND stage IN {DOWNSTREAM_STAGES}", (job_id,))

    def _relink_source(self, job_id, old_digest, config):
        from core.pipeline import config_hash
        self.db.execute("UPDATE artifacts SET config_hash=? WHERE job_id=? AND stage='source' AND config_hash=?", (config_hash(config), job_id, old_digest))

    def prepare_translation(self, job_id, translation, transcript_hash, *, restart=False):
        from core.pipeline import config_hash
        with self.db:
            job = self.get(job_id)
            if job["mode"] not in (("transcribe", "translate") if restart else ("transcribe",)) or job["status"] not in ("completed", "awaiting_review", "failed", "cancelled", "interrupted"):
                raise StudioError("review_state", "Chỉ chuyển sang dịch khi task nhận diện đã dừng và có lời thoại hợp lệ.")
            config = json.loads(job["config_json"])
            old_digest = config_hash(config)
            if config.get("rerecognize") and config.get("recognition_generation"):
                translation = {**translation, "request_generation": config["recognition_generation"]}
            if restart:
                from core.media import check_space
                from utils.config import Limits
                directory = Path(job["workspace_path"])
                history = directory / "translation-history" / uuid.uuid4().hex
                files = [directory / name for name in ("transcript.json", "translation.json", "translation.partial.json") if (directory / name).is_file()]
                check_space(directory, Limits(**config["limits"]), sum(p.stat().st_size for p in files))
                artifact = self.artifact(job_id, "translation")
                if artifact and (not Path(artifact["path"]).is_file() or sha256(Path(artifact["path"])) != artifact["content_hash"]):
                    raise StudioError("checkpoint_changed", "Bản dịch cũ đã thay đổi; lưu lại trước khi dịch lại.")
                history.mkdir(parents=True)
                for path in files: shutil.copyfile(path, history / path.name)
                atomic_json(history / "snapshot.json", {"job": job, "artifacts": [dict(r) for r in self.db.execute("SELECT * FROM artifacts WHERE job_id=?", (job_id,))]})
                _prune_history(history.parent)
                config["translation_backup"] = str(history)
                translation = {**translation, "request_generation": uuid.uuid4().hex}
            for key in ("next_action", "tts_remix_only", "transcript_parent_job", "rerecognize", "automatic"): config.pop(key, None)
            config.update(mode="translate", translation=translation, cloud_consent=True, translation_only=True, transcript_hash=transcript_hash)
            self.db.execute("UPDATE jobs SET mode='translate', config_json=?, status='queued', stage='queued', progress=NULL, error_code=NULL, error_message=NULL, updated_at=? WHERE id=?", (json.dumps(config), now(), job_id))
            self._relink_source(job_id, old_digest, config)
            self._revoke_downstream(job_id)
            self.db.execute("DELETE FROM archived_jobs WHERE job_id=?", (job_id,))

    def prepare_recognition(self, job_id, stt, separate_vocals=False):
        from core.media import check_space
        from core.pipeline import config_hash
        from utils.config import Limits
        with self.db:
            job = self.get(job_id)
            if job["status"] not in ("completed", "awaiting_review", "failed", "cancelled", "interrupted") or not self.artifact(job_id, "source"):
                raise StudioError("stt_state", "Cần video đã tải/nhập và task đã dừng trước khi nhận diện.")
            config = json.loads(job["config_json"])
            previous, rerecognize = config_hash(config), job["mode"] != "download"
            if rerecognize:
                history = Path(job["workspace_path"]) / "recognition-history" / uuid.uuid4().hex
                history.mkdir(parents=True)
                artifacts = [dict(row) for row in self.db.execute("SELECT * FROM artifacts WHERE job_id=?", (job_id,))]
                selected = [a for a in artifacts if a["stage"] in ("transcript", "translation", "narration_srt") and Path(a["path"]).is_file()]
                check_space(history, Limits(**config["limits"]), sum(Path(a["path"]).stat().st_size for a in selected))
                for a in selected:
                    p = Path(a["path"])
                    if sha256(p) != a["content_hash"]:
                        raise StudioError("checkpoint_changed", "Kết quả cũ đã đổi; cần lưu lại trước khi nhận diện lại.")
                    shutil.copyfile(p, history / (a["stage"] + p.suffix))
                atomic_json(history / "snapshot.json", {"job": job, "artifacts": artifacts})
                _prune_history(history.parent)
                config["recognition_backup"] = str(history)
            for key in ("next_action", "translation_only", "transcript_parent_job", "transcript_hash", "tts_remix_only", "automatic"): config.pop(key, None)
            config.update(mode="transcribe", stt=stt, separate_vocals=separate_vocals, rerecognize=rerecognize, recognition_generation=uuid.uuid4().hex)
            self.db.execute("UPDATE jobs SET mode='transcribe', config_json=?, status='queued', stage='queued', progress=NULL, error_code=NULL, error_message=NULL, updated_at=? WHERE id=?", (json.dumps(config), now(), job_id))
            self._relink_source(job_id, previous, config)

    def set_stt_model(self, job_id, model):
        from core.pipeline import config_hash
        with self.db:
            config = json.loads(self.get(job_id)["config_json"])
            previous = config_hash(config)
            config["stt"] = {**config.get("stt", {}), "model": model}
            self.db.execute("UPDATE jobs SET config_json=? WHERE id=?", (json.dumps(config), job_id))
            self._relink_source(job_id, previous, config)

    def update(self, job_id, status=None, **fields):
        allowed = {"stage", "progress", "error_code", "error_message", "output_path"}
        if not fields.keys() <= allowed:
            raise ValueError("Unknown job fields")
        with self.db:
            old = self.get(job_id)["status"]
            if status and status != old:
                if status not in TRANSITIONS[old]:
                    raise StudioError("invalid_transition", f"Chuyển trạng thái không hợp lệ: {old} → {status}")
                fields["status"] = status
            fields["updated_at"] = now()
            query = ", ".join(f"{k}=?" for k in fields)
            self.db.execute(f"UPDATE jobs SET {query} WHERE id=?", (*fields.values(), job_id))

    def artifact(self, job_id, stage):
        row = self.db.execute("SELECT * FROM artifacts WHERE job_id=? AND stage=?", (job_id, stage)).fetchone()
        return dict(row) if row else None

    def change_translation_model(self, job_id, provider, model):
        if provider not in ("gemini", "openai") or not isinstance(model, str) or not model.strip() or len(model) > 160:
            raise StudioError("invalid_model", "Provider/model không hợp lệ.")
        with self.db:
            job = self.get(job_id)
            config = json.loads(job["config_json"])
            if job["mode"] != "translate" or job["status"] not in ("failed", "cancelled", "interrupted"):
                raise StudioError("model_change_state", "Chỉ đổi model cho job dịch đã dừng/lỗi/gián đoạn.")
            if config.get("translation", {}).get("provider") != provider:
                raise StudioError("provider_mismatch", "Chọn cùng provider với job trước khi đổi model. Đổi provider cần tạo job mới và xác nhận gửi dữ liệu.")
            config["translation"]["model"] = model.strip()
            self.db.execute("UPDATE jobs SET config_json=?, updated_at=? WHERE id=?", (json.dumps(config), now(), job_id))
            self._revoke_downstream(job_id)

    def use_translation_service(self, job_id, service):
        from core.pipeline import config_hash
        from storage.translation_settings import validate_service
        service = validate_service(service)
        with self.db:
            job = self.get(job_id)
            config = json.loads(job["config_json"])
            if job["mode"] != "translate" or job["status"] in ("running", "completed", "awaiting_review"): return config
            if config.get("next_action") in ("tts", "region_subtitles", "import_narration"): return config
            translation = config.setdefault("translation", {})
            if all(translation.get(k) == v for k, v in service.items()): return config
            old_digest = config_hash(config); translation.update(service)
            self.db.execute("UPDATE jobs SET config_json=?, updated_at=? WHERE id=?", (json.dumps(config), now(), job_id))
            self._relink_source(job_id, old_digest, config); self._revoke_downstream(job_id)
            return config

    def change_translation_limits(self, job_id, values):
        ranges = {"batch_size": (1, 50), "max_words": (1, 4000), "max_chars": (16, 16000), "max_output_tokens": (512, 32768)}
        if set(values) != set(ranges) or any(type(values[k]) is not int or not low <= values[k] <= high for k, (low, high) in ranges.items()):
            raise StudioError("invalid_batch", "Giới hạn dịch không hợp lệ.")
        with self.db:
            job = self.get(job_id)
            if job["mode"] != "translate" or job["status"] not in ("failed", "cancelled", "interrupted"):
                raise StudioError("job_busy", "Chỉ áp dụng giới hạn mới cho job dịch đã dừng/lỗi/gián đoạn.")
            config = json.loads(job["config_json"]); translation = config["translation"]
            previous = {k: v for k, v in translation.items() if k != "_legacy_configs"}
            translation["_legacy_configs"] = [previous] + translation.get("_legacy_configs", [])[:3]
            translation.update(values)
            self.db.execute("UPDATE jobs SET config_json=?, updated_at=? WHERE id=?", (json.dumps(config), now(), job_id))
            self._revoke_downstream(job_id)

    def save_artifact(self, job_id, stage, path, input_hash, config_hash, content_hash):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO artifacts VALUES (?,?,?,?,?,?)",
                            (job_id, stage, str(path), input_hash, config_hash, content_hash))
