-- Run this in your Supabase SQL Editor

create table if not exists public.video_jobs (
  id uuid primary key default gen_random_uuid(),
  prompt text not null,
  style text not null default 'cinematic anime',
  num_frames integer not null default 4,
  status text not null default 'queued', -- queued, processing, completed, failed
  progress integer not null default 0,
  status_message text default 'Queued for generation...',
  frame_prompts jsonb default '[]'::jsonb,
  video_url text,
  error_message text,
  created_at timestamptz not null default now()
);

-- Safe migration for existing databases created before num_frames was added
alter table public.video_jobs
  add column if not exists num_frames integer not null default 4;

-- Enable Row Level Security (RLS)
alter table public.video_jobs enable row level security;

-- Allow public read access so the frontend can poll job status
create policy "Allow public read access"
  on public.video_jobs for select
  using (true);

-- Note: Service Role Key used by FastAPI bypasses RLS for inserts/updates.
-- Also create a PUBLIC Storage bucket named 'videos' in Supabase Dashboard -> Storage.
