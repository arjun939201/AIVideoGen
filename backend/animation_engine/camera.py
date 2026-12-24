"""Virtual 2.5D cinema camera rig & depth-anchored mesh deformation."""

import math
from dataclasses import dataclass
from typing import List, Tuple
from PIL import Image
from .easing import Keyframe, KeyframeTrack, organic_osc


@dataclass(frozen=True)
class CameraState:
    pan_x: float = 0.0        # Normalized virtual camera X shift (px)
    pan_y: float = 0.0        # Normalized virtual camera Y shift (px)
    zoom: float = 1.0         # Dolly scale factor (>= 1.0 keeps full overscan coverage)
    roll_deg: float = 0.0     # Subtle handheld Dutch micro-tilt in degrees
    fg_shift_x: float = 0.0   # Foreground parallax extra X displacement (px)
    fg_shift_y: float = 0.0   # Foreground parallax extra Y displacement (px)
    fg_scale: float = 1.0     # Hero breathing / anticipation scale


class VirtualCameraRig:
    """
    Drives smooth cinema camera motion from keyframe tracks + harmonic breathing drift.
    Never exposes black borders by clamping zoom/pan strictly inside the overscan margin.
    """

    def __init__(self, motion_type: str, overscan_x: int = 24, overscan_y: int = 18):
        self.motion_type = motion_type
        self.overscan_x = overscan_x
        self.overscan_y = overscan_y

        # Subtle push-in / settle keyframe arcs tailored per motion profile
        if motion_type == "parallax_drift":
            self.zoom_track = KeyframeTrack([
                Keyframe(0.0, 1.02),
                Keyframe(0.5, 1.065, "ease_in_out_cubic"),
                Keyframe(1.0, 1.03, "ease_in_out_cubic"),
            ])
            self.pan_track = KeyframeTrack([
                Keyframe(0.0, -14.0),
                Keyframe(0.5, 14.0, "ease_in_out_cubic"),
                Keyframe(1.0, -14.0, "ease_in_out_cubic"),
            ])
        elif motion_type == "subject_float":
            self.zoom_track = KeyframeTrack([
                Keyframe(0.0, 1.015),
                Keyframe(0.55, 1.055, "ease_in_out_cubic"),
                Keyframe(1.0, 1.015, "ease_in_out_cubic"),
            ])
            self.pan_track = KeyframeTrack([Keyframe(0.0, 0.0), Keyframe(1.0, 0.0)])
        elif motion_type == "character_breathe":
            self.zoom_track = KeyframeTrack([
                Keyframe(0.0, 1.01),
                Keyframe(0.45, 1.045, "ease_in_out_cubic"),
                Keyframe(1.0, 1.01, "ease_in_out_cubic"),
            ])
            self.pan_track = KeyframeTrack([Keyframe(0.0, 0.0), Keyframe(1.0, 0.0)])
        elif motion_type == "water_ripple":
            self.zoom_track = KeyframeTrack([
                Keyframe(0.0, 1.015),
                Keyframe(0.5, 1.04, "smoothstep"),
                Keyframe(1.0, 1.015, "smoothstep"),
            ])
            self.pan_track = KeyframeTrack([
                Keyframe(0.0, -6.0),
                Keyframe(0.5, 6.0, "smoothstep"),
                Keyframe(1.0, -6.0, "smoothstep"),
            ])
        else:  # organic_sway / default
            self.zoom_track = KeyframeTrack([
                Keyframe(0.0, 1.01),
                Keyframe(0.5, 1.048, "ease_in_out_cubic"),
                Keyframe(1.0, 1.01, "ease_in_out_cubic"),
            ])
            self.pan_track = KeyframeTrack([
                Keyframe(0.0, -8.0),
                Keyframe(0.5, 8.0, "ease_in_out_cubic"),
                Keyframe(1.0, -8.0, "ease_in_out_cubic"),
            ])

    def sample(self, t: float, phase: float) -> CameraState:
        """Evaluates cinema camera + hero secondary-motion offsets at timeline t ∈ [0, 1]."""
        zoom = self.zoom_track.sample(t, 1.02)
        base_pan_x = self.pan_track.sample(t, 0.0)

        # Layered harmonic handheld drift (period-matched to 2π so loops stay seamless)
        drift_x = organic_osc(phase, [(1.0, 3.2, 0.0), (2.0, 1.1, 0.7)])
        drift_y = organic_osc(phase, [(1.0, 2.4, 0.4), (2.0, 0.8, 1.9)])
        roll = organic_osc(phase, [(1.0, 0.42, 0.2), (2.0, 0.14, 1.1)])

        # Clamp camera pan within overscan safety window
        pan_x = max(-self.overscan_x * 0.75, min(self.overscan_x * 0.75, base_pan_x + drift_x))
        pan_y = max(-self.overscan_y * 0.75, min(self.overscan_y * 0.75, drift_y))

        # Foreground parallax moves stronger/opposite with subtle follow-through phase lag (-0.28 rad)
        lag_phase = phase - 0.28
        if self.motion_type == "parallax_drift":
            fg_dx = -pan_x * 0.55 + 6.5 * math.sin(lag_phase)
            fg_dy = 3.2 * math.cos(lag_phase)
            fg_scale = 1.0 + 0.022 * math.sin(lag_phase)
        elif self.motion_type == "subject_float":
            fg_dx = 4.2 * math.sin(lag_phase)
            fg_dy = 8.5 * math.sin(phase) + 1.8 * math.sin(phase * 2.0 + 0.6)
            fg_scale = 1.0 + 0.026 * math.sin(lag_phase)
        elif self.motion_type == "character_breathe":
            fg_dx = 1.8 * math.sin(lag_phase)
            fg_dy = -3.8 * math.sin(phase)
            fg_scale = 1.0 + 0.030 * math.sin(phase)
        elif self.motion_type == "water_ripple":
            fg_dx = 3.0 * math.sin(lag_phase)
            fg_dy = 2.6 * math.cos(phase * 2.0)
            fg_scale = 1.0 + 0.015 * math.sin(phase)
        else:
            fg_dx = 3.5 * math.sin(lag_phase)
            fg_dy = 2.4 * math.cos(lag_phase)
            fg_scale = 1.0 + 0.018 * math.sin(lag_phase)

        return CameraState(
            pan_x=pan_x,
            pan_y=pan_y,
            zoom=zoom,
            roll_deg=roll,
            fg_shift_x=fg_dx,
            fg_shift_y=fg_dy,
            fg_scale=fg_scale,
        )


