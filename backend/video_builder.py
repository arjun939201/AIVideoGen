import json
import os
import shutil
import subprocess
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

ALLOWED_XFADE_TRANSITIONS = (
    "fade",
    "smoothleft",
    "smoothright",
    "wipeleft",
    "wiperight",
    "dissolve",
    "fadeblack",
    "circleopen",
)

ASPECT_RATIO_DIMENSIONS: Dict[str, Tuple[int, int]] = {
    "16:9": (832, 480),
    "9:16": (480, 832),
    "1:1": (640, 640),
}


def get_target_dimensions(aspect_ratio: str) -> Tuple[int, int]:
    cleaned = (aspect_ratio or "16:9").strip()
    return ASPECT_RATIO_DIMENSIONS.get(cleaned, ASPECT_RATIO_DIMENSIONS["16:9"])


def normalize_xfade_transition(transition: str) -> str:
    cleaned = (transition or "").strip().lower()
    return cleaned if cleaned in ALLOWED_XFADE_TRANSITIONS else "fade"


def stream_frames_to_mp4(
    frame_bytes_iter: Iterable[bytes],
    width: int,
    height: int,
    fps: int,
    output_path: str,
):
    cmd = [
        "ffmpeg", "-y", "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{width}x{height}", "-pix_fmt", "rgb24", "-r", str(fps),
        "-i", "-", "-an", "-c:v", "libx264", "-preset", "ultrafast",
        "-tune", "animation", "-crf", "22", "-pix_fmt", "yuv420p",
        "-threads", "1", "-movflags", "+faststart", output_path,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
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


def probe_video_info(clip_path: str) -> Dict[str, object]:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration:stream=codec_type,width,height",
        "-of", "json", clip_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {clip_path}: {proc.stderr[-300:]}")
    data = json.loads(proc.stdout or "{}")
    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    try:
        duration = max(0.0, float(fmt.get("duration") or 0.0))
    except (TypeError, ValueError):
        duration = 0.0
    width = 0
    height = 0
    has_audio = False
    for stream in streams:
        ctype = stream.get("codec_type")
        if ctype == "video" and width == 0:
            width = int(stream.get("width") or 0)
            height = int(stream.get("height") or 0)
        elif ctype == "audio":
            has_audio = True
    return {"duration": duration, "width": width, "height": height, "has_audio": has_audio}


def _probe_video_duration(clip_path: str) -> float:
    return float(probe_video_info(clip_path)["duration"])


def extract_last_frame(clip_path: str, output_image_path: str) -> bool:
    cmd = [
        "ffmpeg", "-y", "-sseof", "-0.2", "-i", clip_path,
        "-frames:v", "1", "-q:v", "2", "-threads", "1", output_image_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return proc.returncode == 0 and os.path.exists(output_image_path) and os.path.getsize(output_image_path) > 1000


def normalize_video_clip(
    input_path: str,
    output_path: str,
    target_w: int = 832,
    target_h: int = 480,
    fps: int = 24,
    preserve_audio: bool = True,
) -> Dict[str, object]:
    info = probe_video_info(input_path)
    has_audio = bool(info["has_audio"]) and preserve_audio
    vf = (
        f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
        f"crop={target_w}:{target_h},setsar=1,fps={fps},format=yuv420p"
    )
    cmd = [
        "ffmpeg", "-y", "-i", input_path, "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
        "-pix_fmt", "yuv420p", "-threads", "1", "-movflags", "+faststart",
    ]
    if has_audio:
        cmd.extend(["-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2"])
    else:
        cmd.append("-an")
    cmd.append(output_path)
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not os.path.exists(output_path):
        raise RuntimeError(f"FFmpeg video normalization failed: {proc.stderr[-500:]}")
    return probe_video_info(output_path)


def _xfade_pair(
    first_path: str,
    second_path: str,
    output_path: str,
    first_duration: float,
    transition: str,
    transition_duration: float,
    fps: int,
    include_audio: bool = False,
):
    offset = max(0.05, first_duration - transition_duration)
    filter_parts = [
        f"[0:v]fps={fps},setsar=1,format=yuv420p,settb=AVTB[v0]",
        f"[1:v]fps={fps},setsar=1,format=yuv420p,settb=AVTB[v1]",
        f"[v0][v1]xfade=transition={transition}:duration={transition_duration:.3f}:offset={offset:.3f}[outv]",
    ]
    if include_audio:
        filter_parts.append(f"[0:a][1:a]acrossfade=d={transition_duration:.3f}:c1=tri:c2=tri[outa]")
    cmd = [
        "ffmpeg", "-y", "-i", first_path, "-i", second_path,
        "-filter_complex", ";".join(filter_parts), "-map", "[outv]",
    ]
    if include_audio:
        cmd.extend(["-map", "[outa]", "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2"])
    else:
        cmd.append("-an")
    cmd.extend([
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
        "-pix_fmt", "yuv420p", "-threads", "1",
        "-max_muxing_queue_size", "256", "-movflags", "+faststart", output_path,
    ])
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not os.path.exists(output_path):
        raise RuntimeError(f"FFmpeg xfade join failed: {proc.stderr[-500:]}")


def join_clips_with_xfade(
    clip_paths: Sequence[str],
    output_path: str,
    transition: str = "fade",
    transition_duration: float = 0.5,
    clip_durations: Optional[Sequence[float]] = None,
    transitions: Optional[Sequence[str]] = None,
    fps: int = 24,
) -> float:
    if not clip_paths:
        raise ValueError("clip_paths must contain at least one MP4 clip.")
    infos = [probe_video_info(p) for p in clip_paths]
    durations: List[float] = (
        [float(d) for d in clip_durations]
        if clip_durations and len(clip_durations) == len(clip_paths)
        else [float(info["duration"]) for info in infos]
    )
    if len(clip_paths) == 1:
        if os.path.abspath(clip_paths[0]) != os.path.abspath(output_path):
            shutil.copyfile(clip_paths[0], output_path)
        return durations[0]

    min_duration = max(0.5, min(durations))
    safe_td = max(0.15, min(float(transition_duration), min_duration * 0.4))
    fallback_transition = normalize_xfade_transition(transition)
    all_have_audio = all(bool(info["has_audio"]) for info in infos)
    work_dir = os.path.dirname(os.path.abspath(output_path))
    current_path = clip_paths[0]
    current_duration = durations[0]
    intermediate_files: List[str] = []

    try:
        for idx in range(1, len(clip_paths)):
            next_path = clip_paths[idx]
            next_duration = durations[idx]
            is_final = idx == len(clip_paths) - 1
            step_output = output_path if is_final else os.path.join(work_dir, f"_xfade_step_{idx}.mp4")
            boundary_transition = (
                normalize_xfade_transition(transitions[idx - 1])
                if transitions and (idx - 1) < len(transitions)
                else fallback_transition
            )
            _xfade_pair(current_path, next_path, step_output, current_duration, boundary_transition, safe_td, fps, all_have_audio)
            if current_path in intermediate_files and os.path.exists(current_path):
                try:
                    os.remove(current_path)
                except OSError:
                    pass
            if not is_final:
                intermediate_files.append(step_output)
            current_path = step_output
            current_duration = max(0.05, current_duration + next_duration - safe_td)
        return current_duration
    finally:
        for tmp_path in intermediate_files:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass