import gc
import json
import logging
import os
import random
import re
import shutil
import time
import urllib.parse
from typing import Dict, List, Optional, Tuple

import requests
from groq import Groq
from PIL import Image
from supabase import Client

from animation_engine import FrameComposer, build_depth_layers, choreograph_scene_transitions
from video_builder import (
    ALLOWED_XFADE_TRANSITIONS,
    extract_last_frame,
    get_target_dimensions,
    join_clips_with_xfade,
    normalize_video_clip,
    normalize_xfade_transition,
    stream_frames_to_mp4,
)
from video_engine import generate_real_video_clip

logger = logging.getLogger("frameflow.pipeline")

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip() or "openai/gpt-oss-120b"
POLLINATIONS_API_KEY = os.getenv("POLLINATIONS_API_KEY", "").strip()

VALID_ENGINES = ("ai_video", "parallax_25d")
VALID_CAMERA_DIRECTIONS = (
    "auto", "tracking_shot", "dolly_in", "orbit", "aerial_pan", "handheld_action", "static_drama",
)
CAMERA_DIRECTION_HINTS: Dict[str, str] = {
    "tracking_shot": "smooth lateral tracking shot following the moving subject",
    "dolly_in": "slow cinematic dolly-in toward the subject with natural depth shift",
    "orbit": "sweeping 180-degree orbital camera arc around the subject",
    "aerial_pan": "gliding aerial drone shot sweeping across the environment",
    "handheld_action": "dynamic handheld camera motion matching the scene energy",
    "static_drama": "locked cinematic tripod framing with vivid subject & environmental motion",
}
VALID_OBJECT_MOTIONS = ("organic_sway", "subject_float", "water_ripple", "character_breathe", "parallax_drift")
VALID_ATMOSPHERE_EFFECTS = (
    "fireflies", "bubbles", "rain", "embers", "petals", "snow",
    "focus_pull", "bloom_fade", "light_leak", "iris_reveal",
)
OUT_W, OUT_H, VIDEO_FPS, XFADE_DURATION_SECONDS = 768, 512, 24, 0.5
_groq_client: Optional[Groq] = Groq(api_key=GROQ_API_KEY) if GROQ_API_KEY else None


def _pick_valid(value: str, allowlist: tuple, fallback: str) -> str:
    cleaned = (value or "").strip().lower()
    return cleaned if cleaned in allowlist else fallback


def update_job(supabase: Client, job_id: str, **fields):
    supabase.table("video_jobs").update(fields).eq("id", job_id).execute()


def _groq_json_completion(system_instruction: str, user_content: str, temperature: float = 0.4) -> dict:
    if _groq_client is None:
        raise RuntimeError("GROQ_API_KEY is not configured.")
    models_to_try = [GROQ_MODEL] + (["llama-3.3-70b-versatile"] if GROQ_MODEL != "llama-3.3-70b-versatile" else [])
    last_exc: Optional[Exception] = None
    for model_name in models_to_try:
        try:
            response = _groq_client.chat.completions.create(
                model=model_name,
                messages=[{"role": "system", "content": system_instruction}, {"role": "user", "content": user_content}],
                response_format={"type": "json_object"},
                temperature=temperature,
            )
            return json.loads(response.choices[0].message.content)
        except Exception as exc:
            last_exc = exc
            logger.warning("Groq model %s failed: %s", model_name, exc)
    raise last_exc or RuntimeError("Groq completion failed.")


