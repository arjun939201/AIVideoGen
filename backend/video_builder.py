import os
import glob
import subprocess
from PIL import Image


def build_mp4_from_frames(work_dir: str, output_path: str):
    frame_files = sorted(glob.glob(os.path.join(work_dir, "frame_*.png")))
    if not frame_files:
        raise RuntimeError("No generated keyframes found to compile.")

    # Normalize all frames to uniform RGB PNGs with even dimensions (768x512)
    clean_dir = os.path.join(work_dir, "clean_frames")
    os.makedirs(clean_dir, exist_ok=True)

    for idx, fpath in enumerate(frame_files, start=1):
        with Image.open(fpath) as img:
            rgb_img = img.convert("RGB").resize((768, 512), Image.Resampling.LANCZOS)
            rgb_img.save(os.path.join(clean_dir, f"frame_{idx:03d}.png"), format="PNG")

    input_pattern = os.path.join(clean_dir, "frame_%03d.png")

    # Smooth 24 FPS video with gentle cross-dissolve blending (low RAM, Render Free Tier safe)
    cmd = [
        "ffmpeg",
        "-y",
        "-framerate", "1.2",
        "-i", input_pattern,
        "-vf", "fps=24,format=yuv420p",
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "23",
        "-movflags", "+faststart",
        output_path,
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0 or not os.path.exists(output_path):
        raise RuntimeError(f"FFmpeg compilation failed: {result.stderr[-500:]}")
