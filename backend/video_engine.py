import logging
import os
import re
import time
import urllib.parse
from typing import Callable, Dict, List, Optional, Tuple

import requests

logger = logging.getLogger("frameflow.video_engine")

POLLINATIONS_API_BASE = "https://gen.pollinations.ai"
FAL_QUEUE_BASE = "https://queue.fal.run"

DEFAULT_POLLINATIONS_MODELS = ["wan", "seedance", "ltx-2", "grok-video", "veo"]
DEFAULT_FAL_T2V_MODELS = [
    "fal-ai/wan/v2.6/text-to-video",
    "fal-ai/wan-25-preview/text-to-video",
    "fal-ai/ltx-video",
]
DEFAULT_FAL_I2V_MODELS = [
    "fal-ai/wan/v2.6/image-to-video",
    "fal-ai/wan-25-preview/image-to-video",
]
DEFAULT_HF_T2V_MODELS = [
    "Wan-AI/Wan2.2-TI2V-5B",
    "Lightricks/LTX-Video-0.9.8-13B-distilled",
    "tencent/HunyuanVideo",
]
DEFAULT_HF_I2V_MODELS = [
    "Wan-AI/Wan2.1-I2V-14B-480P",
    "Lightricks/LTX-Video",
]

VALID_PROVIDERS = ("auto", "pollinations", "fal", "huggingface")

_pollinations_models_cache: Tuple[float, List[str]] = (0.0, [])
_CACHE_TTL_SECONDS = 300.0


class ProviderAuthError(RuntimeError):
    """Non-retryable authentication or authorization error for a provider."""


def _parse_model_list(env_var: str, fallback: List[str]) -> List[str]:
    raw = os.getenv(env_var, "").strip()
    if not raw:
        return list(fallback)
    parsed = [m.strip() for m in raw.split(",") if m.strip()]
    return parsed or list(fallback)


def _get_api_key(name: str) -> str:
    return os.getenv(name, "").strip()


def _is_valid_video_file(path: str, min_bytes: int = 10_000) -> bool:
    if not os.path.exists(path) or os.path.getsize(path) < min_bytes:
        return False
    try:
        with open(path, "rb") as f:
            header = f.read(64)
        return (b"ftyp" in header[:32]) or header.startswith(b"\x1a\x45\xdf\xa3")
    except OSError:
        return False


def _remove_quietly(path: str) -> None:
    if path and os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


def _stream_download(
    url: str,
    output_path: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: Tuple[int, int] = (20, 240),
) -> Tuple[int, str]:
    with requests.get(url, headers=headers or {}, stream=True, timeout=timeout) as resp:
        content_type = (resp.headers.get("Content-Type") or "").lower()
        if resp.status_code != 200:
            body_preview = ""
            try:
                body_preview = resp.text[:300]
            except Exception:
                pass
            return resp.status_code, f"{content_type}: {body_preview}"
        if any(bad in content_type for bad in ("text/html", "application/json", "text/plain")):
            body_preview = ""
            try:
                body_preview = resp.text[:300]
            except Exception:
                pass
            return 502, f"Unexpected non-video response ({content_type}): {body_preview}"
        with open(output_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=65_536):
                if chunk:
                    f.write(chunk)
    if not _is_valid_video_file(output_path):
        _remove_quietly(output_path)
        return 502, "Downloaded file was empty or not a valid MP4/WebM video."
    return 200, "ok"


