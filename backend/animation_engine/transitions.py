"""Composable Frame-to-Frame Transition Framework & Scene Boundary Choreography."""

from dataclasses import dataclass
from typing import List, Optional, Sequence
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter
from .easing import ease_in_cubic, ease_in_out_cubic, ease_out_cubic, smoothstep


@dataclass(frozen=True)
class TransitionContext:
    """Immutable per-frame state passed through every transition operator."""

    frame_index: int
    total_frames: int
    t: float
    phase: float
    width: int
    height: int
    effect_name: str
    prev_frame: Optional[Image.Image] = None
    is_multi_scene: bool = False


class FrameTransition:
    """Base contract for intra-shot frame-to-frame transition operators."""

    name: str = "base"

    def apply(self, frame: Image.Image, ctx: TransitionContext) -> Image.Image:
        return frame


class RackFocusTransition(FrameTransition):
    """Cinema rack-focus entry pull (smooth blur + exposure lift into razor focus)."""

    name = "rack_focus"

    def __init__(self, entry_span: float = 0.24, exit_span: float = 0.0):
        self.entry_span = entry_span
        self.exit_span = exit_span

    def apply(self, frame: Image.Image, ctx: TransitionContext) -> Image.Image:
        blur_weight = 0.0
        if self.entry_span > 0.0 and ctx.t < self.entry_span:
            blur_weight = 1.0 - ease_out_cubic(ctx.t / self.entry_span)
        elif self.exit_span > 0.0 and ctx.t > (1.0 - self.exit_span):
            blur_weight = ease_in_cubic((ctx.t - (1.0 - self.exit_span)) / self.exit_span)

        if blur_weight <= 0.02:
            return frame

        radius = 6.5 * blur_weight
        out = frame.filter(ImageFilter.BoxBlur(radius=radius))
        out = ImageEnhance.Brightness(out).enhance(1.0 - 0.36 * blur_weight)
        return out