def apply_camera_transform(
    img: Image.Image,
    out_w: int,
    out_h: int,
    cam: CameraState,
    depth_parallax: float = 1.0,
) -> Image.Image:
    """
    Applies smooth sub-pixel crop/zoom/pan/micro-roll transform onto an overscanned layer.
    Uses Pillow's C-accelerated AFFINE transform so zero border seams ever appear.
    """
    in_w, in_h = img.size
    scale = max(1.0, cam.zoom)
    # Inverse mapping coefficients for output -> input
    inv_scale = 1.0 / scale
    angle = math.radians(cam.roll_deg * depth_parallax)
    cos_a = math.cos(angle) * inv_scale
    sin_a = math.sin(angle) * inv_scale

    cx_out = out_w * 0.5
    cy_out = out_h * 0.5
    cx_in = in_w * 0.5 - cam.pan_x * depth_parallax
    cy_in = in_h * 0.5 - cam.pan_y * depth_parallax

    a = cos_a
    b = sin_a
    c = cx_in - a * cx_out - b * cy_out
    d = -sin_a
    e = cos_a
    f = cy_in - d * cx_out - e * cy_out

    return img.transform(
        (out_w, out_h),
        Image.Transform.AFFINE,
        (a, b, c, d, e, f),
        resample=Image.Resampling.BILINEAR,
    )


def sample_depth_grid(depth_mask: Image.Image, grid_x: int = 18, grid_y: int = 12) -> List[List[float]]:
    """Downsamples an L-mode depth mask to `(grid_y+1) x (grid_x+1)` floats in [0.0, 1.0]."""
    tiny = depth_mask.resize((grid_x + 1, grid_y + 1), Image.Resampling.BILINEAR)
    px = tiny.load()
    return [[px[gx, gy] / 255.0 for gx in range(grid_x + 1)] for gy in range(grid_y + 1)]