def direct_ai_video_scene(user_prompt: str, style: str, camera_direction: str = "auto", duration_seconds: int = 5) -> dict:
    safe_cam = _pick_valid(camera_direction, VALID_CAMERA_DIRECTIONS, "auto")
    cam_hint = CAMERA_DIRECTION_HINTS.get(safe_cam, "natural cinematic camera movement")
    system_instruction = (
        "You are an expert AI video generation prompt director (for Wan, Veo, Seedance, and LTX-Video). "
        "Transform the user's idea into ONE vivid, motion-rich video generation prompt with concrete action verbs, "
        "subject movement, secondary physics (hair, cloth, water, smoke, light), and smooth camera motion. "
        "Return ONLY valid JSON with keys: 'video_prompt' (<=90 words), 'camera_move' (2-5 words), "
        "and 'beat_notes' (list of 3 short strings: Start, Middle, End)."
    )
    try:
        parsed = _groq_json_completion(
            system_instruction,
            f"Idea: {user_prompt}\nVisual Style: {style}\nCamera: {cam_hint if safe_cam != 'auto' else 'best cinematic move'}\nDuration: {duration_seconds}s",
            0.45,
        )
        vp = str(parsed.get("video_prompt") or "").strip()
        if not vp:
            raise ValueError("Empty video_prompt")
        cm = str(parsed.get("camera_move") or cam_hint).strip()
        notes = parsed.get("beat_notes")
        if not isinstance(notes, list) or not notes:
            notes = [f"0.0s: Establishing shot", f"{duration_seconds / 2:.1f}s: {cm}", f"{duration_seconds:.1f}s: Settle"]
        return {"video_prompt": vp, "camera_move": cm, "beat_notes": [str(n) for n in notes[:3]]}
    except Exception as exc:
        logger.warning("Using direct video prompt fallback: %s", exc)
        return {
            "video_prompt": f"{style} animated video, fluid natural motion, {user_prompt}, active subject movement, dynamic physics, volumetric lighting, {cam_hint}, crisp temporal consistency",
            "camera_move": cam_hint,
            "beat_notes": ["0.0s: Opening motion & camera lock", f"{duration_seconds / 2:.1f}s: Continuous animated action", f"{duration_seconds:.1f}s: Smooth follow-through"],
        }


def direct_ai_video_story(user_prompt: str, style: str, scene_count: int, camera_direction: str = "auto", scene_transition: str = "auto", duration_seconds: int = 5) -> dict:
    count = max(2, min(3, int(scene_count)))
    safe_cam = _pick_valid(camera_direction, VALID_CAMERA_DIRECTIONS, "auto")
    cam_hint = CAMERA_DIRECTION_HINTS.get(safe_cam, "cinematic camera movement")
    allowed_xfades = ", ".join(f"'{t}'" for t in ALLOWED_XFADE_TRANSITIONS)
    system_instruction = (
        f"You are an AI film director writing a {count}-shot animated video storyboard for Wan/Veo/Seedance/LTX-Video. "
        f"Break the story into EXACTLY {count} consecutive shots repeating the exact same art style, hero design, and palette from 'visual_bible', "
        "with real-time character action and camera movement. Return ONLY valid JSON with keys: 'visual_bible' (1 sentence), "
        f"'scene_transition' (one of: {allowed_xfades}), and 'scenes' (list of {count} objects with 'title', 'video_prompt' <=85 words, 'camera_move', 'beat_note')."
    )
    try:
        parsed = _groq_json_completion(
            system_instruction,
            f"Story: {user_prompt}\nStyle: {style}\nShots: {count}\nDuration/shot: {duration_seconds}s\nCamera: {cam_hint if safe_cam != 'auto' else 'varied cinematic'}\nTransition: {scene_transition}",
            0.45,
        )
        visual_bible = str(parsed.get("visual_bible") or f"{style}, consistent protagonist and palette").strip()
        raw_scenes = parsed.get("scenes") if isinstance(parsed.get("scenes"), list) else []
    except Exception as exc:
        logger.warning("Using deterministic storyboard fallback: %s", exc)
        visual_bible = f"{style} animated film, consistent protagonist, lighting, and palette"
        raw_scenes = []

    titles = ["Opening Shot", "Journey Escalates", "Final Resolution"]
    actions = ["moves forward as the scene comes alive", "races through shifting light and dynamic motion", "reaches the climactic focal point"]
    scenes: List[dict] = []
    for idx in range(count):
        raw = raw_scenes[idx] if idx < len(raw_scenes) and isinstance(raw_scenes[idx], dict) else {}
        title = str(raw.get("title") or titles[idx]).strip()
        vp = str(raw.get("video_prompt") or "").strip()
        if not vp:
            vp = f"{visual_bible}. Shot {idx + 1} ({title}): {user_prompt}. Subject {actions[idx]}, smooth {cam_hint}, fluid motion."
        elif visual_bible.lower()[:20] not in vp.lower():
            vp = f"{vp} Style continuity: {visual_bible}"
        cm = str(raw.get("camera_move") or cam_hint).strip()
        bn = str(raw.get("beat_note") or f"{title}: fluid action with {cm}").strip()
        scenes.append({
            "index": idx, "title": title, "video_prompt": vp, "camera_move": cm, "beat_note": bn,
            "object_motion": VALID_OBJECT_MOTIONS[idx % len(VALID_OBJECT_MOTIONS)],
            "transition_effect": VALID_ATMOSPHERE_EFFECTS[idx % len(VALID_ATMOSPHERE_EFFECTS)],
        })
    pref = "auto" if scene_transition == "auto" else normalize_xfade_transition(scene_transition)
    boundary = choreograph_scene_transitions(scenes, pref, ALLOWED_XFADE_TRANSITIONS)
    return {
        "visual_bible": visual_bible,
        "scene_transition": boundary[0] if boundary else "fade",
        "boundary_transitions": boundary,
        "scenes": scenes,
        "frame_notes": [f"{s['title']} \u2014 {s['beat_note']} [{s['camera_move']}]" for s in scenes],
    }


