# FrameFlow AI - Real AI Animated Video Generator

A full-stack AI video generator built with **FastAPI**, **Groq**, **real text-to-video / image-to-video APIs** (**Pollinations Video**, **fal.ai**, **Hugging Face Inference Providers**), **FFmpeg**, **Supabase**, and **React (Vite + Tailwind CSS)**.

## How It Works
1. **AI Video Director (Groq)**: Expands your idea into a motion-rich video prompt (or a cohesive 2-3 scene storyboard sharing a visual bible).
2. **Real AI Video Generation (`backend/video_engine.py`)**: Generates genuine frame-by-frame AI motion via the first configured provider:
   - **Pollinations Video** (`POLLINATIONS_API_KEY`) - dynamic video model discovery (`wan`, `seedance`, `ltx-2`, `grok-video`, `veo`).
   - **fal.ai Queue API** (`FAL_KEY`) - `Wan 2.6` / `Wan 2.5` / `LTX-Video` (text-to-video & image-to-video).
   - **Hugging Face Inference Providers** (`HF_TOKEN`) - `Wan2.2-TI2V-5B` / `LTX-Video` / `HunyuanVideo`.
3. **Normalization & Multi-Scene Stitching (`backend/video_builder.py`)**: Normalizes clips to browser-ready `H.264` `yuv420p` `+faststart` MP4 (preserving audio when generated) and merges 2-3 scene stories pairwise via FFmpeg `xfade` (and `acrossfade` for audio) to stay within Render's 512 MB RAM budget.
4. **Legacy 2.5D Mode**: The original `FrameComposer` 2.5D parallax engine remains available as an explicit toggle (`2.5D Motion`) in the UI.
5. **Cloud Persistence (Supabase)**: Tracks job status in `video_jobs` and stores final MP4 files in the public `videos` bucket.

## Environment Variables (Backend / Render)

### Required
- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY`

### Real AI Video Providers (configure at least one)
- `POLLINATIONS_API_KEY` (optional override: `POLLINATIONS_VIDEO_MODEL=wan,seedance,ltx-2,veo`)
- `FAL_KEY` (optional overrides: `FAL_VIDEO_MODEL`, `FAL_I2V_MODEL`)
- `HF_TOKEN` (optional overrides: `HF_VIDEO_MODEL`, `HF_I2V_MODEL`, `HF_VIDEO_PROVIDER=auto`)

### Optional Prompt Director
- `GROQ_API_KEY` (optional override: `GROQ_MODEL=openai/gpt-oss-120b`)

## Setup
1. **Supabase**: Run `supabase_schema.sql` in SQL Editor and create a **Public** Storage bucket named `videos`.
2. **Backend (Render)**: Deploy `backend/Dockerfile` as a Web Service (includes FFmpeg) with the environment variables above.
3. **Frontend (Vercel / Netlify / Vite)**: Set `VITE_API_BASE_URL` to your deployed backend URL, then run `npm install && npm run build`.