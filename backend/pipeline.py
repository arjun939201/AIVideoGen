import os
import gc
import re
import json
import time
import random
import shutil
import logging
import urllib.parse
import requests
from PIL import Image
from groq import Groq
from supabase import Client

from animation_engine import (
    FrameComposer,
    build_depth_layers,
    build_deformed_mesh,
    choreograph_scene_transitions,
)
from video_builder import (
    ALLOWED_XFADE_TRANSITIONS,
    join_clips_with_xfade,
    normalize_xfade_transition,
    stream_frames_to_mp4,
)

logger = logging.getLogger("frameflow.pipeline")

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
POLLINATIONS_API_KEY = os.getenv("POLLINATIONS_API_KEY", "").strip()

VALID_OBJECT_MOTIONS = (
    "organic_sway",
    "subject_float",
    "water_ripple",
    "character_breathe",
    "parallax_drift",
)
VALID_ATMOSPHERE_EFFECTS = (
    "fireflies",
    "bubbles",
    "rain",
    "embers",
    "petals",
    "snow",
    "focus_pull",
    "bloom_fade",
    "light_leak",
    "iris_reveal",
)
OUT_W = 768
OUT_H = 512
VIDEO_FPS = 24
XFADE_DURATION_SECONDS = 0.5

groq_client = Groq(api_key=GROQ_API_KEY)


def _pick_valid(value: str, allowlist: tuple, fallback: str) -> str:
    cleaned = (value or "").strip().lower()
    return cleaned if cleaned in allowlist else fallback


def update_job(supabase: Client, job_id: str, **fields):
    supabase.table("video_jobs").update(fields).eq("id", job_id).execute()


def direct_master_scene(user_prompt: str, style: str, motion_type: str, transition_effect: str) -> dict:
    allowed_motions = ", ".join(f"'{m}'" for m in VALID_OBJECT_MOTIONS)
    allowed_effects = ", ".join(f"'{e}'" for e in VALID_ATMOSPHERE_EFFECTS)
    system_instruction = (
        "You are an expert 2.5D animation director. Enhance the user's idea into ONE rich visual prompt "
        "with a clear central subject and environmental elements (plants, water, hair, light, particles) "
        "that can animate smoothly across multi-plane depth layers. Choose the best object motion and "
        "atmosphere/transition effect if set to 'auto'. "
        "Return ONLY valid JSON with keys: "
        "'master_prompt' (detailed visual description), "
        f"'object_motion' (one of: {allowed_motions}), "
        f"'transition_effect' (one of: {allowed_effects}), and "
        "'frame_notes' (list of 3 short strings describing how the subject, camera, & atmosphere animate across frames)."
    )

    response = groq_client.chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=[
            {"role": "system", "content": system_instruction},
            {
                "role": "user",
                "content": (
                    f"Scene: {user_prompt}\nStyle: {style}\n"
                    f"Preferred Object Motion: {motion_type}\nPreferred Effect: {transition_effect}"
                ),
            },
        ],
        response_format={"type": "json_object"},
        temperature=0.4,
    )

    parsed = json.loads(response.choices[0].message.content)
    chosen_motion = (
        _pick_valid(parsed.get("object_motion"), VALID_OBJECT_MOTIONS, "organic_sway")
        if motion_type == "auto"
        else _pick_valid(motion_type, VALID_OBJECT_MOTIONS, "organic_sway")
    )
    chosen_effect = (
        _pick_valid(parsed.get("transition_effect"), VALID_ATMOSPHERE_EFFECTS, "fireflies")
        if transition_effect == "auto"
        else _pick_valid(transition_effect, VALID_ATMOSPHERE_EFFECTS, "fireflies")
    )

    return {
        "master_prompt": parsed.get("master_prompt", f"{style}, {user_prompt}, centered subject, vibrant lighting"),
        "object_motion": chosen_motion,
        "transition_effect": chosen_effect,
        "frame_notes": parsed.get("frame_notes", [
            f"0.0s: {chosen_effect} entry & multi-plane depth lock",
            f"1.2s: Independent {chosen_motion} parallax & rim-light drift",
            "2.5s: Temporal shutter settle & seamless cadence",
        ]),
    }


