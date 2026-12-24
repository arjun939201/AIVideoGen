# FrameFlow AI — Frame-by-Frame AI Animated Video Generator

A full-stack AI animated video generator web application built with **FastAPI**, **Groq**, **Hugging Face Inference API**, **FFmpeg**, **Supabase**, and **React (Vite + Tailwind CSS)**.

## Architecture
1. **Prompt Structuring (Groq)**: Splits a single user prompt into 4 sequential, visually consistent keyframe prompts (`llama-3.3-70b-versatile`).
2. **Frame Generation (Hugging Face)**: Generates consistent sequential PNG frames using `FLUX.1-schnell` with a locked seed.
3. **Motion Interpolation & Compilation (FFmpeg)**: Smooths keyframes with `minterpolate` and encodes a browser-ready `H.264` `.mp4` file.
4. **Cloud Persistence (Supabase)**: Tracks real-time job progress in PostgreSQL (`video_jobs` table) and stores final MP4 files in Supabase Storage (`videos` bucket).

---

## Setup Instructions

### 1. Supabase Setup
1. Create a new Supabase project.
2. Open the **SQL Editor** and run `supabase_schema.sql`.
3. Go to **Storage** -> Create a new **Public** bucket named `videos`.

### 2. Backend Setup (FastAPI + FFmpeg)
1. Ensure `ffmpeg` is installed on your system (`sudo apt install ffmpeg` or `brew install ffmpeg`).
2. Navigate to `backend/`:
   ```bash
   cd backend
   cp .env.example .env
   # Fill in GROQ_API_KEY, HF_TOKEN, SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY
   pip install -r requirements.txt
   uvicorn main:app --reload --port 8000
   ```

### 3. Frontend Setup (React + Vite)
1. Navigate to `frontend/`:
   ```bash
   cd frontend
   cp .env.example .env
   npm install
   npm run dev
   ```

### 4. Render Deployment (Backend)
- Use `backend/Dockerfile` as a **Web Service** on Render (includes FFmpeg pre-installed).
- Add your `.env` keys in Render's **Environment** tab.
