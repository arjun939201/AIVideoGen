import os
import uuid
from fastapi import FastAPI, BackgroundTasks, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from dotenv import load_dotenv
from supabase import create_client, Client

from pipeline import run_video_generation_pipeline

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

if not SUPABASE_URL or not SUPABASE_KEY:
    raise RuntimeError("Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY in environment.")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

app = FastAPI(title="FrameFlow AI Video Generator API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class GenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=500, description="Scene description")
    style: str = Field(default="cinematic anime", max_length=100, description="Visual art style")
    num_frames: int = Field(default=4, ge=3, le=6, description="Number of keyframes to generate")


@app.get("/health")
def health_check():
    return {"status": "ok", "service": "FrameFlow AI Video Generator"}


@app.post("/api/generate")
def create_video_job(req: GenerateRequest, background_tasks: BackgroundTasks):
    job_id = str(uuid.uuid4())

    job_record = {
        "id": job_id,
        "prompt": req.prompt.strip(),
        "style": req.style.strip(),
        "status": "queued",
        "progress": 5,
        "status_message": "Job initialized..."
    }

    res = supabase.table("video_jobs").insert(job_record).execute()
    if not res.data:
        raise HTTPException(status_code=500, detail="Failed to create job in Supabase.")

    background_tasks.add_task(
        run_video_generation_pipeline,
        job_id=job_id,
        prompt=req.prompt.strip(),
        style=req.style.strip(),
        num_frames=req.num_frames,
        supabase=supabase,
    )

    return {"job_id": job_id, "status": "queued"}


@app.get("/api/jobs/{job_id}")
def get_job_status(job_id: str):
    res = supabase.table("video_jobs").select("*").eq("id", job_id).execute()
    if not res.data:
        raise HTTPException(status_code=404, detail="Job not found")
    return res.data[0]


@app.get("/api/jobs")
def list_recent_jobs(limit: int = 12):
    res = (
        supabase.table("video_jobs")
        .select("*")
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
    )
    return res.data or []