def direct_story_scenes(
    user_prompt: str,
    style: str,
    scene_count: int,
    motion_type: str = "auto",
    transition_effect: str = "auto",
    scene_transition: str = "auto",
) -> dict:
    """Splits a user story into 2-3 cohesive scenes sharing a visual bible."""
    count = max(2, min(3, int(scene_count)))
    allowed_xfades = ", ".join(f"'{t}'" for t in ALLOWED_XFADE_TRANSITIONS)
    allowed_motions = ", ".join(f"'{m}'" for m in VALID_OBJECT_MOTIONS)
    allowed_effects = ", ".join(f"'{e}'" for e in VALID_ATMOSPHERE_EFFECTS)

    system_instruction = (
        f"You are an expert 2.5D animated storyboard director. Break the user's story into EXACTLY {count} "
        "consecutive, visually cohesive scenes (Beginning, Escalation/Journey, Climax/Resolution). "
        "Every scene prompt MUST include the exact same art style, main character appearance, and color palette "
        "so consecutive shots feel like one continuous animated film. Keep a single clear central subject per scene "
        "with environmental elements (plants, water, hair, light, particles) suitable for smooth 2.5D parallax. "
        "Return ONLY valid JSON with keys: "
        "'visual_bible' (short 1-sentence shared character, palette, and lighting anchor), "
        f"'scene_transition' (one of: {allowed_xfades}), and "
        f"'scenes' (list of EXACTLY {count} objects, each with keys: "
        "'title' (2-4 words), "
        "'master_prompt' (rich standalone image prompt incorporating visual_bible), "
        f"'object_motion' (one of: {allowed_motions}), "
        f"'transition_effect' (one of: {allowed_effects}), "
        "'beat_note' (1 short sentence describing the story beat & motion))."
    )

    response = groq_client.chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=[
            {"role": "system", "content": system_instruction},
            {
                "role": "user",
                "content": (
                    f"Story: {user_prompt}\n"
                    f"Style: {style}\n"
                    f"Number of Scenes: {count}\n"
                    f"Preferred Object Motion: {motion_type}\n"
                    f"Preferred Atmosphere Effect: {transition_effect}\n"
                    f"Preferred Scene Transition: {scene_transition}"
                ),
            },
        ],
        response_format={"type": "json_object"},
        temperature=0.45,
    )

    parsed = json.loads(response.choices[0].message.content)
    visual_bible = str(parsed.get("visual_bible") or f"{style} palette, cohesive central hero").strip()

    raw_scenes = parsed.get("scenes") if isinstance(parsed.get("scenes"), list) else []
    fallback_beats = ["Opening shot", "Mid-story turn", "Closing resolution"]
    scenes = []

    for idx in range(count):
        raw = raw_scenes[idx] if idx < len(raw_scenes) and isinstance(raw_scenes[idx], dict) else {}
        s_motion = (
            _pick_valid(
                raw.get("object_motion"),
                VALID_OBJECT_MOTIONS,
                VALID_OBJECT_MOTIONS[idx % len(VALID_OBJECT_MOTIONS)],
            )
            if motion_type == "auto"
            else _pick_valid(motion_type, VALID_OBJECT_MOTIONS, "organic_sway")
        )
        s_effect = (
            _pick_valid(
                raw.get("transition_effect"),
                VALID_ATMOSPHERE_EFFECTS,
                VALID_ATMOSPHERE_EFFECTS[idx % len(VALID_ATMOSPHERE_EFFECTS)],
            )
            if transition_effect == "auto"
            else _pick_valid(transition_effect, VALID_ATMOSPHERE_EFFECTS, "fireflies")
        )
        title = str(raw.get("title") or fallback_beats[idx]).strip()
        prompt_text = str(raw.get("master_prompt") or "").strip()
        if not prompt_text:
            prompt_text = f"{style}, {visual_bible}, {fallback_beats[idx]}: {user_prompt}, centered subject, vibrant lighting"
        elif visual_bible.lower()[:24] not in prompt_text.lower():
            prompt_text = f"{prompt_text}. Consistent style: {visual_bible}"

        beat_note = str(raw.get("beat_note") or f"{title} with {s_motion} & {s_effect}").strip()

        scenes.append({
            "index": idx,
            "title": title,
            "master_prompt": prompt_text,
            "object_motion": s_motion,
            "transition_effect": s_effect,
            "beat_note": beat_note,
        })

    # Per-boundary FFmpeg xfade choreography (respects user choice or matches scene energy when 'auto')
    effective_preference = (
        "auto"
        if scene_transition == "auto"
        else normalize_xfade_transition(scene_transition)
    )
    boundary_transitions = choreograph_scene_transitions(
        scenes=scenes,
        preferred_transition=effective_preference,
        allowed_transitions=ALLOWED_XFADE_TRANSITIONS,
    )
    if scene_transition == "auto" and parsed.get("scene_transition") in ALLOWED_XFADE_TRANSITIONS and not boundary_transitions:
        primary_xfade = parsed["scene_transition"]
    else:
        primary_xfade = boundary_transitions[0] if boundary_transitions else "fade"

    frame_notes = [
        f"{s['title']} — {s['beat_note']} [{s['object_motion'].replace('_', ' ')} • {s['transition_effect'].replace('_', ' ')}]"
        for s in scenes
    ]

    return {
        "visual_bible": visual_bible,
        "scene_transition": primary_xfade,
        "boundary_transitions": boundary_transitions,
        "scenes": scenes,
        "frame_notes": frame_notes,
    }


