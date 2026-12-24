import os
import shutil
import subprocess
from typing import Iterable, List, Optional, Sequence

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


def normalize_xfade_transition(transition: str) -> str:
    """Validates an FFmpeg xfade transition name against the safe allowlist."""
    cleaned = (transition or "").strip().lower()
    return cleaned if cleaned in ALLOWED_XFADE_TRANSITIONS else "fade"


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


def _probe_video_duration(clip_path: str) -> float:
    """Returns clip duration in seconds using ffprobe."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        clip_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {clip_path}: {proc.stderr[-300:]}")
    try:
        return max(0.0, float(proc.stdout.strip()))
    except ValueError as exc:
        raise RuntimeError(f"Invalid duration from ffprobe: {proc.stdout!r}") from exc


def _xfade_pair(
    first_path: str,
    second_path: str,
    output_path: str,
    first_duration: float,
    transition: str,
    transition_duration: float,
    fps: int,
):
    """Joins exactly two clips with FFmpeg xfade using 1 thread and ultrafast preset for low RAM."""
    safe_transition = normalize_xfade_transition(transition)
    offset = max(0.05, first_duration - transition_duration)

    filter_graph = (
        f"[0:v]fps={fps},format=yuv420p,settb=AVTB[v0];"
        f"[1:v]fps={fps},format=yuv420p,settb=AVTB[v1];"
        f"[v0][v1]xfade=transition={safe_transition}:duration={transition_duration:.3f}:offset={offset:.3f},"
        f"format=yuv420p[outv]"
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-threads", "1",
        "-i", first_path,
        "-i", second_path,
        "-filter_complex", filter_graph,
        "-map", "[outv]",
        "-an",
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-tune", "animation",
        "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-threads", "1",
        "-max_muxing_queue_size", "256",
        "-movflags", "+faststart",
        output_path,
    ]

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
    """
    Sequentially merges 1-3 MP4 clips pairwise via FFmpeg xfade transitions.

    Pairwise merging guarantees at most 2 active decoders in memory at once,
    keeping peak RSS comfortably under Render's 512 MB limit.
    Supports either one shared `transition` or per-boundary `transitions`.
    Returns the final video duration in seconds.
    """
    if not clip_paths:
        raise ValueError("clip_paths must contain at least one MP4 clip.")

    durations: List[float] = (
        [float(d) for d in clip_durations]
        if clip_durations and len(clip_durations) == len(clip_paths)
        else [_probe_video_duration(p) for p in clip_paths]
    )

    if len(clip_paths) == 1:
        if os.path.abspath(clip_paths[0]) != os.path.abspath(output_path):
            shutil.copyfile(clip_paths[0], output_path)
        return durations[0]

    min_duration = min(durations)
    safe_td = max(0.15, min(float(transition_duration), min_duration * 0.45))
    fallback_transition = normalize_xfade_transition(transition)

    work_dir = os.path.dirname(os.path.abspath(output_path))
    current_path = clip_paths[0]
    current_duration = durations[0]
    intermediate_files: List[str] = []

    try:
        for idx in range(1, len(clip_paths)):
            next_path = clip_paths[idx]
            next_duration = durations[idx]
            is_final = idx == len(clip_paths) - 1
            step_output = (
                output_path
                if is_final
                else os.path.join(work_dir, f"_xfade_step_{idx}.mp4")
            )
            boundary_transition = (
                normalize_xfade_transition(transitions[idx - 1])
                if transitions and (idx - 1) < len(transitions)
                else fallback_transition
            )

            _xfade_pair(
                first_path=current_path,
                second_path=next_path,
                output_path=step_output,
                first_duration=current_duration,
                transition=boundary_transition,
                transition_duration=safe_td,
                fps=fps,
            )

            # Free completed intermediate merged file immediately to keep /tmp minimal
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

