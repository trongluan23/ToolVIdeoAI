import pytest

from utils.common import StudioError, atomic_json


def test_recovery_and_transitions(job_factory, tmp_path):
    repo, workspaces, job = job_factory(tmp_path / "dummy.mp4")
    repo.update(job, "running", stage="download")
    repo.recover()
    assert repo.get(job)["status"] == "interrupted"
    repo.update(job, "running")
    repo.update(job, "completed", progress=1)
    with pytest.raises(StudioError):
        repo.update(job, "running")


def test_workspace_ownership(job_factory, tmp_path):
    _, workspaces, job = job_factory(tmp_path / "dummy.mp4")
    assert workspaces.owned(job).name == job
    with pytest.raises(StudioError):
        workspaces.owned("../escape")
    (workspaces.owned(job) / ".owner").write_text("wrong")
    with pytest.raises(StudioError):
        workspaces.owned(job)


def test_workspace_lock(job_factory, tmp_path):
    _, workspaces, _ = job_factory(tmp_path / "dummy.mp4")
    with workspaces.lock():
        with pytest.raises(StudioError) as error:
            with workspaces.lock():
                pass
    assert error.value.code == "workspace_busy"
    with workspaces.lock():
        pass


def test_atomic_failure_preserves_previous(tmp_path):
    target = tmp_path / "data.json"
    atomic_json(target, {"a": 1})
    with pytest.raises(TypeError):
        atomic_json(target, {"a": object()})
    assert '"a": 1' in target.read_text()
    assert not list(tmp_path.glob("*.tmp"))
