import os
import uuid
from typing import Optional

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from supabase import Client, create_client

from animation_engine import EASING_FUNCTIONS
from pipeline import (
    VALID_ATMOSPHERE_EFFECTS,
    VALID_CAMERA_DIRECTIONS,
    VALID_ENGINES,
    VALID_OBJECT_MOTIONS,
    run_video_generation_pipeline,
)
from video_builder import ALLOWED_XFADE_TRANSITIONS, ASPECT_RATIO_DIMENSIONS
from video_engine import get_video_provider_status

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

app = FastAPI(title="FrameFlow AI Video Generator")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class GenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=1200)
    style: str = Field(default="cinematic anime")
    num_frames: int = Field(default=4, ge=3, le=6)
    motion_type: str = Field(default="auto")
    transition_effect: str = Field(default="auto")
    scene_count: int = Field(default=1, ge=1, le=3)
    scene_transition: str = Field(default="fade")
    engine: str = Field(default="ai_video")
    video_provider: str = Field(default="auto")
    video_model: Optional[str] = Field(default=None)
    duration_seconds: int = Field(default=5, ge=3, le=10)
    aspect_ratio: str = Field(default="16:9")
    camera_direction: str = Field(default="auto")
    use_continuity: bool = Field(default=False)


@app.get("/")
def root():
    ps = get_video_provider_status()
    return {
        "status": "online",
        "service": "FrameFlow AI Video Generator",
        "default_engine": "ai_video",
        "real_video_ready": ps["any_configured"],
        "configured_providers": ps["configured_providers"],
    }


@app.get("/health")
def health_check():
    return {"status": "ok", "service": "FrameFlow AI Video Generator"}


@app.get("/api/capabilities")
def get_capabilities():
    ps = get_video_provider_status()
    return {
        "engine": "Real AI Video Engine + FrameComposer 2.5D",
        "default_engine": "ai_video",
        "engines": list(VALID_ENGINES),
        "video_providers": ps["providers"],
        "configured_providers": ps["configured_providers"],
        "real_video_ready": ps["any_configured"],
        "camera_directions": list(VALID_CAMERA_DIRECTIONS),
        "aspect_ratios": list(ASPECT_RATIO_DIMENSIONS.keys()),
        "duration_range": {"min": 3, "max": 8, "default": 5},
        "fps": 24,
        "resolution": {"width": 832, "height": 480},
        "max_scenes": 3,
        "object_motions": list(VALID_OBJECT_MOTIONS),
        "atmosphere_effects": list(VALID_ATMOSPHERE_EFFECTS),
        "scene_transitions": list(ALLOWED_XFADE_TRANSITIONS),
        "easing_curves": sorted(EASING_FUNCTIONS.keys()),
        "frame_transitions": ["rack_focus", "bloom_fade", "light_leak", "iris_reveal", "temporal_shutter"],
    }


@app.post("/api/generate")
def create_video_job(req: GenerateRequest, background_tasks: BackgroundTasks):
    job_id = str(uuid.uuid4())
    safe_engine = req.engine if req.engine in VALID_ENGINES else "ai_video"
    if safe_engine == "ai_video":
        initial_message = (
            f"Real AI video story queued ({req.scene_count} scenes)..."
            if req.scene_count > 1
            else "Real AI video job queued..."
        )
    else:
        initial_message = (
            f"2.5D story job queued ({req.scene_count} scenes)..."
            if req.scene_count > 1
            else "2.5D job queued..."
        )
    job_data = {
        "id": job_id,
        "prompt": req.prompt,
        "style": req.style,
        "num_frames": req.num_frames,
        "status": "queued",
        "progress": 5,
        "status_message": initial_message,
    }
    res = supabase.table("video_jobs").insert(job_data).execute()
    if not res.data:
        raise HTTPException(status_code=500, detail="Failed to create video job in database.")
    background_tasks.add_task(
        run_video_generation_pipeline,
        job_id=job_id,
        prompt=req.prompt,
        style=req.style,
        num_frames=req.num_frames,
        motion_type=req.motion_type,
        transition_effect=req.transition_effect,
        scene_count=req.scene_count,
        scene_transition=req.scene_transition,
        engine=safe_engine,
        video_provider=req.video_provider,
        video_model=req.video_model,
        duration_seconds=req.duration_seconds,
        aspect_ratio=req.aspect_ratio,
        camera_direction=req.camera_direction,
        use_continuity=req.use_continuity,
        supabase=supabase,
    )
    return {"job_id": job_id, "status": "queued", "engine": safe_engine, "scene_count": req.scene_count}


@app.get("/api/jobs/{job_id}")
@app.get("/api/status/{job_id}")
def get_job_status(job_id: str):
    res = supabase.table("video_jobs").select("*").eq("id", job_id).single().execute()
    if not res.data:
        raise HTTPException(status_code=404, detail="Job not found.")
    return res.data


@app.get("/api/history")
def get_recent_jobs():
    res = supabase.table("video_jobs").select("*").order("created_at", desc=True).limit(8).execute()
    return {"jobs": res.data or []}