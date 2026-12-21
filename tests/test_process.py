import sys
import threading
import time
import pytest

from workers.process import run_process
from utils.common import CancellationToken, StudioError


def test_cancel_blocked_subprocess():
    token = CancellationToken()
    timer = threading.Timer(0.3, token.cancel)
    timer.start()
    try:
        with pytest.raises(StudioError) as error:
            run_process([sys.executable, "-c", "import time; time.sleep(30)"], token)
        assert error.value.code == "cancelled"
    finally:
        timer.cancel()


def test_subprocess_timeout():
    with pytest.raises(StudioError) as error:
        run_process([sys.executable, "-c", "import time; time.sleep(30)"], CancellationToken(), timeout=0.2)
    assert error.value.code == "timeout"


def test_cancel_kills_descendant(tmp_path):
    marker = tmp_path / "orphan.txt"
    child = "import time; from pathlib import Path; time.sleep(2); Path(" + repr(str(marker)) + ").write_text('orphan')"
    parent = "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c'," + repr(child) + "]); time.sleep(30)"
    token = CancellationToken()
    timer = threading.Timer(0.5, token.cancel)
    timer.start()
    try:
        with pytest.raises(StudioError) as error:
            run_process([sys.executable, "-c", parent], token)
        assert error.value.code == "cancelled"
        time.sleep(2)
        assert not marker.exists(), "descendant survived cancellation"
    finally:
        timer.cancel()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object")
def test_process_that_already_finished_is_not_an_isolation_error():
    import subprocess
    from workers.process import WindowsJob
    process = subprocess.Popen([sys.executable, "-c", ""])
    process.wait()
    WindowsJob(process).close()