def generate_master_image(prompt: str, seed: int, output_path: str, retries: int = 10):
    encoded_prompt = urllib.parse.quote(prompt, safe="")
    headers = {}
    if POLLINATIONS_API_KEY:
        headers["Authorization"] = f"Bearer {POLLINATIONS_API_KEY}"

    for attempt in range(retries):
        model_name = "turbo" if attempt < 6 else "flux"
        url = urllib.parse.urlunparse((
            "https",
            "image.pollinations.ai",
            "/prompt/" + encoded_prompt,
            "",
            f"width=896&height=600&seed={seed}&model={model_name}&nologo=true",
            "",
        ))

        try:
            resp = requests.get(url, headers=headers, timeout=45)
            if resp.status_code == 200 and resp.content:
                with open(output_path, "wb") as f:
                    f.write(resp.content)
                return

            if resp.status_code in (402, 429):
                match = re.search(r"Retry after (\d+)s", resp.text)
                wait_seconds = int(match.group(1)) + 2 if match else 46
                time.sleep(wait_seconds)
                continue

            if attempt == retries - 1:
                raise RuntimeError(f"Image API error ({resp.status_code}): {resp.text[:200]}")
            time.sleep(2)

        except Exception as exc:
            if attempt == retries - 1:
                raise RuntimeError(f"Image API error: {str(exc)}")
            time.sleep(2)


def create_subject_layer(base_img: Image.Image) -> Image.Image:
    """Backward-compatible helper returning the saliency-feathered hero RGBA layer."""
    return build_depth_layers(base_img).fg_hero


def generate_raw_frame_stream(
    master_path: str,
    motion_type: str,
    transition_effect: str,
    total_frames: int = 60,
    out_w: int = OUT_W,
    out_h: int = OUT_H,
    is_multi_scene: bool = False,
    seed: int = 42,
):
    """Yields raw RGB24 bytes using the multi-plane FrameComposer 2.5D engine."""
    composer = FrameComposer(out_w=out_w, out_h=out_h)
    yield from composer.stream_rgb24(
        master_path=master_path,
        motion_type=motion_type,
        transition_effect=transition_effect,
        total_frames=total_frames,
        is_multi_scene=is_multi_scene,
        seed=seed,
    )
    if composer.last_telemetry:
        t = composer.last_telemetry
        logger.info(
            "Rendered %d frames in %.2fs (%.1f ms/frame) | motion=%s effect=%s transitions=%s",
            t.frames_rendered,
            t.total_seconds,
            t.avg_ms_per_frame,
            t.motion_type,
            t.effect_name,
            t.transitions_applied,
        )


def _render_single_25d_clip(
    master_prompt: str,
    seed: int,
    master_path: str,
    clip_path: str,
    object_motion: str,
    transition_effect: str,
    total_video_frames: int,
    is_multi_scene: bool = False,
):
    """Generates one master image, streams 2.5D animated RGB24 frames to MP4, then frees memory."""
    generate_master_image(master_prompt, seed=seed, output_path=master_path)
    try:
        frame_stream = generate_raw_frame_stream(
            master_path=master_path,
            motion_type=object_motion,
            transition_effect=transition_effect,
            total_frames=total_video_frames,
            out_w=OUT_W,
            out_h=OUT_H,
            is_multi_scene=is_multi_scene,
            seed=seed,
        )
        stream_frames_to_mp4(
            frame_bytes_iter=frame_stream,
            width=OUT_W,
            height=OUT_H,
            fps=VIDEO_FPS,
            output_path=clip_path,
        )
    finally:
        if os.path.exists(master_path):
            try:
                os.remove(master_path)
            except OSError:
                pass
        gc.collect()


