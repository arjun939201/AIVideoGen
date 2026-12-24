import React, { useState, useEffect, useRef } from "react";
import {
  Sparkles, Film, Play, Download, Loader2, Move, Wand2, Clock,
  CheckCircle2, AlertCircle, Layers, BookOpen, Clapperboard, Video, Cpu, Camera,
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

const VIDEO_PROVIDERS = [
  { id: "auto", label: "Auto (Best Available)" },
  { id: "pollinations", label: "Pollinations (Wan / Seedance / Veo)" },
  { id: "fal", label: "fal.ai (Wan 2.6 / LTX-Video)" },
  { id: "huggingface", label: "Hugging Face (Wan 2.2 / LTX)" },
];

const CAMERA_DIRECTIONS = [
  { id: "auto", label: "Auto AI Direction" },
  { id: "tracking_shot", label: "Smooth Tracking Shot" },
  { id: "dolly_in", label: "Slow Cinematic Dolly In" },
  { id: "orbit", label: "Sweeping Orbital Arc" },
  { id: "aerial_pan", label: "Aerial Drone Pan" },
  { id: "handheld_action", label: "Dynamic Handheld Action" },
  { id: "static_drama", label: "Static Tripod + Subject Motion" },
];

const ASPECT_RATIOS = [
  { id: "16:9", label: "16:9", sub: "Landscape" },
  { id: "9:16", label: "9:16", sub: "Vertical" },
  { id: "1:1", label: "1:1", sub: "Square" },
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
  "A glowing fox spirit sprinting across stepping stones over a lantern-lit river at dusk as fireflies scatter and ripples spread across the water",
  "A samurai unsheathing a katana on a windy bamboo ridge as storm clouds sweep past a giant golden moon and cherry petals swirl",
  "A chef tossing flaming noodles inside a bustling rainy neon Tokyo ramen stall while steam curls upward and traffic streaks past",
];

const STORY_SAMPLE_PROMPTS = [
  "A tiny glowing lantern spirit wakes inside an ancient mossy shrine at dusk, flies across a misty river surrounded by drifting fireflies, and awakens a towering crystal tree blooming beneath the stars.",
  "A young fox courier dashes out of a sunlit bakery with a warm parcel, races through a rainy neon Tokyo alley splashing through lantern reflections, and delivers the glowing gift on a quiet rooftop.",
  "A clockwork diver descends past swaying coral arches and rising bubbles, swims into a sunken library lit by drifting jellyfish, and activates a spinning golden astrolabe.",
];

export default function App() {
  const [engine, setEngine] = useState("ai_video");
  const [videoProvider, setVideoProvider] = useState("auto");
  const [cameraDirection, setCameraDirection] = useState("auto");
  const [aspectRatio, setAspectRatio] = useState("16:9");
  const [durationSeconds, setDurationSeconds] = useState(5);
  const [useContinuity, setUseContinuity] = useState(false);

  const [prompt, setPrompt] = useState(SAMPLE_PROMPTS[0]);
  const [style, setStyle] = useState(ART_STYLES[0]);
  const [numFrames, setNumFrames] = useState(4);
  const [motionType, setMotionType] = useState("auto");
  const [transitionEffect, setTransitionEffect] = useState("auto");
  const [sceneCount, setSceneCount] = useState(1);
  const [sceneTransition, setSceneTransition] = useState("fade");

  const [capabilities, setCapabilities] = useState(null);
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
      if (res.ok) setHistory((await res.json()).jobs || []);
    } catch (_) {}
  };

  const fetchCapabilities = async () => {
    try {
      const res = await fetch(`${API_BASE_URL}/api/capabilities`);
      if (res.ok) setCapabilities(await res.json());
    } catch (_) {}
  };

  useEffect(() => {
    fetchCapabilities();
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
    timerRef.current = setInterval(() => setElapsedSeconds((p) => p + 1), 1000);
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

  const isRealVideo = engine === "ai_video";
  const isStoryMode = sceneCount > 1;
  const perSceneSeconds = isRealVideo ? durationSeconds : (numFrames * 15) / 24;
  const totalDurationSeconds = isStoryMode
    ? sceneCount * perSceneSeconds - (sceneCount - 1) * XFADE_OVERLAP_SECONDS
    : perSceneSeconds;

  const isDisplayedJobStory =
    Array.isArray(job?.frame_prompts) &&
    job.frame_prompts.some((n) => typeof n === "string" && n.includes(" \u2014 "));

  const realVideoReady = capabilities ? Boolean(capabilities.real_video_ready) : null;
  const configuredProviders = capabilities?.configured_providers || [];

  const handleModeChange = (nextCount) => {
    setSceneCount(nextCount);
    if (nextCount > 1 && SAMPLE_PROMPTS.includes(prompt)) setPrompt(STORY_SAMPLE_PROMPTS[0]);
    else if (nextCount === 1 && STORY_SAMPLE_PROMPTS.includes(prompt)) setPrompt(SAMPLE_PROMPTS[0]);
  };

  const handleInspireMe = () => {
    const bank = isStoryMode ? STORY_SAMPLE_PROMPTS : SAMPLE_PROMPTS;
    setPrompt(bank[(bank.indexOf(prompt) + 1) % bank.length]);
  };

  const handleGenerate = async (e) => {
    e.preventDefault();
    if (!prompt.trim() || loading) return;
    setLoading(true);
    setError("");
    setJob({
      status: "queued",
      progress: 8,
      status_message: isRealVideo
        ? (isStoryMode ? `Initializing ${sceneCount}-scene real AI video story...` : "Initializing real AI video generation...")
        : (isStoryMode ? `Initializing ${sceneCount}-scene 2.5D story...` : "Initializing 2.5D motion pipeline..."),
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
          engine,
          video_provider: videoProvider,
          duration_seconds: durationSeconds,
          aspect_ratio: aspectRatio,
          camera_direction: cameraDirection,
          use_continuity: useContinuity,
        }),
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `Server error (${res.status})`);
      }
      startPolling((await res.json()).job_id);
    } catch (err) {
      setError(err.message || "Failed to connect to backend.");
      setLoading(false);
    }
  };

  const previewMeta = isRealVideo
    ? `${aspectRatio === "9:16" ? "480\u00d7832" : aspectRatio === "1:1" ? "640\u00d7640" : "832\u00d7480"} \u2022 H.264 MP4 \u2022 24 FPS`
    : "768\u00d7512 \u2022 H.264 MP4 \u2022 24 FPS";

  return (
    <div className="min-h-screen bg-[#09090b] text-zinc-100 selection:bg-violet-500/30">
      <header className="border-b border-zinc-800/80 bg-zinc-950/80 backdrop-blur-md sticky top-0 z-20">
        <div className="max-w-6xl mx-auto px-5 h-16 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-violet-500 to-fuchsia-600 flex items-center justify-center shadow-lg shadow-violet-500/20">
              <Film className="w-5 h-5 text-white" />
            </div>
            <div>
              <h1 className="font-semibold tracking-tight text-base leading-none">FrameFlow Studio</h1>
              <p className="text-[11px] text-zinc-400 mt-1">
                {isRealVideo ? "Real AI Video Generation Engine" : "2.5D Legacy Parallax Engine"}
              </p>
            </div>
          </div>

          {realVideoReady === false ? (
            <div className="flex items-center gap-2 text-xs text-amber-300 bg-amber-500/10 border border-amber-500/25 px-3 py-1.5 rounded-full">
              <AlertCircle className="w-3.5 h-3.5" />
              Add POLLINATIONS_API_KEY, FAL_KEY, or HF_TOKEN
            </div>
          ) : (
            <div className="flex items-center gap-2 text-xs text-emerald-400 bg-emerald-500/10 border border-emerald-500/20 px-3 py-1.5 rounded-full">
              <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
              {configuredProviders.length > 0
                ? `AI Video Ready (${configuredProviders.join(", ")})`
                : "24 FPS AI Video Studio"}
            </div>
          )}
        </div>
      </header>

      <main className="max-w-6xl mx-auto px-5 py-8 grid grid-cols-1 lg:grid-cols-12 gap-8">
        <form onSubmit={handleGenerate} className="lg:col-span-5 space-y-5">
          <div className="bg-zinc-900/70 border border-zinc-800 rounded-2xl p-5 space-y-5 shadow-xl">
            <div>
              <label className="flex items-center gap-1.5 text-xs font-medium uppercase tracking-wider text-zinc-400 mb-2">
                <Cpu className="w-3.5 h-3.5 text-fuchsia-400" />
                Video Engine
              </label>
              <div className="grid grid-cols-2 gap-1.5 bg-zinc-950 p-1 rounded-xl border border-zinc-800">
                <button
                  type="button"
                  onClick={() => setEngine("ai_video")}
                  className={`py-2 px-2.5 rounded-lg text-xs font-medium transition flex items-center justify-center gap-1.5 cursor-pointer ${
                    isRealVideo ? "bg-gradient-to-r from-violet-600 to-fuchsia-600 text-white shadow-md shadow-violet-600/20" : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  <Video className="w-3.5 h-3.5" /> Real AI Video
                </button>
                <button
                  type="button"
                  onClick={() => setEngine("parallax_25d")}
                  className={`py-2 px-2.5 rounded-lg text-xs font-medium transition flex items-center justify-center gap-1.5 cursor-pointer ${
                    !isRealVideo ? "bg-zinc-800 text-white" : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  <Layers className="w-3.5 h-3.5" /> 2.5D Motion
                </button>
              </div>
              {isRealVideo && realVideoReady === false && (
                <p className="text-[11px] text-amber-300/90 mt-1.5">
                  No real video API key detected on backend yet. Set <code className="text-amber-200">POLLINATIONS_API_KEY</code>, <code className="text-amber-200">FAL_KEY</code>, or <code className="text-amber-200">HF_TOKEN</code> in Render.
                </p>
              )}
            </div>

            <div>
              <label className="flex items-center gap-1.5 text-xs font-medium uppercase tracking-wider text-zinc-400 mb-2">
                <BookOpen className="w-3.5 h-3.5 text-violet-400" />
                Generation Mode
              </label>
              <div className="grid grid-cols-3 gap-1.5 bg-zinc-950 p-1 rounded-xl border border-zinc-800">
                {[{ count: 1, label: "Single Shot" }, { count: 2, label: "2 Scenes" }, { count: 3, label: "3 Scenes" }].map((opt) => (
                  <button
                    key={opt.count}
                    type="button"
                    onClick={() => handleModeChange(opt.count)}
                    className={`py-2 px-2 rounded-lg text-xs font-medium transition cursor-pointer ${
                      sceneCount === opt.count ? "bg-gradient-to-r from-violet-600 to-fuchsia-600 text-white shadow-md shadow-violet-600/20" : "text-zinc-400 hover:text-zinc-200"
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            <div>
              <div className="flex items-center justify-between mb-2">
                <label className="text-xs font-medium uppercase tracking-wider text-zinc-400">
                  {isStoryMode ? "Story Outline" : "Scene Action Prompt"}
                </label>
                <button type="button" onClick={handleInspireMe} className="text-xs text-violet-400 hover:text-violet-300 transition cursor-pointer">
                  Inspire me
                </button>
              </div>
              <textarea
                rows={isStoryMode ? 4 : 3}
                maxLength={1200}
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder={isRealVideo ? "Describe real character movement, action, lighting, and camera motion..." : "Describe your animated scene..."}
                className="w-full bg-zinc-950 border border-zinc-800 rounded-xl p-3.5 text-sm text-zinc-100 placeholder-zinc-500 focus:outline-none focus:border-violet-500 transition resize-none"
              />
            </div>

            <div>
              <label className="block text-xs font-medium uppercase tracking-wider text-zinc-400 mb-2">Visual Style</label>
              <div className="flex flex-wrap gap-2">
                {ART_STYLES.map((s) => (
                  <button
                    key={s}
                    type="button"
                    onClick={() => setStyle(s)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-medium capitalize transition ${
                      style === s ? "bg-violet-600 text-white shadow-md shadow-violet-600/25" : "bg-zinc-950 text-zinc-400 border border-zinc-800 hover:border-zinc-700"
                    }`}
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>

            {isRealVideo ? (
              <>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                  <div>
                    <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-400 mb-1.5">
                      <Video className="w-3.5 h-3.5 text-violet-400" /> AI Video Provider
                    </label>
                    <select
                      value={videoProvider}
                      onChange={(e) => setVideoProvider(e.target.value)}
                      className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2.5 text-xs text-zinc-200 focus:outline-none focus:border-violet-500"
                    >
                      {VIDEO_PROVIDERS.map((p) => {
                        const info = capabilities?.video_providers?.[p.id];
                        const suffix = p.id === "auto" ? "" : info ? (info.configured ? " \u2713" : " (needs key)") : "";
                        return <option key={p.id} value={p.id}>{p.label}{suffix}</option>;
                      })}
                    </select>
                  </div>
                  <div>
                    <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-400 mb-1.5">
                      <Camera className="w-3.5 h-3.5 text-fuchsia-400" /> Camera Direction
                    </label>
                    <select
                      value={cameraDirection}
                      onChange={(e) => setCameraDirection(e.target.value)}
                      className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2.5 text-xs text-zinc-200 focus:outline-none focus:border-violet-500"
                    >
                      {CAMERA_DIRECTIONS.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
                    </select>
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-medium text-zinc-400 mb-1.5">Aspect Ratio</label>
                  <div className="grid grid-cols-3 gap-2">
                    {ASPECT_RATIOS.map((ar) => (
                      <button
                        key={ar.id}
                        type="button"
                        onClick={() => setAspectRatio(ar.id)}
                        className={`py-2 px-2 rounded-xl border text-center transition cursor-pointer ${
                          aspectRatio === ar.id ? "bg-violet-600/20 border-violet-500 text-violet-200" : "bg-zinc-950 border-zinc-800 text-zinc-400 hover:border-zinc-700"
                        }`}
                      >
                        <div className="text-xs font-semibold">{ar.label}</div>
                        <div className="text-[10px] opacity-75">{ar.sub}</div>
                      </button>
                    ))}
                  </div>
                </div>

                {isStoryMode && (
                  <label className="flex items-center gap-2.5 text-xs text-zinc-300 bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2.5 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={useContinuity}
                      onChange={(e) => setUseContinuity(e.target.checked)}
                      className="accent-violet-500 rounded"
                    />
                    <span>Chain scenes via last-frame image-to-video continuity</span>
                  </label>
                )}
              </>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                <div>
                  <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-400 mb-1.5">
                    <Move className="w-3.5 h-3.5 text-violet-400" /> Object Motion
                  </label>
                  <select value={motionType} onChange={(e) => setMotionType(e.target.value)} className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2.5 text-xs text-zinc-200 focus:outline-none focus:border-violet-500">
                    {CAMERA_MOTIONS.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
                  </select>
                </div>
                <div>
                  <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-400 mb-1.5">
                    <Wand2 className="w-3.5 h-3.5 text-fuchsia-400" /> Atmosphere & Effect
                  </label>
                  <select value={transitionEffect} onChange={(e) => setTransitionEffect(e.target.value)} className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2.5 text-xs text-zinc-200 focus:outline-none focus:border-violet-500">
                    {TRANSITION_EFFECTS.map((ef) => <option key={ef.id} value={ef.id}>{ef.label}</option>)}
                  </select>
                </div>
              </div>
            )}

            {isStoryMode && (
              <div>
                <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-400 mb-1.5">
                  <Clapperboard className="w-3.5 h-3.5 text-emerald-400" /> Scene Cut Transition (FFmpeg xfade \u2022 0.5s)
                </label>
                <select value={sceneTransition} onChange={(e) => setSceneTransition(e.target.value)} className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-3 py-2.5 text-xs text-zinc-200 focus:outline-none focus:border-violet-500">
                  {SCENE_TRANSITIONS.map((tr) => <option key={tr.id} value={tr.id}>{tr.label}</option>)}
                </select>
              </div>
            )}

            <div>
              <div className="flex items-center justify-between text-xs mb-1.5">
                <span className="text-zinc-400 font-medium">{isStoryMode ? "Per-Scene Duration" : "Clip Duration"}</span>
                <span className="text-violet-400 font-semibold">
                  {perSceneSeconds.toFixed(1)}s{isStoryMode ? ` \u2022 Total ~${totalDurationSeconds.toFixed(1)}s` : ""}
                </span>
              </div>
              {isRealVideo ? (
                <input type="range" min={3} max={8} value={durationSeconds} onChange={(e) => setDurationSeconds(Number(e.target.value))} className="w-full accent-violet-500 cursor-pointer" />
              ) : (
                <input type="range" min={3} max={6} value={numFrames} onChange={(e) => setNumFrames(Number(e.target.value))} className="w-full accent-violet-500 cursor-pointer" />
              )}
            </div>

            <button
              type="submit"
              disabled={loading || !prompt.trim()}
              className="w-full py-3.5 px-4 rounded-xl bg-gradient-to-r from-violet-600 to-fuchsia-600 hover:from-violet-500 hover:to-fuchsia-500 disabled:opacity-50 font-semibold text-sm text-white flex items-center justify-center gap-2 shadow-lg shadow-violet-600/25 transition cursor-pointer"
            >
              {loading ? (
                <><Loader2 className="w-4 h-4 animate-spin" /> {isRealVideo ? `Generating AI Video (${elapsedSeconds}s)...` : `Rendering 2.5D (${elapsedSeconds}s)...`}</>
              ) : (
                <><Sparkles className="w-4 h-4" /> {isRealVideo ? (isStoryMode ? `Generate ${sceneCount}-Scene AI Story` : "Generate Real AI Video") : (isStoryMode ? `Generate ${sceneCount}-Scene 2.5D Story` : "Generate 2.5D Animation")}</>
              )}
            </button>
          </div>
        </form>

        <div className="lg:col-span-7 space-y-6">
          <div className="bg-zinc-900/70 border border-zinc-800 rounded-2xl overflow-hidden shadow-xl">
            <div className="aspect-video bg-zinc-950 flex items-center justify-center relative">
              {job?.status === "completed" && job?.video_url ? (
                <video key={job.video_url} src={job.video_url} controls autoPlay loop muted playsInline className="w-full h-full object-contain" />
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
                    <div className="bg-gradient-to-r from-violet-500 to-fuchsia-500 h-full transition-all duration-500" style={{ width: `${job?.progress || 10}%` }} />
                  </div>
                </div>
              ) : error || job?.status === "failed" ? (
                <div className="text-center px-6 max-w-md space-y-2">
                  <AlertCircle className="w-8 h-8 text-rose-400 mx-auto" />
                  <p className="text-sm font-semibold text-rose-300">Generation Failed</p>
                  <p className="text-xs text-zinc-400 break-words">{error || job?.error_message}</p>
                </div>
              ) : (
                <div className="text-center px-6 space-y-2">
                  <Play className="w-10 h-10 text-zinc-700 mx-auto" />
                  <p className="text-sm text-zinc-400">
                    {isRealVideo ? "Your real AI-animated video will preview here" : "Your 24 FPS 2.5D animation will preview here"}
                  </p>
                </div>
              )}
            </div>

            <div className="p-4 border-t border-zinc-800/80 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-xs text-zinc-400">
                <Layers className="w-4 h-4 text-violet-400" />
                <span>{previewMeta}{isDisplayedJobStory ? ` \u2022 ${job.frame_prompts.length}-Scene Story` : ""}</span>
              </div>
              {job?.status === "completed" && job?.video_url && (
                <a href={job.video_url} download={isDisplayedJobStory ? "frameflow-story.mp4" : "frameflow-video.mp4"} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-zinc-800 hover:bg-zinc-700 text-xs font-medium text-zinc-100 transition">
                  <Download className="w-3.5 h-3.5" /> Download MP4
                </a>
              )}
            </div>

            {Array.isArray(job?.frame_prompts) && job.frame_prompts.length > 0 && (
              <div className={`px-4 pb-4 grid grid-cols-1 gap-2.5 ${job.frame_prompts.length === 2 ? "sm:grid-cols-2" : "sm:grid-cols-3"}`}>
                {job.frame_prompts.map((note, idx) => (
                  <div key={idx} className="bg-zinc-950/90 border border-zinc-800/80 rounded-xl p-2.5 text-[11px] text-zinc-400">
                    <span className="text-violet-400 font-semibold block mb-0.5">{isDisplayedJobStory ? `Scene ${idx + 1}` : `Beat ${idx + 1}`}</span>
                    {note}
                  </div>
                ))}
              </div>
            )}
          </div>

          {history.length > 0 && (
            <div className="space-y-3">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">Recent Studio Renders</h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {history.map((item) => (
                  <button key={item.id} type="button" onClick={() => item.video_url && setJob(item)} className="text-left bg-zinc-900/60 hover:bg-zinc-900 border border-zinc-800/80 rounded-xl p-3 transition flex items-start justify-between gap-3 cursor-pointer">
                    <div className="min-w-0">
                      <p className="text-xs font-medium text-zinc-200 truncate">{item.prompt}</p>
                      <p className="text-[11px] text-zinc-500 mt-1 capitalize">{item.style}</p>
                    </div>
                    {item.status === "completed" ? <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" /> : <AlertCircle className="w-4 h-4 text-zinc-600 shrink-0 mt-0.5" />}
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