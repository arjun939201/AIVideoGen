import os
import re
import json
import time
import random
import shutil
import urllib.parse
import requests
from groq import Groq
from supabase import Client
from video_builder import build_mp4_from_frames

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
POLLINATIONS_API_KEY = os.getenv("POLLINATIONS_API_KEY", "").strip()

groq_client = Groq(api_key=GROQ_API_KEY)


def update_job(supabase: Client, job_id: str, **fields):
    supabase.table("video_jobs").update(fields).eq("id", job_id).execute()


def generate_consistent_frame_prompts(user_prompt: str, style: str, num_frames: int) -> list[str]:
    system_instruction = (
        "You are an expert animation storyboard director. Convert a single user scene idea into "
        f"{num_frames} sequential keyframe prompts for an AI image generator. "
        "CRITICAL RULE FOR TEMPORAL CONSISTENCY: Keep the character's appearance, clothing, lighting, "
        "color palette, camera angle, and background setting 100% identical across every prompt. "
        "Only change the character's pose or small progressive motion step-by-step from frame 1 to "
        f"frame {num_frames}. Return ONLY valid JSON with key 'frames' containing a list of {num_frames} strings."
    )

    response = groq_client.chat.completions.create(
        model="openai/gpt-oss-120b",
        messages=[
            {"role": "system", "content": system_instruction},
            {
                "role": "user",
                "content": f"Scene: {user_prompt}\nArt Style: {style}\nGenerate {num_frames} sequential frame prompts."
            },
        ],
        response_format={"type": "json_object"},
        temperature=0.4,
    )

    raw_content = response.choices[0].message.content
    parsed = json.loads(raw_content)
    frames = parsed.get("frames", [])

    if not frames or len(frames) < num_frames:
        frames = [
            f"{style}, {user_prompt}, keyframe {i + 1} of {num_frames}, consistent character and background"
            for i in range(num_frames)
        ]

    return frames[:num_frames]


def generate_single_image(prompt: str, seed: int, output_path: str, retries: int = 12):
    encoded_prompt = urllib.parse.quote(prompt, safe="")
    headers = {}
    if POLLINATIONS_API_KEY:
        headers["Authorization"] = f"Bearer {POLLINATIONS_API_KEY}"

    for attempt in range(retries):
        model_name = "flux" if attempt < 6 else "turbo"
        url = urllib.parse.urlunparse((
            "https",
            "image.pollinations.ai",
            "/prompt/" + encoded_prompt,
            "",
            f"width=768&height=512&seed={seed}&model={model_name}&nologo=true",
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
            time.sleep(6)

        except Exception as exc:
            if attempt == retries - 1:
                raise RuntimeError(f"Image API error: {str(exc)}")
            time.sleep(6)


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
        # Step 1: Storyboard via Groq
        update_job(
            supabase,
            job_id,
            status="processing",
            progress=15,
            status_message="Directing storyboard frames with Groq AI...",
        )
        frame_prompts = generate_consistent_frame_prompts(prompt, style, num_frames)
        update_job(
            supabase,
            job_id,
            progress=25,
            frame_prompts=frame_prompts,
            status_message="Storyboard ready. Rendering consistent keyframes...",
        )

        # Step 2: Generate frames with locked seed
        fixed_seed = random.randint(10000, 9999999)
        for idx, frame_prompt in enumerate(frame_prompts):
            frame_num = idx + 1
            frame_path = os.path.join(work_dir, f"frame_{frame_num:03d}.png")
            update_job(
                supabase,
                job_id,
                progress=25 + int((idx / num_frames) * 45),
                status_message=f"Generating keyframe {frame_num} of {num_frames} (pacing free API)...",
            )
            generate_single_image(frame_prompt, seed=fixed_seed, output_path=frame_path)
            if not POLLINATIONS_API_KEY and frame_num < num_frames:
                time.sleep(46)

        # Step 3: Stitch & interpolate frames with FFmpeg
        update_job(
            supabase,
            job_id,
            progress=78,
            status_message="Interpolating motion & compiling MP4 with FFmpeg...",
        )
        output_mp4 = os.path.join(work_dir, "output.mp4")
        build_mp4_from_frames(work_dir=work_dir, output_path=output_mp4)

        # Step 4: Upload final MP4 to Supabase Storage
        update_job(
            supabase,
            job_id,
            progress=90,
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
