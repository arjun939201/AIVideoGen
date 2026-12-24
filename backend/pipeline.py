import os
import re
import json
import time
import math
import random
import shutil
import urllib.parse
import requests
from PIL import Image, ImageEnhance, ImageFilter, ImageDraw
from groq import Groq
from supabase import Client
from video_builder import build_mp4_from_frames

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
POLLINATIONS_API_KEY = os.getenv("POLLINATIONS_API_KEY", "").strip()

groq_client = Groq(api_key=GROQ_API_KEY)

def update_job(supabase: Client, job_id: str, **fields):
    supabase.table("video_jobs").update(fields).eq("id", job_id).execute()

def direct_master_scene(user_prompt: str, style: str, motion_type: str, transition_effect: str) -> dict:
    system_instruction = (
        "You are an expert animation director. Enhance the user's scene into ONE ultra-detailed "
        "single-frame visual prompt, and choose the best camera motion and transition effect if set to 'auto'. "
        "Return ONLY valid JSON with keys: "
        "'master_prompt' (rich visual description in the requested art style), "
        "'motion_type' (one of: 'zoom_in', 'zoom_out', 'pan_right', 'pan_left', 'arc_drift'), "
        "'transition_effect' (one of: 'focus_pull', 'bloom_fade', 'fireflies', 'rain', 'clean_cut'), and "
        "'frame_notes' (a list of 3 short strings describing the Start, Mid, and End keyframe states)."
    )

    response = groq_client.chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=[
            {"role": "system", "content": system_instruction},
            {
                "role": "user",
                "content": (
                    f"Scene: {user_prompt}\nArt Style: {style}\n"
                    f"Preferred Motion: {motion_type}\nPreferred Effect: {transition_effect}"
                ),
            },
        ],
        response_format={"type": "json_object"},
        temperature=0.45,
    )

    parsed = json.loads(response.choices[0].message.content)
    chosen_motion = parsed.get("motion_type", "zoom_in") if motion_type == "auto" else motion_type
    chosen_effect = parsed.get("transition_effect", "focus_pull") if transition_effect == "auto" else transition_effect

    return {
        "master_prompt": parsed.get("master_prompt", f"{style}, {user_prompt}, highly detailed masterpiece"),
        "motion_type": chosen_motion,
        "transition_effect": chosen_effect,
        "frame_notes": parsed.get("frame_notes", [
            f"Start (Frame 1): {chosen_effect} entry transition",
            f"Middle: Smooth {chosen_motion} camera glide",
            "End: Stabilized hero framing hold"
        ]),
    }

def generate_master_image(prompt: str, seed: int, output_path: str, retries: int = 10):
    encoded_prompt = urllib.parse.quote(prompt, safe="")
    headers = {}
    if POLLINATIONS_API_KEY:
        headers["Authorization"] = f"Bearer {POLLINATIONS_API_KEY}"

    for attempt in range(retries):
        model_name = "flux" if attempt < 5 else "turbo"
        url = urllib.parse.urlunparse((
            "https",
            "image.pollinations.ai",
            "/prompt/" + encoded_prompt,
            "",
            f"width=1024&height=720&seed={seed}&model={model_name}&nologo=true",
            "",
        ))

        try:
            resp = requests.get(url, headers=headers, timeout=90)
            if resp.status_code == 200 and resp.content:
                with open(output_path, "wb") as f:
                    f.write(resp.content)
                return

            if resp.status_code in (402, 429):
                match = re.search(r"Retry after (\d+)s", resp.text)
                wait_seconds = int(match.group(1)) + 3 if match else 47
                time.sleep(wait_seconds)
                continue

            if attempt == retries - 1:
                raise RuntimeError(f"Image API error ({resp.status_code}): {resp.text[:200]}")
            time.sleep(5)

        except Exception as exc:
            if attempt == retries - 1:
                raise RuntimeError(f"Image API error: {str(exc)}")
            time.sleep(5)