class BloomFadeTransition(FrameTransition):
    """Real soft bright-pass screen bloom instead of flat linear brightness ramping."""

    name = "bloom_fade"

    def __init__(self, entry_span: float = 0.22, exit_span: float = 0.20):
        self.entry_span = entry_span
        self.exit_span = exit_span

    def apply(self, frame: Image.Image, ctx: TransitionContext) -> Image.Image:
        entry_w = (1.0 - ease_out_cubic(ctx.t / self.entry_span)) if ctx.t < self.entry_span else 0.0
        exit_w = (
            ease_in_cubic((ctx.t - (1.0 - self.exit_span)) / self.exit_span)
            if ctx.t > (1.0 - self.exit_span)
            else 0.0
        )
        # Keep gentle ambient glow even during middle hold
        bloom_amount = max(0.08, entry_w * 0.72, exit_w * 0.45)

        # Fast downscaled bright-pass blur for dreamy highlight halation
        sw, sh = max(32, ctx.width // 6), max(24, ctx.height // 6)
        bright = frame.resize((sw, sh), Image.Resampling.BILINEAR).point(
            lambda v: max(0, (v - 115) * 2)
        )
        halo = bright.filter(ImageFilter.GaussianBlur(radius=5)).resize(
            (ctx.width, ctx.height), Image.Resampling.BILINEAR
        )
        screened = ImageChops.screen(frame, halo)
        out = Image.blend(frame, screened, min(0.85, bloom_amount))

        if exit_w > 0.02 and not ctx.is_multi_scene:
            out = ImageEnhance.Brightness(out).enhance(max(0.28, 1.0 - 0.65 * exit_w))
        elif entry_w > 0.02:
            out = ImageEnhance.Brightness(out).enhance(1.0 + 0.28 * entry_w)
        return out


class LightLeakSweepTransition(FrameTransition):
    """Animated warm anamorphic light-leak ribbon gliding across shot entry."""

    name = "light_leak"

    def __init__(self, span: float = 0.36):
        self.span = span

    def apply(self, frame: Image.Image, ctx: TransitionContext) -> Image.Image:
        if ctx.t > self.span:
            return frame

        local_t = ctx.t / self.span
        intensity = smoothstep(1.0 - abs(local_t - 0.35) / 0.65) * 0.62
        if intensity <= 0.03:
            return frame

        sw, sh = max(32, ctx.width // 6), max(24, ctx.height // 6)
        leak = Image.new("RGB", (sw, sh), (0, 0, 0))
        draw = ImageDraw.Draw(leak)
        center_x = int(sw * (-0.15 + 1.35 * ease_in_out_cubic(local_t)))
        band_w = int(sw * 0.38)
        draw.ellipse(
            (center_x - band_w, -int(sh * 0.25), center_x + band_w, int(sh * 1.25)),
            fill=(int(235 * intensity), int(145 * intensity), int(75 * intensity)),
        )
        draw.ellipse(
            (center_x - band_w // 2, int(sh * 0.1), center_x + band_w // 2, int(sh * 0.9)),
            fill=(int(255 * intensity), int(215 * intensity), int(145 * intensity)),
        )
        leak_full = leak.filter(ImageFilter.GaussianBlur(radius=9)).resize(
            (ctx.width, ctx.height), Image.Resampling.BILINEAR
        )
        return ImageChops.screen(frame, leak_full)


class IrisRevealTransition(FrameTransition):
    """Smooth feathered circular aperture open on entry."""

    name = "iris_reveal"

    def __init__(self, entry_span: float = 0.28):
        self.entry_span = entry_span

    def apply(self, frame: Image.Image, ctx: TransitionContext) -> Image.Image:
        if ctx.t >= self.entry_span:
            return frame

        p = ease_out_cubic(ctx.t / self.entry_span)
        max_r = (ctx.width ** 2 + ctx.height ** 2) ** 0.5 * 0.58
        radius = max(18.0, max_r * p)
        cx, cy = ctx.width * 0.5, ctx.height * 0.5

        mask = Image.new("L", (ctx.width // 2, ctx.height // 2), 0)
        draw = ImageDraw.Draw(mask)
        hr = radius * 0.5
        draw.ellipse((cx * 0.5 - hr, cy * 0.5 - hr, cx * 0.5 + hr, cy * 0.5 + hr), fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(radius=14)).resize(
            (ctx.width, ctx.height), Image.Resampling.BILINEAR
        )
        dark = Image.new("RGB", (ctx.width, ctx.height), (6, 8, 14))
        return Image.composite(frame, dark, mask)


class TemporalShutterBlend(FrameTransition):
    """
    Lightweight frame-to-frame motion-shutter blender.
    Retains only ONE previous RGB frame (~1.18 MB) to smooth high-frequency motion jitter
    into cinema-grade 24 FPS cadence.
    """

    name = "temporal_shutter"

    def __init__(self, blend_ratio: float = 0.16):
        self.blend_ratio = max(0.0, min(0.35, blend_ratio))

    def apply(self, frame: Image.Image, ctx: TransitionContext) -> Image.Image:
        if ctx.prev_frame is None or self.blend_ratio <= 0.0:
            return frame
        return Image.blend(frame, ctx.prev_frame, self.blend_ratio)


def build_transition_stack(
    effect_name: str,
    motion_type: str,
    is_multi_scene: bool = False,
) -> List[FrameTransition]:
    """Selects an ordered frame-to-frame transition pipeline for a scene."""
    stack: List[FrameTransition] = []

    if effect_name == "focus_pull":
        stack.append(RackFocusTransition(entry_span=0.25, exit_span=0.0 if is_multi_scene else 0.0))
    elif effect_name == "bloom_fade":
        stack.append(BloomFadeTransition(entry_span=0.22, exit_span=0.18))
    elif effect_name == "light_leak":
        stack.append(LightLeakSweepTransition(span=0.38))
    elif effect_name == "iris_reveal":
        stack.append(IrisRevealTransition(entry_span=0.28))
    elif effect_name == "fireflies":
        stack.append(LightLeakSweepTransition(span=0.24))
    elif effect_name == "embers":
        stack.append(BloomFadeTransition(entry_span=0.16, exit_span=0.12))

    # All motions benefit from subtle 24 FPS cinema shutter smoothness (stronger on fast ripples/drift)
    shutter = 0.20 if motion_type in ("water_ripple", "parallax_drift") else 0.14
    stack.append(TemporalShutterBlend(blend_ratio=shutter))
    return stack


def choreograph_scene_transitions(
    scenes: Sequence[dict],
    preferred_transition: str = "fade",
    allowed_transitions: Sequence[str] = (
        "fade",
        "smoothleft",
        "smoothright",
        "wipeleft",
        "wiperight",
        "dissolve",
        "fadeblack",
        "circleopen",
    ),
) -> List[str]:
    """
    Chooses per-boundary FFmpeg xfade transitions matched to consecutive scene energy.
    If the user picked a specific transition (not `'auto'`), honors it consistently.
    """
    boundary_count = max(0, len(scenes) - 1)
    if boundary_count == 0:
        return []

    pref = (preferred_transition or "fade").strip().lower()
    if pref != "auto" and pref in allowed_transitions:
        return [pref] * boundary_count

    chosen: List[str] = []
    for idx in range(boundary_count):
        cur_fx = scenes[idx].get("transition_effect", "")
        nxt_fx = scenes[idx + 1].get("transition_effect", "")
        nxt_motion = scenes[idx + 1].get("object_motion", "")

        if nxt_fx == "iris_reveal":
            tr = "circleopen"
        elif nxt_motion == "parallax_drift":
            tr = "smoothleft" if idx % 2 == 0 else "smoothright"
        elif cur_fx == "rain" or nxt_fx == "rain":
            tr = "fadeblack"
        elif cur_fx in ("fireflies", "bloom_fade", "light_leak") or nxt_fx == "bloom_fade":
            tr = "dissolve"
        else:
            tr = "fade"

        chosen.append(tr if tr in allowed_transitions else "fade")
    return chosen
