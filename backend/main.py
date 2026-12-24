import os
import uuid
from fastapi import FastAPI, BackgroundTasks, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from supabase import create_client, Client
from pipeline import (
    VALID_ATMOSPHERE_EFFECTS,
    VALID_OBJECT_MOTIONS,
    run_video_generation_pipeline,
)
from video_builder import ALLOWED_XFADE_TRANSITIONS
from animation_engine import EASING_FUNCTIONS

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

@app.get("/")
def root():
    return {"status": "online", "service": "FrameFlow AI Video Generator"}

@app.get("/health")
def health_check():
    return {"status": "ok", "service": "FrameFlow AI Video Generator"}

@app.get("/api/capabilities")
def get_capabilities():
    return {
        "engine": "FrameComposer 2.5D v2",
        "fps": 24,
        "resolution": {"width": 768, "height": 512},
        "max_scenes": 3,
        "object_motions": list(VALID_OBJECT_MOTIONS),
        "atmosphere_effects": list(VALID_ATMOSPHERE_EFFECTS),
        "scene_transitions": list(ALLOWED_XFADE_TRANSITIONS),
        "easing_curves": sorted(EASING_FUNCTIONS.keys()),
        "frame_transitions": [
            "rack_focus",
            "bloom_fade",
            "light_leak",
            "iris_reveal",
            "temporal_shutter",
        ],
    }

@app.post("/api/generate")
def create_video_job(req: GenerateRequest, background_tasks: BackgroundTasks):
    job_id = str(uuid.uuid4())
    initial_message = (
        f"Story job queued ({req.scene_count} scenes)..."
        if req.scene_count > 1
        else "Job queued..."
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
        supabase=supabase,
    )
    return {"job_id": job_id, "status": "queued", "scene_count": req.scene_count}

@app.get("/api/jobs/{job_id}")
@app.get("/api/status/{job_id}")
def get_job_status(job_id: str):
    res = supabase.table("video_jobs").select("*").eq("id", job_id).single().execute()
    if not res.data:
        raise HTTPException(status_code=404, detail="Job not found.")
    return res.data

@app.get("/api/history")
def get_recent_jobs():
    res = (
        supabase.table("video_jobs")
        .select("*")
        .order("created_at", desc=True)
        .limit(8)
        .execute()
    )
    return {"jobs": res.data or []}