def _upload_temp_frame(supabase: Client, job_id: str, local_path: str, idx: int) -> Tuple[Optional[str], Optional[str]]:
    key = f"{job_id}/_continuity_{idx}.jpg"
    try:
        with open(local_path, "rb") as f:
            supabase.storage.from_("videos").upload(path=key, file=f, file_options={"content-type": "image/jpeg"})
        return key, supabase.storage.from_("videos").get_public_url(key)
    except Exception:
        return None, None


def _cleanup_temp_storage(supabase: Client, keys: List[str]) -> None:
    if keys:
        try:
            supabase.storage.from_("videos").remove(keys)
        except Exception:
            pass


def direct_master_scene(user_prompt: str, style: str, motion_type: str, transition_effect: str) -> dict:
    am = ", ".join(f"'{m}'" for m in VALID_OBJECT_MOTIONS)
    ae = ", ".join(f"'{e}'" for e in VALID_ATMOSPHERE_EFFECTS)
    parsed = _groq_json_completion(
        f"You are a 2.5D animation director. Return ONLY valid JSON with keys: 'master_prompt', 'object_motion' ({am}), 'transition_effect' ({ae}), 'frame_notes' (3 short strings).",
        f"Scene: {user_prompt}\nStyle: {style}\nMotion: {motion_type}\nEffect: {transition_effect}",
        0.4,
    )
    m = _pick_valid(parsed.get("object_motion"), VALID_OBJECT_MOTIONS, "organic_sway") if motion_type == "auto" else _pick_valid(motion_type, VALID_OBJECT_MOTIONS, "organic_sway")
    e = _pick_valid(parsed.get("transition_effect"), VALID_ATMOSPHERE_EFFECTS, "fireflies") if transition_effect == "auto" else _pick_valid(transition_effect, VALID_ATMOSPHERE_EFFECTS, "fireflies")
    return {
        "master_prompt": parsed.get("master_prompt", f"{style}, {user_prompt}, centered subject, vibrant lighting"),
        "object_motion": m, "transition_effect": e,
        "frame_notes": parsed.get("frame_notes", [f"0.0s: {e} entry", f"1.2s: {m} parallax", "2.5s: settle"]),
    }