def _discover_pollinations_video_models(api_key: str) -> List[str]:
    global _pollinations_models_cache
    now = time.time()
    cached_at, cached_models = _pollinations_models_cache
    if cached_models and (now - cached_at) < _CACHE_TTL_SECONDS:
        return list(cached_models)
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    discovered: List[str] = []
    for endpoint in ("/image/models", "/v1/models"):
        try:
            resp = requests.get(f"{POLLINATIONS_API_BASE}{endpoint}", headers=headers, timeout=10)
            if resp.status_code != 200:
                continue
            payload = resp.json()
            items = payload.get("data", payload) if isinstance(payload, dict) else payload
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                modalities = item.get("output_modalities") or item.get("modalities") or []
                if isinstance(modalities, str):
                    modalities = [modalities]
                is_video = any(str(m).lower() == "video" for m in modalities)
                model_id = str(item.get("name") or item.get("id") or "").strip()
                if is_video and model_id and model_id not in discovered:
                    discovered.append(model_id)
        except Exception as exc:
            logger.debug("Pollinations model discovery failed on %s: %s", endpoint, exc)
    if discovered:
        _pollinations_models_cache = (now, discovered)
    return discovered


def get_video_provider_status() -> Dict[str, object]:
    poll_configured = bool(_get_api_key("POLLINATIONS_API_KEY"))
    fal_configured = bool(_get_api_key("FAL_KEY"))
    hf_configured = bool(_get_api_key("HF_TOKEN"))
    providers = {
        "pollinations": {
            "label": "Pollinations Video (Wan / Seedance / Veo / LTX-2)",
            "configured": poll_configured,
            "env_var": "POLLINATIONS_API_KEY",
            "models": _parse_model_list("POLLINATIONS_VIDEO_MODEL", DEFAULT_POLLINATIONS_MODELS),
        },
        "fal": {
            "label": "fal.ai (Wan 2.6 / Wan 2.5 / LTX-Video)",
            "configured": fal_configured,
            "env_var": "FAL_KEY",
            "models": _parse_model_list("FAL_VIDEO_MODEL", DEFAULT_FAL_T2V_MODELS),
        },
        "huggingface": {
            "label": "Hugging Face Inference Providers (Wan 2.2 / LTX / Hunyuan)",
            "configured": hf_configured,
            "env_var": "HF_TOKEN",
            "models": _parse_model_list("HF_VIDEO_MODEL", DEFAULT_HF_T2V_MODELS),
        },
    }
    configured_order = [n for n in ("pollinations", "fal", "huggingface") if providers[n]["configured"]]
    return {
        "providers": providers,
        "configured_providers": configured_order,
        "any_configured": bool(configured_order),
    }


def _emit(cb: Optional[Callable[[str], None]], message: str) -> None:
    if cb:
        try:
            cb(message)
        except Exception:
            pass


def _generate_with_pollinations(
    prompt: str,
    output_path: str,
    duration_seconds: int,
    aspect_ratio: str,
    seed: int,
    requested_model: Optional[str] = None,
    image_url: Optional[str] = None,
    status_callback: Optional[Callable[[str], None]] = None,
) -> Tuple[str, str]:
    api_key = _get_api_key("POLLINATIONS_API_KEY")
    if not api_key:
        raise RuntimeError("POLLINATIONS_API_KEY is not configured.")
    if requested_model and requested_model.strip().lower() not in ("", "auto"):
        candidates = [requested_model.strip()]
    else:
        configured = _parse_model_list("POLLINATIONS_VIDEO_MODEL", DEFAULT_POLLINATIONS_MODELS)
        discovered = _discover_pollinations_video_models(api_key)
        candidates = []
        if os.getenv("POLLINATIONS_VIDEO_MODEL", "").strip():
            for m in configured + discovered:
                if m not in candidates:
                    candidates.append(m)
        elif discovered:
            preferred = [m for m in configured if m in discovered]
            extras = [m for m in discovered if m not in preferred]
            candidates = preferred + extras
        else:
            candidates = configured

    encoded_prompt = urllib.parse.quote(prompt, safe="")
    headers = {"Authorization": f"Bearer {api_key}"}
    errors: List[str] = []

    for model in candidates:
        _emit(status_callback, f"Generating real AI video via Pollinations ({model})...")
        base_params = {
            "model": model,
            "duration": str(max(2, min(10, int(duration_seconds)))),
            "aspectRatio": aspect_ratio,
            "seed": str(seed),
            "nologo": "true",
        }
        param_attempts = ([dict(base_params, image=image_url)] if image_url else []) + [base_params]
        for attempt_idx, params in enumerate(param_attempts):
            url = f"{POLLINATIONS_API_BASE}/video/{encoded_prompt}?{urllib.parse.urlencode(params)}"
            for retry in range(2):
                try:
                    code, detail = _stream_download(url, output_path, headers=headers, timeout=(20, 240))
                except requests.RequestException as exc:
                    code, detail = 504, str(exc)
                if code == 200:
                    return "pollinations", model
                if code in (401, 403):
                    raise ProviderAuthError(f"Pollinations rejected API key (HTTP {code}). Verify POLLINATIONS_API_KEY.")
                if code in (429, 503) and retry == 0:
                    match = re.search(r"retry after (\d+)s", detail, re.IGNORECASE)
                    wait_s = min(30, int(match.group(1)) + 2) if match else 10
                    _emit(status_callback, f"Pollinations ({model}) busy (HTTP {code}); retrying in {wait_s}s...")
                    time.sleep(wait_s)
                    continue
                if code in (400, 422) and attempt_idx == 0 and len(param_attempts) > 1:
                    break
                errors.append(f"{model}: HTTP {code} ({detail[:140]})")
                break
    raise RuntimeError("Pollinations video failed across models - " + "; ".join(errors[-3:]))


