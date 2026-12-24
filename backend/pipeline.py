import os
import re
import json
import time
import math
import random
import shutil
import urllib.parse
import requests
from PIL import Image, ImageEnhance
from groq import Groq
from supabase import Client
from video_builder import build_mp4_from_frames

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
POLLINATIONS_API_KEY = os.getenv("POLLINATIONS_API_KEY", "").strip()

groq_client = Groq(api_key=GROQ_API_KEY)


def update_job(supabase: Client, job_id: str, **fields):
    supabase.table("video_jobs").update(fields).eq("id", job_id).execute()


def direct_master_scene(user_prompt: str, style: str) -> dict:
    system_instruction = (
        "You are an expert animation director. Enhance the user's idea into ONE rich, ultra-detailed "
        "single-frame visual prompt for an AI image generator, and pick the best camera movement. "
        "Return ONLY valid JSON with keys: "
        "'master_prompt' (detailed visual description in the requested art style), "
        "'motion_type' (one of: 'zoom_in', 'zoom_out', 'pan_right', 'pan_left'), and "
        "'frame_notes' (a list of 3 short strings describing the start, middle, and end camera movement)."
    )

    response = groq_client.chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=[
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": f"Scene: {user_prompt}\nArt Style: {style}"},
        ],
        response_format={"type": "json_object"},
        temperature=0.5,
    )

    parsed = json.loads(response.choices[0].message.content)
    return {
        "master_prompt": parsed.get("master_prompt", f"{style}, {user_prompt}, highly detailed masterpiece"),
        "motion_type": parsed.get("motion_type", "zoom_in"),
        "frame_notes": parsed.get("frame_notes", [
            "0.0s: Establishing wide framing on master scene",
            "1.5s: Smooth continuous camera glide with subtle lighting pulse",
            "3.0s: Final close-up framing hold"
        ]),
    }


def generate_master_image(prompt: str, seed: int, output_path: str, retries: int = 10):
    encoded_prompt = urllib.parse.quote(prompt, safe="")
    headers = {}
    if POLLINATIONS_API_KEY:
        headers["Authorization"] = f"Bearer {POLLINATIONS_API_KEY}"

    for attempt in range(retries):
        model_name = "flux" if attempt < 5 else "turbo"
        # Generate at higher resolution (1024x682) so cropping/zooming stays razor-sharp
        url = urllib.parse.urlunparse((
            "https",
            "image.pollinations.ai",
            "/prompt/" + encoded_prompt,
            "",
            f"width=1024&height=682&seed={seed}&model={model_name}&nologo=true",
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


def synthesize_motion_frames(master_path: str, work_dir: str, motion_type: str, total_frames: int = 72):
    """Creates 72 smooth 24-FPS frames from 1 master image with subpixel camera glide & subtle lighting pulse."""
    out_w, out_h = 768, 512
    with Image.open(master_path) as raw_img:
        base_img = raw_img.convert("RGB").resize((1024, 682), Image.Resampling.LANCZOS)

    src_w, src_h = base_img.size

    for i in range(total_frames):
        # Smooth ease-in-out progress (0.0 -> 1.0)
        t = i / max(1, total_frames - 1)
        ease = t * t * (3.0 - 2.0 * t)

        if motion_type == "zoom_out":
            zoom = 1.16 - 0.14 * ease
            pan_x, pan_y = 0.5, 0.5
        elif motion_type == "pan_right":
            zoom = 1.12
            pan_x = 0.25 + 0.50 * ease
            pan_y = 0.5
        elif motion_type == "pan_left":
            zoom = 1.12
            pan_x = 0.75 - 0.50 * ease
            pan_y = 0.5
        else:  # default: zoom_in
            zoom = 1.02 + 0.14 * ease
            pan_x = 0.5 + 0.04 * math.sin(t * math.pi)
            pan_y = 0.5 - 0.03 * math.sin(t * math.pi)

        crop_w = int(src_w / zoom)
        crop_h = int(src_h / zoom)

        max_x = max(0, src_w - crop_w)
        max_y = max(0, src_h - crop_h)

        left = int(max_x * pan_x)
        top = int(max_y * pan_y)

        frame = base_img.crop((left, top, left + crop_w, top + crop_h))
        frame = frame.resize((out_w, out_h), Image.Resampling.LANCZOS)

        # Subtle atmospheric breathing glow pulse
        pulse = 1.0 + 0.035 * math.sin(t * 2.0 * math.pi)
        frame = ImageEnhance.Brightness(frame).enhance(pulse)

        frame_path = os.path.join(work_dir, f"frame_{i + 1:03d}.png")
        frame.save(frame_path, format="PNG")


def run_video_generation_pipeline(
    job_id: str,
    prompt: str,
    style: str,
    num_frames: int,
    supabase: Client,
):
    work_dir = os.path.join("/tmp", f"job_{job_id}")
    os.makedirs(work_dir, exist_ok=True)

    try:
        # Step 1: Direct master scene via Groq
        update_job(
            supabase,
            job_id,
            status="processing",
            progress=15,
            status_message="Directing master scene & camera motion with Groq...",
        )
        direction = direct_master_scene(prompt, style)
        update_job(
            supabase,
            job_id,
            progress=30,
            frame_prompts=direction["frame_notes"],
            status_message="Rendering single high-res master frame...",
        )

        # Step 2: Generate 1 master image (zero flicker)
        fixed_seed = random.randint(10000, 9999999)
        master_path = os.path.join(work_dir, "master.png")
        generate_master_image(direction["master_prompt"], seed=fixed_seed, output_path=master_path)

        # Step 3: Generate 72 smooth motion frames (3 seconds at 24 FPS)
        total_video_frames = num_frames * 18  # 3 to 6 frames slider -> 2.2s to 4.5s smooth video
        update_job(
            supabase,
            job_id,
            progress=60,
            status_message=f"Synthesizing {total_video_frames} smooth motion frames...",
        )
        synthesize_motion_frames(
            master_path=master_path,
            work_dir=work_dir,
            motion_type=direction["motion_type"],
            total_frames=total_video_frames,
        )

        # Step 4: Compile 24 FPS MP4 with FFmpeg
        update_job(
            supabase,
            job_id,
            progress=80,
            status_message="Encoding 24 FPS MP4 video...",
        )
        output_mp4 = os.path.join(work_dir, "output.mp4")
        build_mp4_from_frames(work_dir=work_dir, output_path=output_mp4)

        # Step 5: Upload to Supabase Storage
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