def build_deformed_mesh(
    width: int,
    height: int,
    phase: float,
    mode: str,
    grid_x: int = 18,
    grid_y: int = 12,
    depth_grid: List[List[float]] = None,
    parallax_x: float = 0.0,
    parallax_y: float = 0.0,
    hero_scale: float = 1.0,
) -> List[Tuple[Tuple[int, int, int, int], Tuple[float, ...]]]:
    """
    Builds a Pillow MESH grid driving TRUE continuous 2.5D depth parallax + organic harmonics.

    Sampling the depth map per vertex means foreground heroes glide further than distant sky/moon
    in ONE continuous warp pass — completely eliminating double-vision ghosting around silhouettes.
    """
    cell_w = width / grid_x
    cell_h = height / grid_y
    cx = width * 0.5
    cy = height * 0.5
    has_depth = depth_grid is not None and len(depth_grid) == (grid_y + 1)

    pts = []
    for gy in range(grid_y + 1):
        row = []
        ny = gy / grid_y  # 0.0 top -> 1.0 bottom
        anchor = math.sin((1.0 - ny) * math.pi * 0.88)

        for gx in range(grid_x + 1):
            nx = gx / grid_x
            # Pin outer frame border smoothly to 0 so edges never stretch or pull inward
            edge_x = math.sin(nx * math.pi)
            edge_y = math.sin(ny * math.pi)
            border_fade = (edge_x * edge_y) ** 0.55

            x = gx * cell_w
            y = gy * cell_h

            depth = depth_grid[gy][gx] if has_depth else max(0.0, 1.0 - math.hypot(nx - 0.5, ny - 0.5) * 1.4)
            # Zero-centered parallax around midground (0.45): near pushes forward, far recedes smoothly
            rel_depth = depth - 0.42

            # Continuous 2.5D depth parallax displacement (zero double-exposure!)
            dx = -parallax_x * rel_depth * border_fade
            dy = -parallax_y * rel_depth * border_fade

            # Subtle depth-weighted hero breathing scale around center
            if hero_scale != 1.0:
                scale_delta = (hero_scale - 1.0) * depth * border_fade
                dx -= (x - cx) * scale_delta
                dy -= (y - cy) * scale_delta

            if mode == "water_ripple":
                wave_a = math.sin(phase * 2.0 + ny * 10.5 + nx * 3.2)
                wave_b = math.sin(phase * 3.0 - ny * 5.0 + nx * 6.5) * 0.4
                water_weight = (0.35 + 0.65 * ny) * (1.0 - max(0.0, (ny - 0.92) / 0.08))
                dx += (6.2 * wave_a + 2.6 * wave_b) * water_weight * edge_x
                dy += 2.8 * math.cos(phase * 2.0 + nx * 8.2) * water_weight * edge_y
            elif mode == "character_breathe":
                dist = math.hypot(nx - 0.5, ny - 0.50)
                influence = max(0.0, 1.0 - dist * 2.0) ** 1.3
                pulse = math.sin(phase) + 0.20 * math.sin(phase * 2.0 - 0.5)
                dx += (nx - 0.5) * 18.0 * influence * pulse * border_fade
                dy += ((ny - 0.50) * 14.0 - 4.0) * influence * pulse * border_fade
                dx += 2.8 * anchor * math.sin(phase - 0.35 + ny * 3.8) * edge_x
            elif mode == "subject_float":
                dx += 4.2 * depth * math.sin(phase + ny * 2.8) * border_fade
                dy += 7.5 * depth * math.sin(phase) * border_fade
            else:  # organic_sway / wind wave
                gust = math.sin(phase + ny * 4.2 + nx * 1.6) + 0.30 * math.sin(phase * 2.0 + ny * 7.0 - nx * 2.0)
                dx += 8.0 * anchor * gust * (0.35 + 0.65 * edge_x)
                dy += 2.2 * anchor * math.cos(phase + nx * 3.6) * edge_y

            row.append((x + dx, y + dy))
        pts.append(row)

    mesh = []
    for gy in range(grid_y):
        for gx in range(grid_x):
            x0 = int(round(gx * cell_w))
            y0 = int(round(gy * cell_h))
            x1 = int(round((gx + 1) * cell_w))
            y1 = int(round((gy + 1) * cell_h))
            nw = pts[gy][gx]
            sw = pts[gy + 1][gx]
            se = pts[gy + 1][gx + 1]
            ne = pts[gy][gx + 1]
            mesh.append(((x0, y0, x1, y1), (nw[0], nw[1], sw[0], sw[1], se[0], se[1], ne[0], ne[1])))

    return mesh
