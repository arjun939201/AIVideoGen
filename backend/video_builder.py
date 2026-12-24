import os
import glob
import subprocess

def build_mp4_from_frames(work_dir: str, output_path: str):
    frame_files = sorted(glob.glob(os.path.join(work_dir, "frame_*.png")))
    if not frame_files:
        raise RuntimeError("No generated frames found to compile.")

    input_pattern = os.path.join(work_dir, "frame_%03d.png")

    cmd = [
        "ffmpeg",
        "-y",
        "-framerate", "24",
        "-i", input_pattern,
        "-vf", "format=yuv420p",
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "23",
        "-threads", "1",
        "-movflags", "+faststart",
        output_path,
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0 or not os.path.exists(output_path):
        raise RuntimeError(f"FFmpeg compilation failed: {result.stderr[-500:]}")
