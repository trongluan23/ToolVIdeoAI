import subprocess

from core.media import probe
from utils.common import CancellationToken


def test_real_yt_dlp_merger_stream_copy(media, tmp_path):
    import yt_dlp
    from yt_dlp.postprocessor.ffmpeg import FFmpegMergerPP
    video, audio, output = tmp_path / "v.mp4", tmp_path / "a.m4a", tmp_path / "merged.mkv"
    for mapping, path in (("0:v:0", video), ("0:a:0", audio)):
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(media), "-map", mapping, "-c", "copy", str(path)], check=True, timeout=30)
    with yt_dlp.YoutubeDL({"quiet": True, "postprocessor_args": {"Merger+ffmpeg_i": ["-protocol_whitelist", "file,pipe"]}}) as ydl:
        pp = FFmpegMergerPP(ydl)
        pp.run({"filepath": str(output), "ext": "mkv", "__files_to_merge": [str(video), str(audio)],
                "requested_formats": [{"filepath": str(video), "vcodec": "avc1", "acodec": "none", "protocol": "https"},
                                      {"filepath": str(audio), "vcodec": "none", "acodec": "aac", "protocol": "https"}]})
    data = probe(output, CancellationToken())
    streams = {s["codec_type"]: s for s in data["streams"]}
    assert (streams["video"]["width"], streams["video"]["height"], streams["video"]["r_frame_rate"]) == (160, 90, "24/1")
    assert streams["audio"]["codec_name"] == "aac"
    # Compare encoded packet bytes, so a silent video transcode would be detected.
    def packet_hashes(path):
        raw = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_packets", "-show_data_hash", "sha256", "-show_entries", "packet=data_hash", "-of", "csv=p=0", str(path)], capture_output=True, check=True, timeout=20).stdout
        return raw.splitlines()
    assert packet_hashes(media) == packet_hashes(output)