def _fal_extract_video_url(data: dict) -> Optional[str]:
    if not isinstance(data, dict):
        return None
    video = data.get("video")
    if isinstance(video, dict) and video.get("url"):
        return str(video["url"])
    if isinstance(video, str) and video.startswith("http"):
        return video
    if isinstance(data.get("output"), dict):
        out_vid = data["output"].get("video")
        if isinstance(out_vid, dict) and out_vid.get("url"):
            return str(out_vid["url"])
    for key in ("video_url", "url"):
        val = data.get(key)
        if isinstance(val, str) and val.startswith("http"):
            return val
    return None


def _generate_with_fal(
    prompt: str,
    output_path: str,
    duration_seconds: int,
    aspect_ratio: str,
    seed: int,
    requested_model: Optional[str] = None,
    image_url: Optional[str] = None,
    status_callback: Optional[Callable[[str], None]] = None,
) -> Tuple[str, str]:
    api_key = _get_api_key("FAL_KEY")
    if not api_key:
        raise RuntimeError("FAL_KEY is not configured.")
    if requested_model and requested_model.strip().lower() not in ("", "auto"):
        candidates = [requested_model.strip()]
    elif image_url:
        candidates = _parse_model_list("FAL_I2V_MODEL", DEFAULT_FAL_I2V_MODELS) + _parse_model_list("FAL_VIDEO_MODEL", DEFAULT_FAL_T2V_MODELS)
    else:
        candidates = _parse_model_list("FAL_VIDEO_MODEL", DEFAULT_FAL_T2V_MODELS)

    headers = {"Authorization": f"Key {api_key}", "Content-Type": "application/json"}
    errors: List[str] = []

    for model in candidates:
        is_i2v = "image-to-video" in model.lower()
        if is_i2v and not image_url:
            continue
        _emit(status_callback, f"Submitting real AI video job to fal.ai ({model})...")
        full_payload: Dict[str, object] = {
            "prompt": prompt,
            "aspect_ratio": aspect_ratio,
            "duration": 5 if duration_seconds <= 6 else 10,
            "seed": seed,
        }
        minimal_payload: Dict[str, object] = {"prompt": prompt}
        if is_i2v and image_url:
            full_payload["image_url"] = image_url
            minimal_payload["image_url"] = image_url

        submit_resp = None
        for payload in (full_payload, minimal_payload):
            try:
                resp = requests.post(f"{FAL_QUEUE_BASE}/{model}", headers=headers, json=payload, timeout=30)
            except requests.RequestException as exc:
                errors.append(f"{model}: submit error ({exc})")
                submit_resp = None
                break
            if resp.status_code in (401, 403):
                raise ProviderAuthError(f"fal.ai rejected API key (HTTP {resp.status_code}). Verify FAL_KEY.")
            if resp.status_code == 422 and payload is full_payload:
                continue
            submit_resp = resp
            break

        if submit_resp is None:
            continue
        if submit_resp.status_code not in (200, 201, 202):
            errors.append(f"{model}: HTTP {submit_resp.status_code} ({submit_resp.text[:140]})")
            continue
        try:
            job_info = submit_resp.json()
        except ValueError:
            errors.append(f"{model}: invalid JSON from fal queue submit")
            continue

        status_url = job_info.get("status_url")
        response_url = job_info.get("response_url")
        if not status_url or not response_url:
            video_url = _fal_extract_video_url(job_info)
            if video_url:
                dl_code, dl_detail = _stream_download(video_url, output_path, timeout=(20, 180))
                if dl_code == 200:
                    return "fal", model
                errors.append(f"{model}: download failed ({dl_detail[:120]})")
                continue
            errors.append(f"{model}: missing status_url/response_url")
            continue

        deadline = time.time() + 240.0
        completed = False
        while time.time() < deadline:
            time.sleep(3.0)
            try:
                st_resp = requests.get(status_url, headers=headers, timeout=20)
            except requests.RequestException:
                continue
            if st_resp.status_code in (401, 403):
                raise ProviderAuthError(f"fal.ai auth error during polling (HTTP {st_resp.status_code}).")
            if st_resp.status_code >= 400:
                continue
            st_data = st_resp.json()
            state = str(st_data.get("status") or "").upper()
            if state == "COMPLETED":
                completed = True
                break
            if state in ("FAILED", "ERROR", "CANCELLED"):
                errors.append(f"{model}: job {state.lower()}")
                break
            qpos = st_data.get("queue_position")
            if state == "IN_QUEUE" and qpos is not None:
                _emit(status_callback, f"Waiting in fal.ai queue (#{qpos}) for {model}...")
            else:
                _emit(status_callback, f"Rendering real AI video on fal.ai ({model})...")

        if not completed:
            errors.append(f"{model}: timed out waiting for completion")
            continue
        try:
            res_resp = requests.get(response_url, headers=headers, timeout=30)
            res_resp.raise_for_status()
            video_url = _fal_extract_video_url(res_resp.json())
        except Exception as exc:
            errors.append(f"{model}: failed fetching result ({exc})")
            continue
        if not video_url:
            errors.append(f"{model}: no video URL in result")
            continue
        dl_code, dl_detail = _stream_download(video_url, output_path, timeout=(20, 180))
        if dl_code == 200:
            return "fal", model
        errors.append(f"{model}: download failed ({dl_detail[:120]})")
    raise RuntimeError("fal.ai video failed across models - " + "; ".join(errors[-3:]))


