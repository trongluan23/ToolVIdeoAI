"""Cancellable subprocesses. No user-controlled shell command strings."""
import os
import signal
import subprocess
import time

from utils.common import StudioError


class WindowsJob:
    """Kill-on-close Windows Job Object also terminates FFmpeg descendants."""
    def __init__(self, process):
        import ctypes
        from ctypes import wintypes
        class Basic(ctypes.Structure):
            _fields_ = [("ProcessTime", ctypes.c_int64), ("JobTime", ctypes.c_int64),
                        ("Flags", wintypes.DWORD), ("MinWorking", ctypes.c_size_t),
                        ("MaxWorking", ctypes.c_size_t), ("ActiveProcesses", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("Priority", wintypes.DWORD),
                        ("Scheduling", wintypes.DWORD)]
        class IO(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in ("ReadOps", "WriteOps", "OtherOps", "ReadBytes", "WriteBytes", "OtherBytes")]
        class Extended(ctypes.Structure):
            _fields_ = [("Basic", Basic), ("IO", IO), ("ProcessMemory", ctypes.c_size_t),
                        ("JobMemory", ctypes.c_size_t), ("PeakProcess", ctypes.c_size_t), ("PeakJob", ctypes.c_size_t)]
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.api.CreateJobObjectW.restype = wintypes.HANDLE
        self.api.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        self.api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = self.api.CreateJobObjectW(None, None)
        settings = Extended()
        settings.Basic.Flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.handle or not self.api.SetInformationJobObject(self.handle, 9, ctypes.byref(settings), ctypes.sizeof(settings)):
            self.close()
            raise StudioError("process_isolation", "Không tạo được Windows Job Object để quản lý subprocess.")
        if not self.api.AssignProcessToJobObject(self.handle, int(process._handle)):
            self.close()
            if process.poll() is not None:
                return  # It finished before it could be assigned; nothing is left to contain.
            raise StudioError("process_isolation", "Không cô lập được subprocess trong Windows Job Object.")

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None


def stop_tree(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait(timeout=15)


def run_process(args, token, *, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.PIPE, activity=None, env=None, cwd=None):
    kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
    if env is not None:
        kwargs["env"] = env
    if cwd is not None:
        kwargs["cwd"] = str(cwd)
    token.check()
    try:
        process = subprocess.Popen(args, stdout=stdout, stderr=stderr, **kwargs)
    except FileNotFoundError:
        raise StudioError("missing_dependency", f"Không tìm thấy chương trình: {args[0]}") from None
    job = None
    try:
        if os.name == "nt":
            job = WindowsJob(process)
    except Exception:
        process.kill()
        process.wait(timeout=5)
        raise
    started = time.monotonic()
    try:
        while True:
            token.check()
            try:
                out, err = process.communicate(timeout=0.1)
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() - (activity() if activity else started) > timeout:
                    raise StudioError("timeout", "Công đoạn vượt thời gian cho phép.")
        if process.returncode:
            # Avoid dumping network URLs, cookies or credentials from external errors.
            raise StudioError("process_failed", f"{os.path.basename(str(args[0]))} thất bại (mã {process.returncode}).")
        return out, err
    finally:
        if job:
            job.close()
            process.wait(timeout=5)
        elif process.poll() is None:
            stop_tree(process)
