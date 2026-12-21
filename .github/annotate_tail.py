"""Print the end of a log as GitHub error annotations (chunks of 40 lines), so failures are readable via the public API."""
import sys

lines = open(sys.argv[1], encoding="utf-8", errors="replace").read().splitlines()[-200:]
for start in range(0, len(lines), 40):
    body = "\n".join(lines[start:start + 40]).replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    print(f"::error title={sys.argv[2]} {start // 40 + 1}::{body}")