def _generate_with_huggingface(
    prompt: str,
    output_path: str,
    duration_seconds: int,
    aspect_ratio: str,
    seed: int,
    requested_model: Optional[str] = None,
    image_path: Optional[str] = None,
    status_callback: Optional[Callable[[str], None]] = None,
) -> Tuple[str, str]:
    token = _get_api_key("HF_TOKEN")
    if not token:
        raise RuntimeError("HF_TOKEN is not configured.")
    from huggingface_hub import InferenceClient

    hf_provider = os.getenv("HF_VIDEO_PROVIDER", "auto").strip() or "auto"
    try:
        client = InferenceClient(provider=hf_provider, api_key=token, timeout=240)
    except TypeError:
        client = InferenceClient(provider=hf_provider, api_key=token)

    if requested_model and requested_model.strip().lower() not in ("", "auto"):
        candidates = [requested_model.strip()]
    elif image_path and os.path.exists(image_path):
        candidates = _parse_model_list("HF_I2V_MODEL", DEFAULT_HF_I2V_MODELS) + _parse_model_list("HF_VIDEO_MODEL", DEFAULT_HF_T2V_MODELS)
    else:
        candidates = _parse_model_list("HF_VIDEO_MODEL", DEFAULT_HF_T2V_MODELS)

    errors: List[str] = []
    image_bytes: Optional[bytes] = None
    if image_path and os.path.exists(image_path):
        try:
            with open(image_path, "rb") as f:
                image_bytes = f.read()
        except OSError:
            image_bytes = None

    for model in candidates:
        use_i2v = bool(image_bytes) and ("i2v" in model.lower() or "image" in model.lower())
        _emit(status_callback, f"Generating real AI video via Hugging Face ({model}, {'I2V' if use_i2v else 'T2V'})...")
        try:
            if use_i2v and hasattr(client, "image_to_video"):
                video_bytes = client.image_to_video(image=image_bytes, prompt=prompt, model=model)
            else:
                video_bytes = client.text_to_video(prompt=prompt, model=model)
            if isinstance(video_bytes, (bytes, bytearray)) and len(video_bytes) >= 10_000:
                with open(output_path, "wb") as f:
                    f.write(video_bytes)
                if _is_valid_video_file(output_path):
                    return "huggingface", model
                _remove_quietly(output_path)
                errors.append(f"{model}: response bytes were not a valid video")
            else:
                errors.append(f"{model}: empty or invalid video response")
        except Exception as exc:
            msg = str(exc)
            if "401" in msg or "403" in msg or "unauthorized" in msg.lower():
                raise ProviderAuthError(f"Hugging Face rejected HF_TOKEN or lacks Inference Providers scope ({msg[:140]}).")
            errors.append(f"{model}: {msg[:140]}")
    raise RuntimeError("Hugging Face video failed across models - " + "; ".join(errors[-3:]))


