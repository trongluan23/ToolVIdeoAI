"""Speech-group sidechain: bridge short pauses without changing voice audio."""
import array
import math
import sys
import wave

from utils.common import StudioError

WINDOW_MS = 20
MERGE_GAP_MS = 1500
PRE_MS = 80
HOLD_MS = 150
FADE_MS = 500
CONTROL_RATE = 1000


def build_control(voice, destination, token):
    """Stream PCM analysis and a small control-only WAV; no AI or transcript timing."""
    import numpy as np
    levels = []
    with wave.open(str(voice), "rb") as stream:
        rate, channels, width, frames = stream.getframerate(), stream.getnchannels(), stream.getsampwidth(), stream.getnframes()
        if width != 2 or channels not in (1, 2):
            raise StudioError("mix_format", "Giọng để trộn cần PCM 16 bit mono/stereo.")
        chunk = max(1, round(rate*WINDOW_MS/1000))
        per_window = chunk * channels
        while data := stream.readframes(chunk * 500):
            token.check()
            values = np.frombuffer(data, dtype="<i2").astype(np.float64)
            for start in range(0, values.size, per_window):
                # Odd stride samples both channels of a stereo input.
                sampled = values[start:start+per_window:3]
                levels.append(math.sqrt(float(np.dot(sampled, sampled))/max(1, sampled.size))/32768)
    peak_rms = max(levels, default=0)
    threshold = max(.0005, peak_rms*.045)
    groups = []
    for i, level in enumerate(levels):
        if i % 500 == 0:
            token.check()
        if level < threshold:
            continue
        start, end = i*WINDOW_MS, min((i+1)*WINDOW_MS, frames*1000/rate)
        if groups and start-groups[-1][1] <= MERGE_GAP_MS:
            groups[-1][1] = end
        else:
            groups.append([start,end])
    # Fixed level within each group prevents syllables/pauses pumping the bed.
    control_level = min(.95, max(.04, peak_rms*math.sqrt(2)))
    total = math.ceil(frames*CONTROL_RATE/rate)
    group_index = 0
    try:
        with wave.open(str(destination), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(CONTROL_RATE)
            for offset in range(0,total,CONTROL_RATE):
                token.check()
                samples = array.array("h")
                for sample in range(offset,min(offset+CONTROL_RATE,total)):
                    at = sample*1000/CONTROL_RATE
                    while group_index < len(groups) and at > groups[group_index][1]+HOLD_MS+FADE_MS:
                        group_index += 1
                    gain = 0
                    if group_index < len(groups):
                        start,end = groups[group_index]
                        if start-PRE_MS <= at < start:
                            gain = (at-start+PRE_MS)/PRE_MS
                        elif start <= at <= end+HOLD_MS:
                            gain = 1
                        elif end+HOLD_MS < at <= end+HOLD_MS+FADE_MS:
                            gain = 1-(at-end-HOLD_MS)/FADE_MS
                    samples.append(round(32767*control_level*gain))
                if sys.byteorder != "little":
                    samples.byteswap()
                output.writeframes(samples.tobytes())
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return {"method":"speech-groups-v1", "merge_gap_ms":MERGE_GAP_MS, "pre_ms":PRE_MS,
            "hold_ms":HOLD_MS, "fade_ms":FADE_MS, "groups":len(groups), "control_level":control_level,
            "detection_threshold":threshold}
