import os
import subprocess
from typing import Iterable

def stream_frames_to_mp4(
    frame_bytes_iter: Iterable[bytes],
    width: int,
    height: int,
    fps: int,
    output_path: str,
):
    """Pipes raw RGB24 frames directly into FFmpeg stdin with zero intermediate PNG disk writes."""
    cmd = [
        "ffmpeg",
        "-y",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-s", f"{width}x{height}",
        "-pix_fmt", "rgb24",
        "-r", str(fps),
        "-i", "-",
        "-an",
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-tune", "animation",
        "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-threads", "1",
        "-movflags", "+faststart",
        output_path,
    ]

    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    try:
        for raw_frame in frame_bytes_iter:
            proc.stdin.write(raw_frame)
        proc.stdin.close()
    except BrokenPipeError:
        pass

    stderr_output = proc.stderr.read().decode("utf-8", errors="ignore")
    proc.wait()

    if proc.returncode != 0 or not os.path.exists(output_path):
        raise RuntimeError(f"FFmpeg pipe encoding failed: {stderr_output[-500:]}")
