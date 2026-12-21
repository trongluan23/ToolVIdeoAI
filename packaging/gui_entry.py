"""Windowed entry point of the packaged app."""
import multiprocessing
import sys


def main():
    from app.desktop import main as desktop_main
    from utils.runtime import default_workspace
    import argparse
    from pathlib import Path
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, default=default_workspace())
    args, _ = parser.parse_known_args()
    return desktop_main(args.workspace)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
