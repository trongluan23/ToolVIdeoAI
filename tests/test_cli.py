import json
import subprocess
import sys


def test_cli_rights_required(tmp_path):
    result = subprocess.run([sys.executable, "main.py", "--workspace", str(tmp_path / "state"),
                             "download", "https://youtu.be/a"], capture_output=True)
    assert result.returncode == 1
    assert b"rights_required" in result.stderr
    assert not (tmp_path / "state").exists()


def test_cli_import_and_jobs(media, tmp_path):
    command = [sys.executable, "main.py", "--workspace", str(tmp_path / "state")]
    result = subprocess.run([*command, "import", str(media), "--confirm-rights", "--output", str(tmp_path / "out")], capture_output=True)
    assert result.returncode == 0, result.stderr
    output = json.loads(result.stdout)
    assert output["job_id"]
    result = subprocess.run([*command, "jobs"], capture_output=True)
    jobs = json.loads(result.stdout)
    assert jobs[0]["status"] == "completed"


def test_ai33_cli_requires_explicit_cloud_consent(tmp_path):
    result = subprocess.run([sys.executable, "main.py", "--workspace", str(tmp_path / "state"),
                             "narrate", "0" * 32, "--confirm-rights", "--voice-id", "vbee:fixture"], capture_output=True)
    assert result.returncode == 1
    assert b"tts_consent" in result.stderr


def test_vieneu_cli_needs_no_cloud_consent(tmp_path):
    # Unknown job: passes the consent/voice checks (local service) and fails only on the missing task.
    result = subprocess.run([sys.executable, "main.py", "--workspace", str(tmp_path / "state"), "narrate", "0" * 32,
                             "--confirm-rights", "--provider", "vieneu", "--voice-id", "Mai Anh"], capture_output=True)
    assert result.returncode == 1
    assert b"tts_consent" not in result.stderr and b"tts_voice" not in result.stderr
