import React, { useState, useEffect, useRef } from "react";
import {
  Sparkles,
  Film,
  Play,
  Download,
  Loader2,
  Move,
  Wand2,
  Clock,
  CheckCircle2,
  AlertCircle,
  Layers,
  BookOpen,
  Clapperboard,
} from "lucide-react";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000").replace(/\/$/, "");
const XFADE_OVERLAP_SECONDS = 0.5;

const ART_STYLES = [
  "cinematic anime",
  "studio ghibli watercolor",
  "cyberpunk neon 3D",
  "pixar stylized 3D",
  "dark fantasy oil painting",
];

const CAMERA_MOTIONS = [
  { id: "auto", label: "Auto AI Object Motion" },
  { id: "organic_sway", label: "Organic Wind & Plant Sway" },
  { id: "subject_float", label: "2.5D Hero Subject Float" },
  { id: "water_ripple", label: "Fluid Water & Glow Ripple" },
  { id: "character_breathe", label: "Character Breathing Pulse" },
  { id: "parallax_drift", label: "2.5D Depth Parallax Shift" },
];

const TRANSITION_EFFECTS = [
  { id: "auto", label: "Auto AI Atmosphere" },
  { id: "fireflies", label: "Glowing Fireflies + Light Sweep" },
  { id: "bubbles", label: "Rising Underwater Bubbles" },
  { id: "rain", label: "Atmospheric Depth Rain" },
  { id: "embers", label: "Warm Rising Embers + Bloom" },
  { id: "petals", label: "Drifting Blossom Petals" },
  { id: "snow", label: "Soft Falling Snow" },
  { id: "focus_pull", label: "Cinema Rack Focus Pull" },
  { id: "bloom_fade", label: "Anamorphic Bloom Fade" },
  { id: "light_leak", label: "Golden Light Leak Sweep" },
  { id: "iris_reveal", label: "Aperture Iris Reveal" },
];

const SCENE_TRANSITIONS = [
  { id: "auto", label: "Auto AI Transition" },
  { id: "fade", label: "Cross Fade" },
  { id: "dissolve", label: "Soft Dissolve" },
  { id: "smoothleft", label: "Smooth Slide Left" },
  { id: "smoothright", label: "Smooth Slide Right" },
  { id: "wipeleft", label: "Cinema Wipe Left" },
  { id: "wiperight", label: "Cinema Wipe Right" },
  { id: "fadeblack", label: "Fade Through Black" },
  { id: "circleopen", label: "Iris Circle Open" },
];

const SAMPLE_PROMPTS = [
  "A tiny glowing spirit sitting beside a luminous sprout inside a glass terrarium at night",
  "A lone samurai standing on a misty mountain ridge under a giant golden moon",
  "Cozy futuristic ramen shop in a rainy neon Tokyo alley with warm steam rising",
];

const STORY_SAMPLE_PROMPTS = [
  "A tiny glowing lantern spirit wakes inside an ancient mossy shrine at dusk, drifts across a misty river filled with floating fireflies, and discovers a towering blooming crystal tree under the starlit sky.",
  "A young fox courier leaves a cozy sunlit bakery with a warm parcel, races through a rainy neon Tokyo alley reflecting lanterns on wet cobblestones, and delivers the glowing gift on a quiet rooftop overlooking the city.",
  "A lone clockwork diver descends beside shimmering coral arches and rising bubbles, discovers a sunken library illuminated by bioluminescent jellyfish, and awakens a floating golden astrolabe in the central hall.",
];

