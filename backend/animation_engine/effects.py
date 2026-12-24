"""Depth-layered particles, volumetric light shafts, cinema vignette, and micro-grain."""

import math
import random
from typing import List, Tuple
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter


def _effect_palette(effect_name: str) -> Tuple[Tuple[int, int, int], Tuple[int, int, int]]:
    """Returns `(core_rgb, halo_rgb)` tuned for atmospheric coherence."""
    palettes = {
        "fireflies": ((240, 255, 220), (160, 255, 195)),
        "bubbles": ((225, 248, 255), (140, 215, 255)),
        "rain": ((210, 232, 255), (150, 190, 245)),
        "embers": ((255, 215, 140), (255, 110, 50)),
        "petals": ((255, 220, 232), (245, 155, 190)),
        "snow": ((245, 250, 255), (200, 220, 245)),
        "focus_pull": ((245, 240, 255), (195, 180, 255)),
        "bloom_fade": ((255, 245, 225), (255, 200, 145)),
        "light_leak": ((255, 225, 175), (255, 130, 95)),
        "iris_reveal": ((225, 240, 255), (150, 195, 255)),
    }
    return palettes.get(effect_name, palettes["fireflies"])


class DepthParticleSystem:
    """
    Two-plane particle system (`back` behind hero, `front` in front of hero).
    Uses period-aligned motion where possible so looping shots stay cohesive.
    """

    def __init__(self, effect_name: str, width: int, height: int, seed: int = 42):
        self.effect_name = effect_name
        self.width = width
        self.height = height
        self.core_rgb, self.halo_rgb = _effect_palette(effect_name)

        rng = random.Random(seed)
        if effect_name == "rain":
            count = 56
        elif effect_name in ("snow", "embers"):
            count = 42
        elif effect_name in ("fireflies", "bubbles", "petals"):
            count = 32
        else:
            count = 14  # subtle ambient dust motes for optical transitions

        self.back_particles: List[dict] = []
        self.front_particles: List[dict] = []

        for idx in range(count):
            is_front = idx % 3 == 0
            depth = rng.uniform(0.75, 1.25) if is_front else rng.uniform(0.35, 0.72)

            if effect_name == "rain":
                vx = -3.8 * depth
                vy = rng.uniform(13.0, 20.0) * depth
                r = rng.uniform(0.9, 1.6) * depth
            elif effect_name in ("fireflies", "bubbles", "embers"):
                vx = rng.uniform(-1.0, 1.0) * depth
                vy = rng.uniform(-2.6, -0.7) * depth
                r = rng.uniform(1.8, 3.9) * depth
            elif effect_name == "petals":
                vx = rng.uniform(0.8, 2.2) * depth
                vy = rng.uniform(1.2, 2.6) * depth
                r = rng.uniform(2.8, 4.8) * depth
            elif effect_name == "snow":
                vx = rng.uniform(-0.7, 0.7) * depth
                vy = rng.uniform(1.4, 3.2) * depth
                r = rng.uniform(1.5, 3.1) * depth
            else:  # ambient bokeh dust motes
                vx = rng.uniform(-0.5, 0.5) * depth
                vy = rng.uniform(-0.8, -0.25) * depth
                r = rng.uniform(1.4, 2.8) * depth

            p = {
                "x": rng.uniform(0.0, width),
                "y": rng.uniform(0.0, height),
                "r": r,
                "vx": vx,
                "vy": vy,
                "phase": rng.uniform(0.0, math.tau),
                "depth": depth,
                "alpha_base": int((125 if is_front else 78) + rng.randint(0, 42)),
            }
            if is_front:
                self.front_particles.append(p)
            else:
                self.back_particles.append(p)

    def render_plane(self, frame_idx: int, phase: float, plane: str) -> Image.Image:
        """Draws either the `back` or `front` RGBA particle overlay."""
        particles = self.front_particles if plane == "front" else self.back_particles
        overlay = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        if not particles:
            return overlay

        draw = ImageDraw.Draw(overlay)
        eff = self.effect_name
        w, h = self.width, self.height
        cr, cg, cb = self.core_rgb
        hr, hg, hb = self.halo_rgb

        for p in particles:
            swirl = math.sin(phase * 2.0 + p["phase"]) * (11.0 * p["depth"] if eff != "rain" else 0.8)
            px = (p["x"] + p["vx"] * frame_idx + swirl) % w
            py = (p["y"] + p["vy"] * frame_idx) % h
            twinkle = 0.55 + 0.45 * math.sin(phase * 3.0 + p["phase"])
            alpha = max(12, min(245, int(p["alpha_base"] * twinkle)))
            r = p["r"]

            if eff == "rain":
                streak_len = 13.0 * p["depth"]
                draw.line(
                    (px, py, px - 4.2 * p["depth"], py + streak_len),
                    fill=(cr, cg, cb, alpha),
                    width=1,
                )
            elif eff == "bubbles":
                draw.ellipse((px - r, py - r, px + r, py + r), outline=(cr, cg, cb, alpha), width=1)
                if r >= 2.2:
                    hx = px - r * 0.35
                    hy = py - r * 0.35
                    draw.ellipse((hx - 0.8, hy - 0.8, hx + 0.8, hy + 0.8), fill=(255, 255, 255, min(255, alpha + 45)))
            elif eff == "petals":
                tilt = math.sin(phase * 2.0 + p["phase"]) * r * 0.5
                draw.ellipse(
                    (px - r * 1.2, py - r * 0.65 + tilt, px + r * 1.2, py + r * 0.65 + tilt),
                    fill=(cr, cg, cb, alpha),
                )
            elif eff == "snow":
                draw.ellipse((px - r * 1.5, py - r * 1.5, px + r * 1.5, py + r * 1.5), fill=(hr, hg, hb, alpha // 4))
                draw.ellipse((px - r, py - r, px + r, py + r), fill=(cr, cg, cb, alpha))
            else:  # fireflies / embers / ambient motes
                glow_r = r * 2.4
                draw.ellipse((px - glow_r, py - glow_r, px + glow_r, py + glow_r), fill=(hr, hg, hb, alpha // 5))
                draw.ellipse((px - r, py - r, px + r, py + r), fill=(cr, cg, cb, alpha))

        return overlay


def build_volumetric_rays(width: int, height: int, tint: Tuple[int, int, int] = (255, 240, 210)) -> Image.Image:
    """Precomputes one soft diagonal god-ray overlay (composited with animated alpha)."""
    # Render at half size then blur & upscale for velvety volumetric softness
    hw, hh = width // 2, height // 2
    layer = Image.new("RGBA", (hw, hh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    tr, tg, tb = tint

    rays = [
        [(int(hw * 0.08), 0), (int(hw * 0.24), 0), (int(hw * 0.56), hh), (int(hw * 0.32), hh), 34],
        [(int(hw * 0.34), 0), (int(hw * 0.50), 0), (int(hw * 0.86), hh), (int(hw * 0.64), hh), 26],
        [(int(hw * 0.60), 0), (int(hw * 0.72), 0), (int(hw * 1.05), hh), (int(hw * 0.88), hh), 20],
    ]
    for p1, p2, p3, p4, alpha in rays:
        draw.polygon([p1, p2, p3, p4], fill=(tr, tg, tb, alpha))

    layer = layer.filter(ImageFilter.GaussianBlur(radius=14))
    return layer.resize((width, height), Image.Resampling.BILINEAR)


def build_vignette_mask(width: int, height: int, strength: float = 0.26) -> Image.Image:
    """Precomputes a smooth radial cinema vignette multiplier mask (L mode)."""
    sw, sh = 128, 96
    cx, cy = sw * 0.5, sh * 0.48
    buf = bytearray(sw * sh)
    for y in range(sh):
        ny = (y - cy) / (sh * 0.55)
        ny2 = ny * ny
        off = y * sw
        for x in range(sw):
            nx = (x - cx) / (sw * 0.58)
            dist = math.sqrt(nx * nx + ny2)
            falloff = max(0.0, min(1.0, (dist - 0.52) / 0.85))
            factor = 1.0 - strength * (falloff * falloff)
            buf[off + x] = max(0, min(255, int(factor * 255.0)))
    return Image.frombytes("L", (sw, sh), bytes(buf)).resize((width, height), Image.Resampling.BILINEAR)


class CinemaPostProcessor:
    """Lightweight precomputed color grade, vignette, and anti-banding micro-grain."""

    def __init__(self, width: int, height: int, effect_name: str, seed: int = 101):
        self.width = width
        self.height = height
        self.core_rgb, _ = _effect_palette(effect_name)
        self.vignette_mask = build_vignette_mask(width, height, strength=0.25)
        self.dark_canvas = Image.new("RGB", (width, height), (6, 8, 14))
        self.volumetric_rays = build_volumetric_rays(width, height, tint=self.core_rgb)
        self.volumetric_enabled = effect_name in ("fireflies", "bloom_fade", "light_leak", "petals", "focus_pull")

        # Precompute 3 tiny subtle noise plates to break H.264 gradient banding with ~0 CPU
        rng = random.Random(seed)
        self._grain_plates: List[Image.Image] = []
        gw, gh = width // 4, height // 4
        for _ in range(3):
            raw = bytes(max(0, min(255, 128 + rng.randint(-12, 12))) for _ in range(gw * gh))
            plate = Image.frombytes("L", (gw, gh), raw).resize((width, height), Image.Resampling.NEAREST)
            self._grain_plates.append(plate.convert("RGB"))

    def apply_volumetric(self, frame: Image.Image, phase: float) -> Image.Image:
        if not self.volumetric_enabled:
            return frame
        shimmer = 0.55 + 0.45 * math.sin(phase)
        ray_alpha = int(shimmer * 185)  # keep subtle & filmic
        if ray_alpha < 20:
            return frame
        # Mild horizontal ray drift for living sunlight / glow
        shift_x = int(12.0 * math.sin(phase))
        shifted = ImageChops.offset(self.volumetric_rays, shift_x, 0)
        # Scale alpha smoothly using LUT
        r, g, b, a = shifted.split()
        a = a.point(lambda v: (v * ray_alpha) >> 8)
        scaled = Image.merge("RGBA", (r, g, b, a))
        return Image.alpha_composite(frame.convert("RGBA"), scaled).convert("RGB")

    def apply_grade(self, frame: Image.Image, frame_idx: int, phase: float) -> Image.Image:
        # Subtle breathing contrast/exposure curve (feels alive, never flickers)
        exp_pulse = 1.0 + 0.025 * math.sin(phase)
        graded = ImageEnhance.Brightness(frame).enhance(exp_pulse)
        graded = ImageEnhance.Contrast(graded).enhance(1.03)
        graded = ImageEnhance.Color(graded).enhance(1.04)

        # Apply subtle radial vignette
        graded = Image.composite(graded, self.dark_canvas, self.vignette_mask)

        # Anti-banding micro-grain (blended softly at ~5% opacity)
        grain = self._grain_plates[frame_idx % len(self._grain_plates)]
        return Image.blend(graded, ImageChops.overlay(graded, grain), 0.06)