def synthesize_controlled_frames(
    master_path: str,
    work_dir: str,
    motion_type: str,
    transition_effect: str,
    total_frames: int = 72,
):
    """Generates smooth 24-FPS frames with keyframe camera curves + visual transition effects."""
    out_w, out_h = 768, 512

    with Image.open(master_path) as raw_img:
        rgb = raw_img.convert("RGB")
        # Crop bottom 6% to cleanly remove any corner watermark before camera framing
        w, h = rgb.size
        cropped_clean = rgb.crop((0, 0, w, int(h * 0.94)))
        base_img = cropped_clean.resize((1024, 682), Image.Resampling.LANCZOS)

    src_w, src_h = base_img.size

    # Pre-seed deterministic particles for fireflies or rain
    rng = random.Random(42)
    particles = [
        {
            "x": rng.uniform(0, out_w),
            "y": rng.uniform(0, out_h),
            "r": rng.uniform(1.8, 4.2),
            "speed_x": rng.uniform(-0.8, 0.8),
            "speed_y": rng.uniform(-1.4, -0.4) if transition_effect == "fireflies" else rng.uniform(9.0, 15.0),
            "phase": rng.uniform(0, 2 * math.pi),
        }
        for _ in range(36 if transition_effect == "fireflies" else 65)
    ]

    for i in range(total_frames):
        t = i / max(1, total_frames - 1)
        # Cubic ease-in-out curve across keyframes
        ease = t * t * (3.0 - 2.0 * t)

        # 1. Camera Keyframe Trajectory
        if motion_type == "zoom_out":
            zoom = 1.18 - 0.16 * ease
            pan_x, pan_y = 0.5, 0.5
        elif motion_type == "pan_right":
            zoom = 1.14
            pan_x = 0.15 + 0.70 * ease
            pan_y = 0.5
        elif motion_type == "pan_left":
            zoom = 1.14
            pan_x = 0.85 - 0.70 * ease
            pan_y = 0.5
        elif motion_type == "arc_drift":
            zoom = 1.06 + 0.10 * math.sin(t * math.pi)
            pan_x = 0.5 + 0.22 * math.sin((t - 0.5) * math.pi)
            pan_y = 0.5 - 0.12 * math.cos(t * math.pi)
        else:  # zoom_in
            zoom = 1.02 + 0.16 * ease
            pan_x = 0.5 + 0.03 * math.sin(t * math.pi)
            pan_y = 0.5 - 0.02 * math.sin(t * math.pi)

        crop_w = int(src_w / zoom)
        crop_h = int(src_h / zoom)
        left = int(max(0, src_w - crop_w) * pan_x)
        top = int(max(0, src_h - crop_h) * pan_y)

        frame = base_img.crop((left, top, left + crop_w, top + crop_h))
        frame = frame.resize((out_w, out_h), Image.Resampling.LANCZOS)

        # 2. Apply Transition & Atmospheric Effects Across Frames
        if transition_effect == "focus_pull":
            # Rack-focus blur in first 28% of frames + smooth fade-in
            if t < 0.28:
                blur_radius = 7.0 * (1.0 - (t / 0.28))
                frame = frame.filter(ImageFilter.GaussianBlur(radius=blur_radius))
                fade_factor = 0.35 + 0.65 * (t / 0.28)
                frame = ImageEnhance.Brightness(frame).enhance(fade_factor)

        elif transition_effect == "bloom_fade":
            # Dreamy light bloom at entry (0..0.2) and exit (0.85..1.0)
            if t < 0.20:
                boost = 1.0 + 0.55 * (1.0 - t / 0.20)
                frame = ImageEnhance.Brightness(frame).enhance(boost)
            elif t > 0.85:
                fade_out = 1.0 - 0.75 * ((t - 0.85) / 0.15)
                frame = ImageEnhance.Brightness(frame).enhance(max(0.15, fade_out))

        elif transition_effect == "fireflies":
            overlay = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            for p in particles:
                px = (p["x"] + p["speed_x"] * i + 12 * math.sin(t * 6 + p["phase"])) % out_w
                py = (p["y"] + p["speed_y"] * i) % out_h
                alpha = int(130 + 115 * math.sin(t * 10 + p["phase"]))
                r = p["r"]
                draw.ellipse((px - r * 2, py - r * 2, px + r * 2, py + r * 2), fill=(180, 255, 210, alpha // 4))
                draw.ellipse((px - r, py - r, px + r, py + r), fill=(235, 255, 220, alpha))
            frame = Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")

        elif transition_effect == "rain":
            overlay = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            for p in particles:
                px = (p["x"] - 2.5 * i) % out_w
                py = (p["y"] + p["speed_y"] * i) % out_h
                draw.line((px, py, px - 4, py + 14), fill=(200, 225, 255, 115), width=1)
            frame = Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")

        # Gentle ambient breathing light across all modes
        pulse = 1.0 + 0.025 * math.sin(t * 2.0 * math.pi)
        frame = ImageEnhance.Brightness(frame).enhance(pulse)

        frame.save(os.path.join(work_dir, f"frame_{i + 1:03d}.png"), format="PNG")

def run_video_generation_pipeline(
    job_id: str,
    prompt: str,
    style: str,
    num_frames: int,
    motion_type: str = "auto",
    transition_effect: str = "auto",
    supabase: Client = None,
):
    work_dir = os.path.join("/tmp", f"job_{job_id}")
    os.makedirs(work_dir, exist_ok=True)

    try:
        update_job(
            supabase,
            job_id,
            status="processing",
            progress=15,
            status_message="Directing keyframes & transition curve with Groq...",
        )
        direction = direct_master_scene(prompt, style, motion_type, transition_effect)
        update_job(
            supabase,
            job_id,
            progress=30,
            frame_prompts=direction["frame_notes"],
            status_message=f"Rendering master scene ({direction['motion_type']} + {direction['transition_effect']})...",
        )

        fixed_seed = random.randint(10000, 9999999)
        master_path = os.path.join(work_dir, "master.png")
        generate_master_image(direction["master_prompt"], seed=fixed_seed, output_path=master_path)

        total_video_frames = num_frames * 18
        update_job(
            supabase,
            job_id,
            progress=60,
            status_message=f"Applying {direction['transition_effect']} across {total_video_frames} frames...",
        )
        synthesize_controlled_frames(
            master_path=master_path,
            work_dir=work_dir,
            motion_type=direction["motion_type"],
            transition_effect=direction["transition_effect"],
            total_frames=total_video_frames,
        )

        update_job(
            supabase,
            job_id,
            progress=80,
            status_message="Encoding 24 FPS MP4 video...",
        )
        output_mp4 = os.path.join(work_dir, "output.mp4")
        build_mp4_from_frames(work_dir=work_dir, output_path=output_mp4)

        update_job(
            supabase,
            job_id,
            progress=92,
            status_message="Uploading video to cloud storage...",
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
            status_message="Animation complete!",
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
