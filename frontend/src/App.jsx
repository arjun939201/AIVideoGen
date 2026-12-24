import React, { useState, useEffect } from "react";
import {
  Film,
  Sparkles,
  Download,
  Loader2,
  Layers,
  CheckCircle2,
  AlertCircle,
  Play,
  Wand2,
  Clock,
} from "lucide-react";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

const STYLES = [
  { id: "cinematic anime", label: "Cinematic Anime" },
  { id: "3d pixar style animation", label: "3D Stylized" },
  { id: "cyberpunk neon illustration", label: "Cyberpunk Neon" },
  { id: "studio ghibli watercolor", label: "Watercolor 2D" },
  { id: "photorealistic film still", label: "Photorealistic" },
];

const SAMPLE_PROMPTS = [
  "A small glowing robot watering a bioluminescent flower in a dark glass terrarium",
  "A lone samurai standing on a wooden bridge as cherry blossom petals drift past in slow motion",
  "A futuristic hovercar gliding through a rainy Tokyo alleyway with neon reflections",
];

export default function App() {
  const [prompt, setPrompt] = useState("");
  const [style, setStyle] = useState(STYLES[0].id);
  const [numFrames, setNumFrames] = useState(4);
  const [currentJob, setCurrentJob] = useState(null);
  const [history, setHistory] = useState([]);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    fetchHistory();
  }, []);

  useEffect(() => {
    if (!currentJob || currentJob.status === "completed" || currentJob.status === "failed") {
      return;
    }

    const interval = setInterval(async () => {
      try {
        const res = await fetch(`${API_BASE}/api/jobs/${currentJob.id}`);
        if (!res.ok) return;
        const updated = await res.json();
        setCurrentJob(updated);

        if (updated.status === "completed" || updated.status === "failed") {
          fetchHistory();
        }
      } catch (err) {
        console.error("Polling error:", err);
      }
    }, 2500);

    return () => clearInterval(interval);
  }, [currentJob]);

  async function fetchHistory() {
    try {
      const res = await fetch(`${API_BASE}/api/jobs?limit=8`);
      if (res.ok) {
        const data = await res.json();
        setHistory(data);
      }
    } catch (err) {
      console.error("Failed to fetch history:", err);
    }
  }

  async function handleGenerate(e) {
    e.preventDefault();
    if (!prompt.trim() || isSubmitting) return;

    setError("");
    setIsSubmitting(true);

    try {
      const res = await fetch(`${API_BASE}/api/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          prompt: prompt.trim(),
          style,
          num_frames: numFrames,
        }),
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || "Failed to start generation.");
      }

      const data = await res.json();
      setCurrentJob({
        id: data.job_id,
        prompt: prompt.trim(),
        style,
        status: "queued",
        progress: 5,
        status_message: "Initializing pipeline...",
        frame_prompts: [],
      });
    } catch (err) {
      setError(err.message);
    } finally {
      setIsSubmitting(false);
    }
  }

  const isBusy =
    isSubmitting ||
    (currentJob && (currentJob.status === "queued" || currentJob.status === "processing"));

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      {/* Header */}
      <header className="border-b border-slate-800/80 bg-slate-950/80 backdrop-blur-md sticky top-0 z-20">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-indigo-500 to-violet-600 flex items-center justify-center shadow-lg shadow-indigo-500/20">
              <Film className="w-5 h-5 text-white" />
            </div>
            <div>
              <h1 className="font-bold text-lg tracking-tight text-white leading-none">
                FrameFlow <span className="text-indigo-400">AI</span>
              </h1>
              <p className="text-xs text-slate-400 mt-0.5">
                Groq Storyboard + Keyframe Interpolation Engine
              </p>
            </div>
          </div>

          <div className="hidden sm:flex items-center gap-2 text-xs text-slate-400 bg-slate-900 border border-slate-800 px-3 py-1.5 rounded-full">
            <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
            Silent Visual Pipeline v1.0
          </div>
        </div>
      </header>

      {/* Main Studio Workspace */}
      <main className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 py-8 grid grid-cols-1 lg:grid-cols-12 gap-8">
        {/* Left Control Panel */}
        <div className="lg:col-span-5 space-y-6">
          <form
            onSubmit={handleGenerate}
            className="bg-slate-900/70 border border-slate-800 rounded-2xl p-6 space-y-5 shadow-xl"
          >
            <div>
              <label className="block text-sm font-medium text-slate-200 mb-2">
                Scene Description
              </label>
              <textarea
                rows={4}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="Describe a character and a continuous action..."
                className="w-full rounded-xl bg-slate-950 border border-slate-800 px-4 py-3 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500 transition"
                disabled={isBusy}
              />
              <div className="mt-2 flex flex-wrap gap-1.5">
                {SAMPLE_PROMPTS.map((sample, idx) => (
                  <button
                    key={idx}
                    type="button"
                    onClick={() => setPrompt(sample)}
                    disabled={isBusy}
                    className="text-[11px] text-slate-400 hover:text-indigo-300 bg-slate-950/90 hover:bg-slate-800 border border-slate-800 px-2.5 py-1 rounded-lg transition truncate max-w-full"
                  >
                    <Wand2 className="w-3 h-3 inline mr-1 text-indigo-400" />
                    Sample {idx + 1}
                  </button>
                ))}
              </div>
            </div>

            {/* Art Style Selector */}
            <div>
              <label className="block text-sm font-medium text-slate-200 mb-2">
                Visual Style
              </label>
              <div className="grid grid-cols-2 gap-2">
                {STYLES.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    disabled={isBusy}
                    onClick={() => setStyle(item.id)}
                    className={`px-3 py-2 rounded-xl text-xs font-medium border text-left transition ${
                      style === item.id
                        ? "bg-indigo-600/20 border-indigo-500 text-indigo-200"
                        : "bg-slate-950 border-slate-800 text-slate-400 hover:border-slate-700"
                    }`}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Keyframes Slider */}
            <div>
              <div className="flex justify-between text-sm mb-1.5">
                <span className="font-medium text-slate-200 flex items-center gap-1.5">
                  <Layers className="w-4 h-4 text-indigo-400" />
                  Keyframes Count
                </span>
                <span className="text-indigo-400 font-semibold">{numFrames} frames</span>
              </div>
              <input
                type="range"
                min={3}
                max={6}
                value={numFrames}
                disabled={isBusy}
                onChange={(e) => setNumFrames(Number(e.target.value))}
                className="w-full accent-indigo-500 cursor-pointer"
              />
              <div className="flex justify-between text-[11px] text-slate-500 mt-1">
                <span>3 frames (Fast)</span>
                <span>6 frames (Longer action)</span>
              </div>
            </div>

            {error && (
              <div className="p-3 rounded-xl bg-red-950/50 border border-red-800/70 text-red-300 text-xs flex items-start gap-2">
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{error}</span>
              </div>
            )}

            <button
              type="submit"
              disabled={isBusy || !prompt.trim()}
              className="w-full py-3.5 px-4 rounded-xl font-semibold text-sm bg-gradient-to-r from-indigo-600 to-violet-600 hover:from-indigo-500 hover:to-violet-500 disabled:opacity-50 disabled:cursor-not-allowed text-white shadow-lg shadow-indigo-600/25 flex items-center justify-center gap-2 transition"
            >
              {isBusy ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  Generating Animation...
                </>
              ) : (
                <>
                  <Sparkles className="w-4 h-4" />
                  Generate Animated Video
                </>
              )}
            </button>
          </form>
        </div>

        {/* Right Preview & Storyboard Stage */}
        <div className="lg:col-span-7 space-y-6">
          {/* Video Monitor */}
          <div className="bg-slate-900/70 border border-slate-800 rounded-2xl overflow-hidden shadow-xl">
            <div className="aspect-video bg-slate-950 relative flex items-center justify-center">
              {currentJob?.status === "completed" && currentJob?.video_url ? (
                <video
                  key={currentJob.video_url}
                  src={currentJob.video_url}
                  controls
                  autoPlay
                  loop
                  muted
                  playsInline
                  className="w-full h-full object-contain bg-black"
                />
              ) : currentJob && (currentJob.status === "queued" || currentJob.status === "processing") ? (
                <div className="p-8 max-w-md w-full text-center space-y-4">
                  <div className="w-12 h-12 rounded-2xl bg-indigo-500/10 border border-indigo-500/30 flex items-center justify-center mx-auto">
                    <Loader2 className="w-6 h-6 text-indigo-400 animate-spin" />
                  </div>
                  <div>
                    <p className="text-sm font-medium text-white">
                      {currentJob.status_message || "Processing frames..."}
                    </p>
                    <p className="text-xs text-slate-400 mt-1">
                      Groq + FLUX + FFmpeg Interpolation
                    </p>
                  </div>
                  <div className="w-full bg-slate-800 rounded-full h-2 overflow-hidden">
                    <div
                      className="bg-gradient-to-r from-indigo-500 to-violet-500 h-full transition-all duration-500"
                      style={{ width: `${currentJob.progress || 10}%` }}
                    />
                  </div>
                  <p className="text-xs font-mono text-indigo-400">{currentJob.progress || 10}%</p>
                </div>
              ) : currentJob?.status === "failed" ? (
                <div className="p-6 text-center max-w-md space-y-2">
                  <AlertCircle className="w-8 h-8 text-red-400 mx-auto" />
                  <p className="text-sm font-medium text-red-300">Video Generation Failed</p>
                  <p className="text-xs text-slate-400">{currentJob.error_message}</p>
                </div>
              ) : (
                <div className="text-center p-8 space-y-2">
                  <Film className="w-10 h-10 text-slate-700 mx-auto" />
                  <p className="text-sm text-slate-400">
                    Enter a scene prompt on the left to render your first animated clip
                  </p>
                </div>
              )}
            </div>

            {/* Action Bar below Player */}
            {currentJob?.status === "completed" && currentJob?.video_url && (
              <div className="px-6 py-4 bg-slate-900 border-t border-slate-800 flex items-center justify-between gap-4">
                <div className="flex items-center gap-2 text-xs text-emerald-400">
                  <CheckCircle2 className="w-4 h-4" />
                  <span>24 FPS Interpolated MP4 Ready</span>
                </div>
                <a
                  href={currentJob.video_url}
                  download={`frameflow-${currentJob.id.slice(0, 8)}.mp4`}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-medium text-white transition"
                >
                  <Download className="w-3.5 h-3.5" />
                  Download MP4
                </a>
              </div>
            )}
          </div>

          {/* Groq Storyboard Keyframe Prompts */}
          {currentJob?.frame_prompts?.length > 0 && (
            <div className="bg-slate-900/70 border border-slate-800 rounded-2xl p-5 space-y-3">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Groq Director Storyboard Prompts
              </h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {currentJob.frame_prompts.map((fp, i) => (
                  <div
                    key={i}
                    className="p-3 rounded-xl bg-slate-950 border border-slate-800/80 text-xs text-slate-300"
                  >
                    <span className="text-indigo-400 font-semibold block mb-1">
                      Keyframe {i + 1}
                    </span>
                    <p className="line-clamp-3 leading-relaxed text-slate-400">{fp}</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Recent Generations */}
          {history.length > 0 && (
            <div className="space-y-3">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400 flex items-center gap-1.5">
                <Clock className="w-3.5 h-3.5" />
                Recent Generations
              </h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {history.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setCurrentJob(item)}
                    className="p-3.5 rounded-xl bg-slate-900/60 hover:bg-slate-900 border border-slate-800 text-left flex items-center justify-between gap-3 transition group"
                  >
                    <div className="min-w-0">
                      <p className="text-xs font-medium text-slate-200 truncate">
                        {item.prompt}
                      </p>
                      <p className="text-[11px] text-slate-500 mt-0.5 capitalize">
                        {item.style} • {item.status}
                      </p>
                    </div>
                    <div className="w-8 h-8 rounded-lg bg-slate-800 group-hover:bg-indigo-600 flex items-center justify-center shrink-0 transition">
                      <Play className="w-3.5 h-3.5 text-slate-300 group-hover:text-white" />
                    </div>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