export default function App() {
  const [prompt, setPrompt] = useState(SAMPLE_PROMPTS[0]);
  const [style, setStyle] = useState(ART_STYLES[0]);
  const [numFrames, setNumFrames] = useState(4);
  const [motionType, setMotionType] = useState("auto");
  const [transitionEffect, setTransitionEffect] = useState("auto");
  const [sceneCount, setSceneCount] = useState(1);
  const [sceneTransition, setSceneTransition] = useState("fade");

  const [job, setJob] = useState(null);
  const [history, setHistory] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [elapsedSeconds, setElapsedSeconds] = useState(0);

  const pollRef = useRef(null);
  const timerRef = useRef(null);

  const fetchHistory = async () => {
    try {
      const res = await fetch(`${API_BASE_URL}/api/history`);
      if (res.ok) {
        const data = await res.json();
        setHistory(data.jobs || []);
      }
    } catch (_) {}
  };

  useEffect(() => {
    fetchHistory();
    return () => {
      clearInterval(pollRef.current);
      clearInterval(timerRef.current);
    };
  }, []);

  const startPolling = (jobId) => {
    clearInterval(pollRef.current);
    clearInterval(timerRef.current);
    setElapsedSeconds(0);

    timerRef.current = setInterval(() => {
      setElapsedSeconds((prev) => prev + 1);
    }, 1000);

    pollRef.current = setInterval(async () => {
      try {
        const res = await fetch(`${API_BASE_URL}/api/status/${jobId}`);
        if (!res.ok) return;
        const data = await res.json();
        setJob(data);

        if (data.status === "completed" || data.status === "failed") {
          clearInterval(pollRef.current);
          clearInterval(timerRef.current);
          setLoading(false);
          fetchHistory();
        }
      } catch (_) {}
    }, 2000);
  };

  const isStoryMode = sceneCount > 1;
  const perSceneSeconds = (numFrames * 15) / 24;
  const totalDurationSeconds = isStoryMode
    ? sceneCount * perSceneSeconds - (sceneCount - 1) * XFADE_OVERLAP_SECONDS
    : perSceneSeconds;

  const isDisplayedJobStory =
    Array.isArray(job?.frame_prompts) &&
    job.frame_prompts.some((note) => typeof note === "string" && note.includes(" — "));

  const handleModeChange = (nextCount) => {
    setSceneCount(nextCount);
    if (nextCount > 1 && SAMPLE_PROMPTS.includes(prompt)) {
      setPrompt(STORY_SAMPLE_PROMPTS[0]);
    } else if (nextCount === 1 && STORY_SAMPLE_PROMPTS.includes(prompt)) {
      setPrompt(SAMPLE_PROMPTS[0]);
    }
  };

  const handleInspireMe = () => {
    const bank = isStoryMode ? STORY_SAMPLE_PROMPTS : SAMPLE_PROMPTS;
    const currentIdx = bank.indexOf(prompt);
    setPrompt(bank[(currentIdx + 1) % bank.length]);
  };

  const handleGenerate = async (e) => {
    e.preventDefault();
    if (!prompt.trim() || loading) return;

    setLoading(true);
    setError("");
    setJob({
      status: "queued",
      progress: 8,
      status_message: isStoryMode
        ? `Initializing ${sceneCount}-scene story pipeline...`
        : "Initializing 2.5D object motion pipeline...",
      frame_prompts: [],
    });

    try {
      const res = await fetch(`${API_BASE_URL}/api/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          prompt: prompt.trim(),
          style,
          num_frames: numFrames,
          motion_type: motionType,
          transition_effect: transitionEffect,
          scene_count: sceneCount,
          scene_transition: sceneTransition,
        }),
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Server error (${res.status})`);
      }

      const data = await res.json();
      startPolling(data.job_id);
    } catch (err) {
      setError(err.message || "Failed to connect to backend.");
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#09090b] text-zinc-100 selection:bg-violet-500/30">
      {/* Top Navbar */}
      <header className="border-b border-zinc-800/80 bg-zinc-950/80 backdrop-blur-md sticky top-0 z-20">
        <div className="max-w-6xl mx-auto px-5 h-16 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-violet-500 to-fuchsia-600 flex items-center justify-center shadow-lg shadow-violet-500/20">
              <Film className="w-5 h-5 text-white" />
            </div>
            <div>
              <h1 className="font-semibold tracking-tight text-base leading-none">FrameFlow Studio</h1>
              <p className="text-[11px] text-zinc-400 mt-1">2.5D Object & Mesh-Warp Engine</p>
            </div>
          </div>

          <div className="flex items-center gap-2 text-xs text-emerald-400 bg-emerald-500/10 border border-emerald-500/20 px-3 py-1.5 rounded-full">
            <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
            24 FPS Zero-Flicker Active
          </div>
        </div>
      </header>

      <main className="max-w-6xl mx-auto px-5 py-8 grid grid-cols-1 lg:grid-cols-12 gap-8">
        {/* Left Controls Panel */}
        <form onSubmit={handleGenerate} className="lg:col-span-5 space-y-5">
          <div className="bg-zinc-900/70 border border-zinc-800 rounded-2xl p-5 space-y-5 shadow-xl">
            {/* Generation Mode Toggle */}
            <div>
              <label className="flex items-center gap-1.5 text-xs font-medium uppercase tracking-wider text-zinc-400 mb-2">
                <BookOpen className="w-3.5 h-3.5 text-violet-400" />
                Generation Mode
              </label>
              <div className="grid grid-cols-3 gap-1.5 bg-zinc-950 p-1 rounded-xl border border-zinc-800">
                {[
                  { count: 1, label: "Single Shot" },
                  { count: 2, label: "2 Scenes" },
                  { count: 3, label: "3 Scenes" },
                ].map((opt) => (
                  <button
                    key={opt.count}
                    type="button"
                    onClick={() => handleModeChange(opt.count)}
                    className={`py-2 px-2 rounded-lg text-xs font-medium transition cursor-pointer ${
                      sceneCount === opt.count
                        ? "bg-gradient-to-r from-violet-600 to-fuchsia-600 text-white shadow-md shadow-violet-600/20"
                        : "text-zinc-400 hover:text-zinc-200"
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
              {isStoryMode && (
                <p className="text-[11px] text-zinc-500 mt-1.5">
                  Splits your story into {sceneCount} cohesive 2.5D scenes stitched sequentially via FFmpeg xfade (&lt;512 MB RAM).
                </p>
              )}
            </div>

            <div>
              <div className="flex items-center justify-between mb-2">
                <label className="text-xs font-medium uppercase tracking-wider text-zinc-400">
                  {isStoryMode ? "Story Outline" : "Scene Prompt"}
                </label>
                <button
                  type="button"
                  onClick={handleInspireMe}
                  className="text-xs text-violet-400 hover:text-violet-300 transition cursor-pointer"
                >
                  Inspire me
                </button>
              </div>
              <textarea
                rows={isStoryMode ? 4 : 3}
                maxLength={1200}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder={
                  isStoryMode
                    ? "Describe a short story with a beginning, middle, and ending..."
                    : "Describe your animated scene..."
                }
                className="w-full bg-zinc-950 border border-zinc-800 rounded-xl p-3.5 text-sm text-zinc-100 placeholder-zinc-500 focus:outline-none focus:border-violet-500 transition resize-none"
              />
              {isStoryMode && (
                <div className="text-right text-[11px] text-zinc-500 mt-1">
                  {prompt.length}/1200
                </div>
              )}
            </div>

            {/* Art Style */}
            <div>
              <label className="block text-xs font-medium uppercase tracking-wider text-zinc-400 mb-2">
                Visual Style
              </label>
              <div className="flex flex-wrap gap-2">
                {ART_STYLES.map((s) => (
                  <button
                    key={s}
                    type="button"
                    onClick={() => setStyle(s)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-medium capitalize transition ${
                      style === s
                        ? "bg-violet-600 text-white shadow-md shadow-violet-600/25"
                        : "bg-zinc-950 text-zinc-400 border border-zinc-800 hover:border-zinc-700"
                    }`}
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>

            {/* Object Motion & Transition Effect */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
              <div>
                <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-400 mb-1.5">
                  <Move className="w-3.5 h-3.5 text-violet-400" />
                  Object Motion
                </label>
                <select
                  value={motionType}
                  onChange={(e) => setMotionType(e.target.value)}
                  className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2.5 text-xs text-zinc-200 focus:outline-none focus:border-violet-500"
                >
                  {CAMERA_MOTIONS.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.label}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-400 mb-1.5">
                  <Wand2 className="w-3.5 h-3.5 text-fuchsia-400" />
                  Atmosphere & Effect
                </label>
                <select
                  value={transitionEffect}
                  onChange={(e) => setTransitionEffect(e.target.value)}
                  className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2.5 text-xs text-zinc-200 focus:outline-none focus:border-violet-500"
                >
                  {TRANSITION_EFFECTS.map((ef) => (
                    <option key={ef.id} value={ef.id}>
                      {ef.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {/* Scene Transition (Story Mode only) */}
            {isStoryMode && (
              <div>
                <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-400 mb-1.5">
                  <Clapperboard className="w-3.5 h-3.5 text-emerald-400" />
                  Scene Cut Transition (FFmpeg xfade • 0.5s)
                </label>
                <select
                  value={sceneTransition}
                  onChange={(e) => setSceneTransition(e.target.value)}
                  className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2.5 text-xs text-zinc-200 focus:outline-none focus:border-violet-500"
                >
                  {SCENE_TRANSITIONS.map((tr) => (
                    <option key={tr.id} value={tr.id}>
                      {tr.label}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {/* Duration / Frame Count Slider */}
            <div>
              <div className="flex items-center justify-between text-xs mb-1.5">
                <span className="text-zinc-400 font-medium">
                  {isStoryMode ? "Per-Scene Duration (24 FPS)" : "Clip Duration (24 FPS)"}
                </span>
                <span className="text-violet-400 font-semibold">
                  {perSceneSeconds.toFixed(1)}s ({numFrames * 15}f)
                  {isStoryMode ? ` • Total ~${totalDurationSeconds.toFixed(1)}s` : ""}
                </span>
              </div>
              <input
                type="range"
                min={3}
                max={6}
                value={numFrames}
                onChange={(e) => setNumFrames(Number(e.target.value))}
                className="w-full accent-violet-500 cursor-pointer"
              />
            </div>

            <button
              type="submit"
              disabled={loading || !prompt.trim()}
              className="w-full py-3.5 px-4 rounded-xl bg-gradient-to-r from-violet-600 to-fuchsia-600 hover:from-violet-500 hover:to-fuchsia-500 disabled:opacity-50 font-semibold text-sm text-white flex items-center justify-center gap-2 shadow-lg shadow-violet-600/25 transition cursor-pointer"
            >
              {loading ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  {isStoryMode
                    ? `Rendering Story (${elapsedSeconds}s)...`
                    : `Animating Objects (${elapsedSeconds}s)...`}
                </>
              ) : (
                <>
                  <Sparkles className="w-4 h-4" />
                  {isStoryMode
                    ? `Generate ${sceneCount}-Scene Story`
                    : "Generate Animated Video"}
                </>
              )}
            </button>
          </div>
        </form>

        {/* Right Preview & Timeline Panel */}
        <div className="lg:col-span-7 space-y-6">
          <div className="bg-zinc-900/70 border border-zinc-800 rounded-2xl overflow-hidden shadow-xl">
            <div className="aspect-video bg-zinc-950 flex items-center justify-center relative">
              {job?.status === "completed" && job?.video_url ? (
                <video
                  key={job.video_url}
                  src={job.video_url}
                  controls
                  autoPlay
                  loop
                  muted
                  playsInline
                  className="w-full h-full object-contain"
                />
              ) : loading || (job && job.status !== "failed") ? (
                <div className="text-center px-6 max-w-md space-y-4">
                  <div className="w-12 h-12 rounded-2xl bg-violet-500/10 border border-violet-500/20 flex items-center justify-center mx-auto">
                    <Loader2 className="w-6 h-6 text-violet-400 animate-spin" />
                  </div>
                  <div>
                    <p className="text-sm font-medium text-zinc-200">{job?.status_message}</p>
                    <p className="text-xs text-zinc-500 mt-1 flex items-center justify-center gap-1.5">
                      <Clock className="w-3.5 h-3.5" /> Elapsed: {elapsedSeconds}s
                    </p>
                  </div>
                  <div className="w-full bg-zinc-800 h-2 rounded-full overflow-hidden">
                    <div
                      className="bg-gradient-to-r from-violet-500 to-fuchsia-500 h-full transition-all duration-500"
                      style={{ width: `${job?.progress || 10}%` }}
                    />
                  </div>
                </div>
              ) : error || job?.status === "failed" ? (
                <div className="text-center px-6 max-w-md space-y-2">
                  <AlertCircle className="w-8 h-8 text-rose-400 mx-auto" />
                  <p className="text-sm font-semibold text-rose-300">Render Interrupted</p>
                  <p className="text-xs text-zinc-400 break-words">{error || job?.error_message}</p>
                </div>
              ) : (
                <div className="text-center px-6 space-y-2">
                  <Play className="w-10 h-10 text-zinc-700 mx-auto" />
                  <p className="text-sm text-zinc-400">Your 24 FPS 2.5D animation will preview here</p>
                </div>
              )}
            </div>

            {/* Action Bar & Keyframe Notes */}
            <div className="p-4 border-t border-zinc-800/80 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-xs text-zinc-400">
                <Layers className="w-4 h-4 text-violet-400" />
                <span>
                  768×512 • H.264 MP4 • 24 FPS
                  {isDisplayedJobStory ? ` • ${job.frame_prompts.length}-Scene Story` : ""}
                </span>
              </div>

              {job?.status === "completed" && job?.video_url && (
                <a
                  href={job.video_url}
                  download={isDisplayedJobStory ? "frameflow-story.mp4" : "frameflow-animation.mp4"}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-zinc-800 hover:bg-zinc-700 text-xs font-medium text-zinc-100 transition"
                >
                  <Download className="w-3.5 h-3.5" />
                  Download MP4
                </a>
              )}
            </div>

            {Array.isArray(job?.frame_prompts) && job.frame_prompts.length > 0 && (
              <div
                className={`px-4 pb-4 grid grid-cols-1 gap-2.5 ${
                  job.frame_prompts.length === 2 ? "sm:grid-cols-2" : "sm:grid-cols-3"
                }`}
              >
                {job.frame_prompts.map((note, idx) => (
                  <div
                    key={idx}
                    className="bg-zinc-950/90 border border-zinc-800/80 rounded-xl p-2.5 text-[11px] text-zinc-400"
                  >
                    <span className="text-violet-400 font-semibold block mb-0.5">
                      {isDisplayedJobStory ? `Scene ${idx + 1}` : `Keyframe ${idx + 1}`}
                    </span>
                    {note}
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Recent Generations */}
          {history.length > 0 && (
            <div className="space-y-3">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                Recent Studio Renders
              </h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {history.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => item.video_url && setJob(item)}
                    className="text-left bg-zinc-900/60 hover:bg-zinc-900 border border-zinc-800/80 rounded-xl p-3 transition flex items-start justify-between gap-3 cursor-pointer"
                  >
                    <div className="min-w-0">
                      <p className="text-xs font-medium text-zinc-200 truncate">{item.prompt}</p>
                      <p className="text-[11px] text-zinc-500 mt-1 capitalize">{item.style}</p>
                    </div>
                    {item.status === "completed" ? (
                      <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                    ) : (
                      <AlertCircle className="w-4 h-4 text-zinc-600 shrink-0 mt-0.5" />
                    )}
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
