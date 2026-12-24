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
from video_builder import stream_frames_to_mp4

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
POLLINATIONS_API_KEY = os.getenv("POLLINATIONS_API_KEY", "").strip()

groq_client = Groq(api_key=GROQ_API_KEY)

def update_job(supabase: Client, job_id: str, **fields):
    supabase.table("video_jobs").update(fields).eq("id", job_id).execute()

def direct_master_scene(user_prompt: str, style: str, motion_type: str, transition_effect: str) -> dict:
    system_instruction = (
        "You are an expert 2.5D animation director. Enhance the user's idea into ONE rich visual prompt "
        "with a clear central subject and environmental elements (plants, water, hair, light, particles) "
        "that can animate smoothly. Choose the best object motion and atmosphere effect if set to 'auto'. "
        "Return ONLY valid JSON with keys: "
        "'master_prompt' (detailed visual description), "
        "'object_motion' (one of: 'organic_sway', 'subject_float', 'water_ripple', 'character_breathe', 'parallax_drift'), "
        "'transition_effect' (one of: 'fireflies', 'bubbles', 'rain', 'focus_pull', 'bloom_fade'), and "
        "'frame_notes' (list of 3 short strings describing how the subject & environment animate across frames)."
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
    chosen_motion = parsed.get("object_motion", "organic_sway") if motion_type == "auto" else motion_type
    chosen_effect = parsed.get("transition_effect", "fireflies") if transition_effect == "auto" else transition_effect

    return {
        "master_prompt": parsed.get("master_prompt", f"{style}, {user_prompt}, centered subject, vibrant lighting"),
        "object_motion": chosen_motion,
        "transition_effect": chosen_effect,
        "frame_notes": parsed.get("frame_notes", [
            f"0.0s: {chosen_effect} entry & subject separation",
            f"1.2s: Independent {chosen_motion} pixel deformation",
            "2.5s: Seamless loop cycle completion"
        ]),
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

def build_deformed_mesh(width: int, height: int, phase: float, mode: str, grid_x: int = 12, grid_y: int = 8):
    """Builds a Pillow MESH grid that bends/ripples objects inside the image while anchoring the floor."""
    cell_w = width / grid_x
    cell_h = height / grid_y

    # Precompute displaced grid vertices
    pts = []
    for gy in range(grid_y + 1):
        row = []
        ny = gy / grid_y  # 0.0 at top, 1.0 at bottom
        # Anchor bottom ground (ny=1.0 -> anchor=0.0) so objects stay planted on the floor
        anchor = math.sin((1.0 - ny) * math.pi * 0.85)

        for gx in range(grid_x + 1):
            nx = gx / grid_x
            x = gx * cell_w
            y = gy * cell_h

            dx, dy = 0.0, 0.0
            if mode == "water_ripple":
                dx = 7.5 * anchor * math.sin(phase * 2.0 + ny * 9.0 + nx * 3.0)
                dy = 3.5 * anchor * math.cos(phase * 2.0 + nx * 8.0)
            elif mode == "character_breathe":
                # Subtle chest/body expansion around center (0.5, 0.55)
                dist = math.hypot(nx - 0.5, ny - 0.55)
                influence = max(0.0, 1.0 - dist * 2.2)
                pulse = math.sin(phase * 2.0)
                dx = (nx - 0.5) * 18.0 * influence * pulse
                dy = (ny - 0.55) * 14.0 * influence * pulse - 4.0 * influence * pulse
            else:  # organic_sway / wind wave
                dx = 11.0 * anchor * math.sin(phase + ny * 4.2 + nx * 1.5)
                dy = 3.0 * anchor * math.cos(phase + nx * 3.5)

            row.append((x + dx, y + dy))
        pts.append(row)

    mesh = []
    for gy in range(grid_y):
        for gx in range(grid_x):
            x0 = int(gx * cell_w)
            y0 = int(gy * cell_h)
            x1 = int((gx + 1) * cell_w)
            y1 = int((gy + 1) * cell_h)
            dst_box = (x0, y0, x1, y1)

            nw = pts[gy][gx]
            sw = pts[gy + 1][gx]
            se = pts[gy + 1][gx + 1]
            ne = pts[gy][gx + 1]
            src_quad = (nw[0], nw[1], sw[0], sw[1], se[0], se[1], ne[0], ne[1])
            mesh.append((dst_box, src_quad))

    return mesh

def create_subject_layer(base_img: Image.Image) -> Image.Image:
    """Creates a feathered radial hero-subject cutout for independent 2.5D foreground motion."""
    w, h = base_img.size
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    # Soft elliptical mask around the central hero subject
    draw.ellipse((int(w * 0.22), int(h * 0.16), int(w * 0.78), int(h * 0.88)), fill=235)
    mask = mask.filter(ImageFilter.GaussianBlur(radius=38))

    fg = base_img.convert("RGBA")
    fg.putalpha(mask)
    return fg

def generate_raw_frame_stream(
    master_path: str,
    motion_type: str,
    transition_effect: str,
    total_frames: int = 60,
    out_w: int = 768,
    out_h: int = 512,
):
    """Yields raw RGB24 frames with independent object mesh deformation + 2.5D subject layering."""
    with Image.open(master_path) as raw_img:
        rgb = raw_img.convert("RGB")
        w, h = rgb.size
        # Auto-crop bottom 6% watermark and pad slightly for safe edge deformation
        clean_crop = rgb.crop((0, 0, w, int(h * 0.94))).resize((out_w + 32, out_h + 24), Image.Resampling.BILINEAR)

    # Center-crop to exact output dimensions for background & foreground layers
    bg_master = clean_crop.crop((16, 12, 16 + out_w, 12 + out_h))
    fg_subject = create_subject_layer(bg_master)

    rng = random.Random(42)
    particles = [
        {
            "x": rng.uniform(0, out_w),
            "y": rng.uniform(0, out_h),
            "r": rng.uniform(2.0, 4.5),
            "speed_x": rng.uniform(-0.9, 0.9),
            "speed_y": rng.uniform(-2.2, -0.7) if transition_effect in ("fireflies", "bubbles") else rng.uniform(11.0, 17.0),
            "phase": rng.uniform(0, 2 * math.pi),
        }
        for _ in range(32 if transition_effect in ("fireflies", "bubbles") else 50)
    ]

    for i in range(total_frames):
        t = i / max(1, total_frames - 1)
        phase = t * 2.0 * math.pi  # Seamless cyclical phase (0 -> 2π)

        # 1. Deform environment/objects using Pillow MESH warp (camera stays locked!)
        mesh_mode = motion_type if motion_type in ("organic_sway", "water_ripple", "character_breathe") else "organic_sway"
        mesh = build_deformed_mesh(out_w, out_h, phase=phase, mode=mesh_mode)
        frame = bg_master.transform((out_w, out_h), Image.Transform.MESH, mesh, resample=Image.Resampling.BILINEAR)

        # 2. Independent 2.5D Foreground Subject Motion (floats/breathes separately from background)
        if motion_type in ("subject_float", "parallax_drift", "character_breathe"):
            sub_dx = int(10.0 * math.sin(phase)) if motion_type == "parallax_drift" else int(3.0 * math.sin(phase))
            sub_dy = int(7.0 * math.sin(phase)) if motion_type == "subject_float" else int(2.5 * math.cos(phase))
            sub_scale = 1.0 + 0.025 * math.sin(phase)

            sw = int(out_w * sub_scale)
            sh = int(out_h * sub_scale)
            scaled_fg = fg_subject.resize((sw, sh), Image.Resampling.BILINEAR)

            canvas_rgba = frame.convert("RGBA")
            paste_x = (out_w - sw) // 2 + sub_dx
            paste_y = (out_h - sh) // 2 + sub_dy
            canvas_rgba.alpha_composite(scaled_fg, dest=(max(0, paste_x), max(0, paste_y)))
            frame = canvas_rgba.convert("RGB")

        # 3. Frame Transition & Atmospheric Effects
        if transition_effect == "focus_pull" and t < 0.25:
            blur_radius = 6.0 * (1.0 - (t / 0.25))
            frame = frame.filter(ImageFilter.BoxBlur(radius=blur_radius))
            frame = ImageEnhance.Brightness(frame).enhance(0.45 + 0.55 * (t / 0.25))

        elif transition_effect == "bloom_fade":
            if t < 0.20:
                frame = ImageEnhance.Brightness(frame).enhance(1.0 + 0.5 * (1.0 - t / 0.20))
            elif t > 0.82:
                frame = ImageEnhance.Brightness(frame).enhance(max(0.15, 1.0 - 0.75 * ((t - 0.82) / 0.18)))

        elif transition_effect in ("fireflies", "bubbles"):
            overlay = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            for p in particles:
                px = (p["x"] + p["speed_x"] * i + 10 * math.sin(phase * 2 + p["phase"])) % out_w
                py = (p["y"] + p["speed_y"] * i) % out_h
                alpha = int(125 + 110 * math.sin(phase * 3 + p["phase"]))
                r = p["r"]
                if transition_effect == "bubbles":
                    draw.ellipse((px - r, py - r, px + r, py + r), outline=(210, 245, 255, alpha), width=1)
                else:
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

        yield frame.tobytes()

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
            progress=20,
            status_message="Directing object motion & mesh deformation...",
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
        generate_master_image(direction["master_prompt"], seed=fixed_seed, output_path=master_path)

        total_video_frames = num_frames * 15
        update_job(
            supabase,
            job_id,
            progress=75,
            status_message=f"Animating {total_video_frames} object-motion frames...",
        )
        output_mp4 = os.path.join(work_dir, "output.mp4")
        frame_stream = generate_raw_frame_stream(
            master_path=master_path,
            motion_type=direction["object_motion"],
            transition_effect=direction["transition_effect"],
            total_frames=total_video_frames,
            out_w=768,
            out_h=512,
        )
        stream_frames_to_mp4(
            frame_bytes_iter=frame_stream,
            width=768,
            height=512,
            fps=24,
            output_path=output_mp4,
        )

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
            status_message="Animation ready!",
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
