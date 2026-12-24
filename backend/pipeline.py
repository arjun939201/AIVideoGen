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
        "You are an animation director. Convert the user's idea into ONE rich single-frame visual prompt, "
        "and pick camera motion and transition effect if set to 'auto'. Return ONLY valid JSON with keys: "
        "'master_prompt' (detailed visual description), "
        "'motion_type' (one of: 'zoom_in', 'zoom_out', 'pan_right', 'pan_left', 'arc_drift'), "
        "'transition_effect' (one of: 'focus_pull', 'bloom_fade', 'fireflies', 'rain', 'clean_cut'), and "
        "'frame_notes' (list of 3 short strings for Start, Mid, and End keyframes)."
    )

    response = groq_client.chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=[
            {"role": "system", "content": system_instruction},
            {
                "role": "user",
                "content": (
                    f"Scene: {user_prompt}\nStyle: {style}\n"
                    f"Motion: {motion_type}\nEffect: {transition_effect}"
                ),
            },
        ],
        response_format={"type": "json_object"},
        temperature=0.4,
    )

    parsed = json.loads(response.choices[0].message.content)
    chosen_motion = parsed.get("motion_type", "zoom_in") if motion_type == "auto" else motion_type
    chosen_effect = parsed.get("transition_effect", "focus_pull") if transition_effect == "auto" else transition_effect

    return {
        "master_prompt": parsed.get("master_prompt", f"{style}, {user_prompt}, highly detailed"),
        "motion_type": chosen_motion,
        "transition_effect": chosen_effect,
        "frame_notes": parsed.get("frame_notes", [
            f"Start: {chosen_effect} transition entry",
            f"Middle: Smooth {chosen_motion} glide",
            "End: Stabilized hero frame"
        ]),
    }

def generate_master_image(prompt: str, seed: int, output_path: str, retries: int = 10):
    encoded_prompt = urllib.parse.quote(prompt, safe="")
    headers = {}
    if POLLINATIONS_API_KEY:
        headers["Authorization"] = f"Bearer {POLLINATIONS_API_KEY}"

    for attempt in range(retries):
        # Use flux on first 3 tries, switch to ultra-fast turbo if busy
        model_name = "flux" if attempt < 3 else "turbo"
        url = urllib.parse.urlunparse((
            "https",
            "image.pollinations.ai",
            "/prompt/" + encoded_prompt,
            "",
            f"width=896&height=600&seed={seed}&model={model_name}&nologo=true",
            "",
        ))

        try:
            resp = requests.get(url, headers=headers, timeout=60)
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
            time.sleep(3)

        except Exception as exc:
            if attempt == retries - 1:
                raise RuntimeError(f"Image API error: {str(exc)}")
            time.sleep(3)

def synthesize_controlled_frames(
    master_path: str,
    work_dir: str,
    motion_type: str,
    transition_effect: str,
    total_frames: int = 48,
):
    """High-speed 24-FPS frame synthesis optimized for 0.1 CPU."""
    out_w, out_h = 768, 512

    with Image.open(master_path) as raw_img:
        rgb = raw_img.convert("RGB")
        w, h = rgb.size
        # Crop bottom 6% to remove corner watermark cleanly
        base_img = rgb.crop((0, 0, w, int(h * 0.94))).resize((896, 598), Image.Resampling.BILINEAR)

    src_w, src_h = base_img.size

    rng = random.Random(42)
    particles = [
        {
            "x": rng.uniform(0, out_w),
            "y": rng.uniform(0, out_h),
            "r": rng.uniform(1.8, 3.8),
            "speed_x": rng.uniform(-1.0, 1.0),
            "speed_y": rng.uniform(-1.8, -0.5) if transition_effect == "fireflies" else rng.uniform(12.0, 18.0),
            "phase": rng.uniform(0, 2 * math.pi),
        }
        for _ in range(28 if transition_effect == "fireflies" else 50)
    ]

    for i in range(total_frames):
        t = i / max(1, total_frames - 1)
        ease = t * t * (3.0 - 2.0 * t)

        if motion_type == "zoom_out":
            zoom = 1.16 - 0.14 * ease
            pan_x, pan_y = 0.5, 0.5
        elif motion_type == "pan_right":
            zoom = 1.13
            pan_x = 0.15 + 0.70 * ease
            pan_y = 0.5
        elif motion_type == "pan_left":
            zoom = 1.13
            pan_x = 0.85 - 0.70 * ease
            pan_y = 0.5
        elif motion_type == "arc_drift":
            zoom = 1.05 + 0.09 * math.sin(t * math.pi)
            pan_x = 0.5 + 0.20 * math.sin((t - 0.5) * math.pi)
            pan_y = 0.5 - 0.10 * math.cos(t * math.pi)
        else:  # zoom_in
            zoom = 1.02 + 0.14 * ease
            pan_x = 0.5 + 0.03 * math.sin(t * math.pi)
            pan_y = 0.5 - 0.02 * math.sin(t * math.pi)

        crop_w = int(src_w / zoom)
        crop_h = int(src_h / zoom)
        left = int(max(0, src_w - crop_w) * pan_x)
        top = int(max(0, src_h - crop_h) * pan_y)

        # BILINEAR is 4x faster than LANCZOS on 0.1 CPU with smooth subpixel motion
        frame = base_img.crop((left, top, left + crop_w, top + crop_h)).resize(
            (out_w, out_h), Image.Resampling.BILINEAR
        )

        if transition_effect == "focus_pull" and t < 0.25:
            blur_radius = 6.0 * (1.0 - (t / 0.25))
            frame = frame.filter(ImageFilter.BoxBlur(radius=blur_radius))
            frame = ImageEnhance.Brightness(frame).enhance(0.4 + 0.6 * (t / 0.25))

        elif transition_effect == "bloom_fade":
            if t < 0.20:
                frame = ImageEnhance.Brightness(frame).enhance(1.0 + 0.5 * (1.0 - t / 0.20))
            elif t > 0.82:
                frame = ImageEnhance.Brightness(frame).enhance(max(0.15, 1.0 - 0.75 * ((t - 0.82) / 0.18)))

        elif transition_effect == "fireflies":
            overlay = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            for p in particles:
                px = (p["x"] + p["speed_x"] * i + 10 * math.sin(t * 6 + p["phase"])) % out_w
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
                px = (p["x"] - 3.0 * i) % out_w
                py = (p["y"] + p["speed_y"] * i) % out_h
                draw.line((px, py, px - 4, py + 14), fill=(200, 225, 255, 115), width=1)
            frame = Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")

        # Save PNG with compress_level=1 for fast disk I/O
        frame.save(os.path.join(work_dir, f"frame_{i + 1:03d}.png"), format="PNG", compress_level=1)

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
            status_message="Directing scene & camera curve with Groq...",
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

        # 12 frames per slider unit -> 36 to 72 frames (1.5s to 3.0s at 24 FPS)
        total_video_frames = num_frames * 12
        update_job(
            supabase,
            job_id,
            progress=65,
            status_message=f"Synthesizing {total_video_frames} fast frames...",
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
            progress=85,
            status_message="Encoding MP4...",
        )
        output_mp4 = os.path.join(work_dir, "output.mp4")
        build_mp4_from_frames(work_dir=work_dir, output_path=output_mp4)

        update_job(
            supabase,
            job_id,
            progress=94,
            status_message="Uploading video...",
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