def direct_story_scenes(user_prompt: str, style: str, scene_count: int, motion_type: str = "auto", transition_effect: str = "auto", scene_transition: str = "auto") -> dict:
    count = max(2, min(3, int(scene_count)))
    ax = ", ".join(f"'{t}'" for t in ALLOWED_XFADE_TRANSITIONS)
    am = ", ".join(f"'{m}'" for m in VALID_OBJECT_MOTIONS)
    ae = ", ".join(f"'{e}'" for e in VALID_ATMOSPHERE_EFFECTS)
    parsed = _groq_json_completion(
        f"You are a 2.5D storyboard director. Break the story into EXACTLY {count} cohesive scenes. Return ONLY JSON with 'visual_bible', 'scene_transition' ({ax}), 'scenes' (list of {count}: 'title', 'master_prompt', 'object_motion' ({am}), 'transition_effect' ({ae}), 'beat_note').",
        f"Story: {user_prompt}\nStyle: {style}\nScenes: {count}\nMotion: {motion_type}\nEffect: {transition_effect}\nTransition: {scene_transition}",
        0.45,
    )
    vb = str(parsed.get("visual_bible") or f"{style} palette, cohesive central hero").strip()
    raw_scenes = parsed.get("scenes") if isinstance(parsed.get("scenes"), list) else []
    beats = ["Opening shot", "Mid-story turn", "Closing resolution"]
    scenes = []
    for idx in range(count):
        raw = raw_scenes[idx] if idx < len(raw_scenes) and isinstance(raw_scenes[idx], dict) else {}
        sm = _pick_valid(raw.get("object_motion"), VALID_OBJECT_MOTIONS, VALID_OBJECT_MOTIONS[idx % len(VALID_OBJECT_MOTIONS)]) if motion_type == "auto" else _pick_valid(motion_type, VALID_OBJECT_MOTIONS, "organic_sway")
        se = _pick_valid(raw.get("transition_effect"), VALID_ATMOSPHERE_EFFECTS, VALID_ATMOSPHERE_EFFECTS[idx % len(VALID_ATMOSPHERE_EFFECTS)]) if transition_effect == "auto" else _pick_valid(transition_effect, VALID_ATMOSPHERE_EFFECTS, "fireflies")
        title = str(raw.get("title") or beats[idx]).strip()
        pt = str(raw.get("master_prompt") or f"{style}, {vb}, {beats[idx]}: {user_prompt}").strip()
        bn = str(raw.get("beat_note") or f"{title} with {sm} & {se}").strip()
        scenes.append({"index": idx, "title": title, "master_prompt": pt, "object_motion": sm, "transition_effect": se, "beat_note": bn})
    pref = "auto" if scene_transition == "auto" else normalize_xfade_transition(scene_transition)
    boundary = choreograph_scene_transitions(scenes, pref, ALLOWED_XFADE_TRANSITIONS)
    return {
        "visual_bible": vb, "scene_transition": boundary[0] if boundary else "fade",
        "boundary_transitions": boundary, "scenes": scenes,
        "frame_notes": [f"{s['title']} \u2014 {s['beat_note']} [{s['object_motion'].replace('_', ' ')} \u2022 {s['transition_effect'].replace('_', ' ')}]" for s in scenes],
    }


def generate_master_image(prompt: str, seed: int, output_path: str, retries: int = 10):
    encoded = urllib.parse.quote(prompt, safe="")
    headers = {"Authorization": f"Bearer {POLLINATIONS_API_KEY}"} if POLLINATIONS_API_KEY else {}
    for attempt in range(retries):
        model = "turbo" if attempt < 6 else "flux"
        url = f"https://image.pollinations.ai/prompt/{encoded}?width=896&height=600&seed={seed}&model={model}&nologo=true"
        try:
            resp = requests.get(url, headers=headers, timeout=45)
            if resp.status_code == 200 and resp.content:
                with open(output_path, "wb") as f:
                    f.write(resp.content)
                return
            if resp.status_code in (402, 429):
                m = re.search(r"Retry after (\d+)s", resp.text)
                time.sleep(int(m.group(1)) + 2 if m else 46)
                continue
            if attempt == retries - 1:
                raise RuntimeError(f"Image API error ({resp.status_code}): {resp.text[:200]}")
            time.sleep(2)
        except Exception as exc:
            if attempt == retries - 1:
                raise RuntimeError(f"Image API error: {exc}")
            time.sleep(2)


def create_subject_layer(base_img: Image.Image) -> Image.Image:
    return build_depth_layers(base_img).fg_hero


def generate_raw_frame_stream(master_path: str, motion_type: str, transition_effect: str, total_frames: int = 60, out_w: int = OUT_W, out_h: int = OUT_H, is_multi_scene: bool = False, seed: int = 42):
    composer = FrameComposer(out_w=out_w, out_h=out_h)
    yield from composer.stream_rgb24(master_path, motion_type, transition_effect, total_frames, is_multi_scene, seed)


