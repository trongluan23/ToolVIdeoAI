"""Console worker of the packaged app: behaves like `python -m <module>` for a fixed allowlist."""
import multiprocessing
import runpy
import sys

from utils.runtime import WORKER_MODULES


def main():
    if len(sys.argv) < 3 or sys.argv[1] != "-m" or sys.argv[2] not in WORKER_MODULES:
        print("AIVideoStudioWorker -m <module> [args]", file=sys.stderr)
        return 2
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    module = sys.argv[2]
    sys.argv = [module, *sys.argv[3:]]
    runpy.run_module(module, run_name="__main__", alter_sys=True)
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