def run_video_generation_pipeline(
    job_id: str,
    prompt: str,
    style: str,
    num_frames: int,
    motion_type: str = "auto",
    transition_effect: str = "auto",
    scene_count: int = 1,
    scene_transition: str = "fade",
    supabase: Client = None,
):
    work_dir = os.path.join("/tmp", f"job_{job_id}")
    os.makedirs(work_dir, exist_ok=True)
    safe_scene_count = max(1, min(3, int(scene_count or 1)))
    total_video_frames = num_frames * 15
    output_mp4 = os.path.join(work_dir, "output.mp4")

    try:
        if safe_scene_count == 1:
            update_job(
                supabase,
                job_id,
                status="processing",
                progress=20,
                status_message="Directing multi-plane camera, depth & transitions...",
            )
            direction = direct_master_scene(prompt, style, motion_type, transition_effect)
            update_job(
                supabase,
                job_id,
                progress=35,
                frame_prompts=direction["frame_notes"],
                status_message=f"Rendering master scene ({direction['object_motion']} + {direction['transition_effect']})...",
            )

            fixed_seed = random.randint(10000, 9999999)
            master_path = os.path.join(work_dir, "master.png")
            update_job(
                supabase,
                job_id,
                progress=55,
                status_message=f"Compositing {total_video_frames} zero-flicker 2.5D frames...",
            )
            _render_single_25d_clip(
                master_prompt=direction["master_prompt"],
                seed=fixed_seed,
                master_path=master_path,
                clip_path=output_mp4,
                object_motion=direction["object_motion"],
                transition_effect=direction["transition_effect"],
                total_video_frames=total_video_frames,
                is_multi_scene=False,
            )
        else:
            update_job(
                supabase,
                job_id,
                status="processing",
                progress=12,
                status_message=f"Directing {safe_scene_count}-scene storyboard & visual bible...",
            )
            story = direct_story_scenes(
                user_prompt=prompt,
                style=style,
                scene_count=safe_scene_count,
                motion_type=motion_type,
                transition_effect=transition_effect,
                scene_transition=scene_transition,
            )
            cut_label = " → ".join(story["boundary_transitions"]) or story["scene_transition"]
            update_job(
                supabase,
                job_id,
                progress=20,
                frame_prompts=story["frame_notes"],
                status_message=f"Storyboard ready ({cut_label}). Rendering {safe_scene_count} scenes...",
            )

            base_seed = random.randint(10000, 9999999)
            clip_paths = []
            clip_durations = []
            scene_duration = total_video_frames / float(VIDEO_FPS)
            progress_span = 62.0 / safe_scene_count

            for idx, scene in enumerate(story["scenes"]):
                scene_num = idx + 1
                render_pct = int(20 + idx * progress_span + progress_span * 0.35)
                update_job(
                    supabase,
                    job_id,
                    progress=render_pct,
                    status_message=(
                        f"Scene {scene_num}/{safe_scene_count} ({scene['title']}): "
                        f"compositing {total_video_frames} multi-plane 2.5D frames..."
                    ),
                )

                master_path = os.path.join(work_dir, f"scene_{idx}_master.png")
                clip_path = os.path.join(work_dir, f"scene_{idx}.mp4")

                _render_single_25d_clip(
                    master_prompt=scene["master_prompt"],
                    seed=base_seed + idx * 1013,
                    master_path=master_path,
                    clip_path=clip_path,
                    object_motion=scene["object_motion"],
                    transition_effect=scene["transition_effect"],
                    total_video_frames=total_video_frames,
                    is_multi_scene=True,
                )
                clip_paths.append(clip_path)
                clip_durations.append(scene_duration)

            update_job(
                supabase,
                job_id,
                progress=85,
                status_message=f"Choreographing {safe_scene_count} scenes via FFmpeg xfade ({cut_label})...",
            )
            join_clips_with_xfade(
                clip_paths=clip_paths,
                output_path=output_mp4,
                transition=story["scene_transition"],
                transition_duration=XFADE_DURATION_SECONDS,
                clip_durations=clip_durations,
                transitions=story["boundary_transitions"],
                fps=VIDEO_FPS,
            )

            for clip_path in clip_paths:
                if os.path.exists(clip_path):
                    try:
                        os.remove(clip_path)
                    except OSError:
                        pass
            gc.collect()

        update_job(
            supabase,
            job_id,
            progress=92,
            status_message="Publishing to cloud storage...",
        )
        storage_path = f"{job_id}/animation.mp4"
        with open(output_mp4, "rb") as video_file:
            supabase.storage.from_("videos").upload(
                path=storage_path,
                file=video_file,
                file_options={"content-type": "video/mp4"},
            )

        public_url = supabase.storage.from_("videos").get_public_url(storage_path)

        update_job(
            supabase,
            job_id,
            status="completed",
            progress=100,
            status_message=(
                f"{safe_scene_count}-scene story ready!"
                if safe_scene_count > 1
                else "Animation ready!"
            ),
            video_url=public_url,
        )

    except Exception as exc:
        update_job(
            supabase,
            job_id,
            status="failed",
            status_message="Generation failed.",
            error_message=str(exc),
        )
    finally:
        if os.path.exists(work_dir):
            shutil.rmtree(work_dir, ignore_errors=True)