def _render_single_25d_clip(master_prompt: str, seed: int, master_path: str, clip_path: str, object_motion: str, transition_effect: str, total_video_frames: int, is_multi_scene: bool = False):
    generate_master_image(master_prompt, seed, master_path)
    try:
        stream_frames_to_mp4(generate_raw_frame_stream(master_path, object_motion, transition_effect, total_video_frames, OUT_W, OUT_H, is_multi_scene, seed), OUT_W, OUT_H, VIDEO_FPS, clip_path)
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
    engine: str = "ai_video",
    video_provider: str = "auto",
    video_model: Optional[str] = None,
    duration_seconds: int = 5,
    aspect_ratio: str = "16:9",
    camera_direction: str = "auto",
    use_continuity: bool = False,
    supabase: Client = None,
):
    work_dir = os.path.join("/tmp", f"job_{job_id}")
    os.makedirs(work_dir, exist_ok=True)
    safe_engine = _pick_valid(engine, VALID_ENGINES, "ai_video")
    safe_scene_count = max(1, min(3, int(scene_count or 1)))
    safe_duration = max(3, min(10, int(duration_seconds or 5)))
    target_w, target_h = get_target_dimensions(aspect_ratio)
    output_mp4 = os.path.join(work_dir, "output.mp4")
    temp_keys: List[str] = []

    try:
        if safe_engine == "ai_video":
            if safe_scene_count == 1:
                update_job(supabase, job_id, status="processing", progress=15, status_message="Directing real AI video prompt & camera motion...")
                direction = direct_ai_video_scene(prompt, style, camera_direction, safe_duration)
                update_job(supabase, job_id, progress=28, frame_prompts=direction["beat_notes"], status_message="Contacting AI video diffusion model...")
                raw_clip = os.path.join(work_dir, "raw.mp4")
                gen_meta = generate_real_video_clip(
                    prompt=direction["video_prompt"], output_path=raw_clip, provider=video_provider, model=video_model,
                    duration_seconds=safe_duration, aspect_ratio=aspect_ratio, seed=random.randint(10000, 9999999),
                    status_callback=lambda msg: update_job(supabase, job_id, progress=50, status_message=msg),
                )
                update_job(supabase, job_id, progress=80, status_message=f"Finalizing H.264 video ({gen_meta['provider']} / {gen_meta['model']})...")
                normalize_video_clip(raw_clip, output_mp4, target_w, target_h, VIDEO_FPS, preserve_audio=True)
                if os.path.exists(raw_clip):
                    os.remove(raw_clip)
                gc.collect()
                final_status_msg = f"Real AI video ready ({gen_meta['provider']}: {gen_meta['model']})"
            else:
                update_job(supabase, job_id, status="processing", progress=10, status_message=f"Directing {safe_scene_count}-scene AI video storyboard...")
                story = direct_ai_video_story(prompt, style, safe_scene_count, camera_direction, scene_transition, safe_duration)
                cut_label = " \u2192 ".join(story["boundary_transitions"]) or story["scene_transition"]
                update_job(supabase, job_id, progress=18, frame_prompts=story["frame_notes"], status_message=f"Storyboard ready ({cut_label}). Generating {safe_scene_count} AI video scenes...")
                base_seed = random.randint(10000, 9999999)
                clip_paths, clip_durations, used_providers = [], [], []
                span = 64.0 / safe_scene_count
                prev_path, prev_url = None, None
                for idx, scene in enumerate(story["scenes"]):
                    sn = idx + 1
                    bp = int(18 + idx * span)
                    update_job(supabase, job_id, progress=bp + 5, status_message=f"Scene {sn}/{safe_scene_count} ({scene['title']}): generating real AI video...")
                    raw_clip = os.path.join(work_dir, f"scene_{idx}_raw.mp4")
                    norm_clip = os.path.join(work_dir, f"scene_{idx}.mp4")
                    gen_meta = generate_real_video_clip(
                        prompt=scene["video_prompt"], output_path=raw_clip, provider=video_provider, model=video_model,
                        duration_seconds=safe_duration, aspect_ratio=aspect_ratio, seed=base_seed + idx * 1013,
                        image_url=prev_url if use_continuity else None, image_path=prev_path if use_continuity else None,
                        status_callback=lambda msg, n=sn, p=bp: update_job(supabase, job_id, progress=min(80, p + int(span * 0.5)), status_message=f"Scene {n}/{safe_scene_count}: {msg}"),
                    )
                    used_providers.append(f"{gen_meta['provider']}:{gen_meta['model']}")
                    info = normalize_video_clip(raw_clip, norm_clip, target_w, target_h, VIDEO_FPS, preserve_audio=True)
                    if os.path.exists(raw_clip):
                        os.remove(raw_clip)
                    clip_paths.append(norm_clip)
                    clip_durations.append(float(info["duration"]) or float(safe_duration))
                    if use_continuity and idx < safe_scene_count - 1:
                        ff = os.path.join(work_dir, f"scene_{idx}_last.jpg")
                        if extract_last_frame(norm_clip, ff):
                            prev_path = ff
                            sk, su = _upload_temp_frame(supabase, job_id, ff, idx)
                            if sk:
                                temp_keys.append(sk)
                            prev_url = su
                    gc.collect()
                update_job(supabase, job_id, progress=85, status_message=f"Joining {safe_scene_count} AI video scenes via FFmpeg xfade ({cut_label})...")
                join_clips_with_xfade(clip_paths, output_mp4, story["scene_transition"], XFADE_DURATION_SECONDS, clip_durations, story["boundary_transitions"], VIDEO_FPS)
                for cp in clip_paths:
                    if os.path.exists(cp):
                        try:
                            os.remove(cp)
                        except OSError:
                            pass
                gc.collect()
                final_status_msg = f"{safe_scene_count}-scene AI video story ready ({', '.join(dict.fromkeys(used_providers))})"
        else:
            total_video_frames = num_frames * 15
            if safe_scene_count == 1:
                update_job(supabase, job_id, status="processing", progress=20, status_message="Directing 2.5D scene...")
                d = direct_master_scene(prompt, style, motion_type, transition_effect)
                update_job(supabase, job_id, progress=45, frame_prompts=d["frame_notes"], status_message=f"Compositing {total_video_frames} 2.5D frames...")
                _render_single_25d_clip(d["master_prompt"], random.randint(10000, 9999999), os.path.join(work_dir, "master.png"), output_mp4, d["object_motion"], d["transition_effect"], total_video_frames, False)
                final_status_msg = "2.5D animation ready!"
            else:
                update_job(supabase, job_id, status="processing", progress=12, status_message=f"Directing {safe_scene_count}-scene 2.5D storyboard...")
                story = direct_story_scenes(prompt, style, safe_scene_count, motion_type, transition_effect, scene_transition)
                cut_label = " \u2192 ".join(story["boundary_transitions"]) or story["scene_transition"]
                update_job(supabase, job_id, progress=20, frame_prompts=story["frame_notes"], status_message=f"Rendering {safe_scene_count} 2.5D scenes...")
                base_seed = random.randint(10000, 9999999)
                clip_paths, clip_durations = [], []
                dur = total_video_frames / float(VIDEO_FPS)
                span = 62.0 / safe_scene_count
                for idx, sc in enumerate(story["scenes"]):
                    update_job(supabase, job_id, progress=int(20 + idx * span + span * 0.35), status_message=f"Scene {idx + 1}/{safe_scene_count}: compositing 2.5D frames...")
                    cp = os.path.join(work_dir, f"scene_{idx}.mp4")
                    _render_single_25d_clip(sc["master_prompt"], base_seed + idx * 1013, os.path.join(work_dir, f"scene_{idx}_master.png"), cp, sc["object_motion"], sc["transition_effect"], total_video_frames, True)
                    clip_paths.append(cp)
                    clip_durations.append(dur)
                update_job(supabase, job_id, progress=85, status_message=f"Joining scenes via FFmpeg xfade ({cut_label})...")
                join_clips_with_xfade(clip_paths, output_mp4, story["scene_transition"], XFADE_DURATION_SECONDS, clip_durations, story["boundary_transitions"], VIDEO_FPS)
                for cp in clip_paths:
                    if os.path.exists(cp):
                        try:
                            os.remove(cp)
                        except OSError:
                            pass
                gc.collect()
                final_status_msg = f"{safe_scene_count}-scene 2.5D story ready!"

        update_job(supabase, job_id, progress=92, status_message="Publishing video to cloud storage...")
        storage_path = f"{job_id}/animation.mp4"
        with open(output_mp4, "rb") as vf:
            supabase.storage.from_("videos").upload(path=storage_path, file=vf, file_options={"content-type": "video/mp4"})
        public_url = supabase.storage.from_("videos").get_public_url(storage_path)
        update_job(supabase, job_id, status="completed", progress=100, status_message=final_status_msg, video_url=public_url)
    except Exception as exc:
        logger.exception("Video generation job %s failed", job_id)
        update_job(supabase, job_id, status="failed", status_message="Generation failed.", error_message=str(exc))
    finally:
        _cleanup_temp_storage(supabase, temp_keys)
        if os.path.exists(work_dir):
            shutil.rmtree(work_dir, ignore_errors=True)