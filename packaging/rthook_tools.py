# Bundled ffmpeg/ffprobe take precedence over whatever the machine has in PATH.
import os
import sys

os.environ["PATH"] = os.path.join(sys._MEIPASS, "bin") + os.pathsep + os.environ.get("PATH", "")
