import os
import subprocess


def build_mp4_from_frames(work_dir: str, output_path: str):
    """
    Takes frame_001.png .. frame_00N.png in work_dir, applies smooth motion interpolation
    (minterpolate) from 1.5 FPS keyframes up to 24 FPS, and outputs an H.264 MP4.
    """
    input_pattern = os.path.join(work_dir, "frame_%03d.png")

    cmd = [
        "ffmpeg",
        "-y",
        "-framerate", "1.5",
        "-i", input_pattern,
        "-vf", "minterpolate=fps=24:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1,format=yuv420p",
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "20",
        "-movflags", "+faststart",
        output_path,
    ]

    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"FFmpeg compilation failed: {result.stderr[-400:]}")
