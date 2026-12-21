"""Print the end of a log as GitHub error annotations (chunks of 40 lines), so failures are readable via the public API.

GitHub keeps at most 10 error annotations per step, so keep the total small.
"""
import sys

limit = int(sys.argv[3]) if len(sys.argv) > 3 else 200
lines = open(sys.argv[1], encoding="utf-8", errors="replace").read().splitlines()[-limit:]
for start in range(0, len(lines), 40):
    body = "\n".join(line[:300] for line in lines[start:start + 40]).replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    print(f"::error title={sys.argv[2]} {start // 40 + 1}::{body}")
