from app.cli import main

if __name__ == "__main__":
    import sys
    if len(sys.argv) == 1:
        sys.argv.append("gui")
    raise SystemExit(main())