def generate_real_video_clip(
    prompt: str,
    output_path: str,
    provider: str = "auto",
    model: Optional[str] = None,
    duration_seconds: int = 5,
    aspect_ratio: str = "16:9",
    seed: int = 42,
    image_url: Optional[str] = None,
    image_path: Optional[str] = None,
    status_callback: Optional[Callable[[str], None]] = None,
) -> Dict[str, object]:
    status = get_video_provider_status()
    configured: List[str] = status["configured_providers"]
    req_provider = (provider or "auto").strip().lower()
    if req_provider not in VALID_PROVIDERS:
        req_provider = "auto"

    if req_provider == "auto":
        if not configured:
            raise RuntimeError(
                "No real AI video provider is configured on the backend. "
                "Add POLLINATIONS_API_KEY, FAL_KEY, or HF_TOKEN in your Render environment variables "
                "(or switch Engine Mode to '2.5D Motion' to animate a still image without a video API)."
            )
        attempt_order = configured
    else:
        if req_provider not in configured:
            env_var = status["providers"][req_provider]["env_var"]
            raise RuntimeError(f"Video provider '{req_provider}' is not configured. Set {env_var} in your backend environment.")
        attempt_order = [req_provider]

    errors: List[str] = []
    for candidate in attempt_order:
        try:
            if candidate == "pollinations":
                p, m = _generate_with_pollinations(prompt, output_path, duration_seconds, aspect_ratio, seed, model, image_url, status_callback)
            elif candidate == "fal":
                p, m = _generate_with_fal(prompt, output_path, duration_seconds, aspect_ratio, seed, model, image_url, status_callback)
            elif candidate == "huggingface":
                p, m = _generate_with_huggingface(prompt, output_path, duration_seconds, aspect_ratio, seed, model, image_path, status_callback)
            else:
                continue
            return {"provider": p, "model": m, "duration_requested": int(duration_seconds), "aspect_ratio": aspect_ratio}
        except Exception as exc:
            logger.warning("Video provider '%s' failed: %s", candidate, exc)
            errors.append(f"{candidate}: {exc}")
    raise RuntimeError("All configured AI video providers failed. " + " | ".join(errors))