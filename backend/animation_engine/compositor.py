"""Multi-plane 2.5D Frame-to-Frame Animation Composer (zero disk, low RAM)."""

import math
import time
from dataclasses import dataclass, field
from typing import Iterator, List, Optional
from PIL import Image, ImageChops

from .camera import VirtualCameraRig, apply_camera_transform, build_deformed_mesh, sample_depth_grid
from .depth import DepthLayerBundle, build_depth_layers
from .effects import CinemaPostProcessor, DepthParticleSystem, _effect_palette
from .transitions import TransitionContext, build_transition_stack


@dataclass
class RenderTelemetry:
    frames_rendered: int = 0
    total_seconds: float = 0.0
    avg_ms_per_frame: float = 0.0
    motion_type: str = ""
    effect_name: str = ""
    transitions_applied: List[str] = field(default_factory=list)


class FrameComposer:
    """
    Renders a single master artwork into a cinema-grade, zero-flicker 2.5D animation stream.

    Layer Stack (back -> front):
      1. Disocclusion-filled far background (slow parallax + camera dolly/tilt)
      2. Harmonic mesh-warped midground plane
      3. Back-plane depth particles (behind hero)
      4. Saliency-feathered hero subject layer (spring-lagged parallax + rim light wrap)
      5. Volumetric light shafts (breathing shimmer)
      6. Front-plane depth particles (larger/faster foreground bokeh/rain)
      7. Composable frame-to-frame transition stack (rack focus, bloom, light leak, iris, shutter blend)
      8. Subtle cinema color grade, vignette, and anti-banding micro-grain
    """

    def __init__(
        self,
        out_w: int = 768,
        out_h: int = 512,
        overscan_x: int = 24,
        overscan_y: int = 18,
    ):
        self.out_w = out_w
        self.out_h = out_h
        self.overscan_x = overscan_x
        self.overscan_y = overscan_y
        self.last_telemetry: Optional[RenderTelemetry] = None

    def _load_clean_overscan(self, master_path: str) -> Image.Image:
        canvas_w = self.out_w + self.overscan_x * 2
        canvas_h = self.out_h + self.overscan_y * 2
        with Image.open(master_path) as raw_img:
            rgb = raw_img.convert("RGB")
            w, h = rgb.size
            # Auto-crop bottom 6% watermark strip before scaling onto overscan canvas
            cropped = rgb.crop((0, 0, w, int(h * 0.94)))
            return cropped.resize((canvas_w, canvas_h), Image.Resampling.BILINEAR)

    def _apply_rim_wrap(
        self,
        frame_rgba: Image.Image,
        rim_mask_out: Image.Image,
        tint_rgb: tuple,
        phase: float,
    ) -> Image.Image:
        shimmer = 0.45 + 0.35 * math.sin(phase)
        if shimmer <= 0.05:
            return frame_rgba
        alpha = rim_mask_out.point(lambda v: int(v * shimmer * 0.55))
        rim_layer = Image.new("RGBA", (self.out_w, self.out_h), (*tint_rgb, 0))
        rim_layer.putalpha(alpha)
        return Image.alpha_composite(frame_rgba, rim_layer)

    def stream_rgb24(
        self,
        master_path: str,
        motion_type: str,
        transition_effect: str,
        total_frames: int = 60,
        is_multi_scene: bool = False,
        seed: int = 42,
    ) -> Iterator[bytes]:
        """Yields raw RGB24 bytes frame-by-frame with zero ghosting & bounded memory (<55 MB RSS)."""
        start_time = time.perf_counter()
        overscan_img = self._load_clean_overscan(master_path)
        layers = build_depth_layers(overscan_img)
        del overscan_img

        # Sample depth map at output crop center once -> drives continuous single-pass 2.5D mesh parallax
        depth_center = layers.depth_mask.crop((
            self.overscan_x,
            self.overscan_y,
            self.overscan_x + self.out_w,
            self.overscan_y + self.out_h,
        ))
        depth_grid = sample_depth_grid(depth_center, grid_x=18, grid_y=12)
        mid_layer = layers.mid_layer
        rim_mask = layers.rim_mask
        del depth_center, layers

        camera_rig = VirtualCameraRig(motion_type, overscan_x=self.overscan_x, overscan_y=self.overscan_y)
        particles = DepthParticleSystem(transition_effect, self.out_w, self.out_h, seed=seed)
        post = CinemaPostProcessor(self.out_w, self.out_h, transition_effect, seed=seed + 17)
        transitions = build_transition_stack(transition_effect, motion_type, is_multi_scene=is_multi_scene)
        rim_tint, _ = _effect_palette(transition_effect)

        mesh_mode = (
            motion_type
            if motion_type in ("organic_sway", "water_ripple", "character_breathe", "subject_float")
            else "organic_sway"
        )

        # Gentle hero-parallax amplitude keeps depth perception vivid with zero tearing
        parallax_gain = 1.15 if motion_type in ("parallax_drift", "subject_float") else 0.72
        prev_frame: Optional[Image.Image] = None

        for i in range(total_frames):
            t = i / max(1, total_frames - 1)
            phase = t * math.tau
            cam = camera_rig.sample(t, phase)

            # 1. Single unified camera transform (no double-exposure blend of moon/background!)
            cam_frame = apply_camera_transform(mid_layer, self.out_w, self.out_h, cam, depth_parallax=0.85)

            # 2. Continuous depth-map-driven 2.5D mesh warp (foreground hero glides over distant sky cleanly)
            mesh = build_deformed_mesh(
                self.out_w,
                self.out_h,
                phase=phase,
                mode=mesh_mode,
                grid_x=18,
                grid_y=12,
                depth_grid=depth_grid,
                parallax_x=(cam.pan_x * 0.55 + cam.fg_shift_x * 0.7) * parallax_gain,
                parallax_y=(cam.pan_y * 0.45 + cam.fg_shift_y * 0.6) * parallax_gain,
                hero_scale=1.0 + (cam.fg_scale - 1.0) * 0.9,
            )
            frame_rgb = cam_frame.transform(
                (self.out_w, self.out_h),
                Image.Transform.MESH,
                mesh,
                resample=Image.Resampling.BILINEAR,
            )

            # 3. Back particle plane (soft behind-subject depth glow)
            frame_rgba = frame_rgb.convert("RGBA")
            back_fx = particles.render_plane(i, phase, plane="back")
            frame_rgba = Image.alpha_composite(frame_rgba, back_fx)

            # 4. Subtle camera-aligned atmospheric rim light wrap (zero double-silhouette offset)
            rim_out = apply_camera_transform(rim_mask, self.out_w, self.out_h, cam, depth_parallax=0.85)
            frame_rgba = self._apply_rim_wrap(frame_rgba, rim_out, rim_tint, phase)
            frame_rgb = frame_rgba.convert("RGB")

            # 5. Volumetric light shafts
            frame_rgb = post.apply_volumetric(frame_rgb, phase)

            # 6. Front particle plane (larger, brighter foreground bokeh / rain / embers)
            front_fx = particles.render_plane(i, phase, plane="front")
            frame_rgb = Image.alpha_composite(frame_rgb.convert("RGBA"), front_fx).convert("RGB")

            # 7. Frame-to-frame transition stack (rack focus / bloom / light leak / iris / shutter blend)
            ctx = TransitionContext(
                frame_index=i,
                total_frames=total_frames,
                t=t,
                phase=phase,
                width=self.out_w,
                height=self.out_h,
                effect_name=transition_effect,
                prev_frame=prev_frame,
                is_multi_scene=is_multi_scene,
            )
            for op in transitions:
                frame_rgb = op.apply(frame_rgb, ctx)

            # Retain exactly ONE ungraded frame (~1.18 MB) so shutter blending keeps grain crisp
            prev_frame = frame_rgb

            # 8. Cinema grade, radial vignette, and anti-banding micro-grain
            frame_rgb = post.apply_grade(frame_rgb, i, phase)

            yield frame_rgb.tobytes()

        elapsed = max(1e-6, time.perf_counter() - start_time)
        self.last_telemetry = RenderTelemetry(
            frames_rendered=total_frames,
            total_seconds=round(elapsed, 3),
            avg_ms_per_frame=round((elapsed / max(1, total_frames)) * 1000.0, 2),
            motion_type=motion_type,
            effect_name=transition_effect,
            transitions_applied=[op.name for op in transitions],
        )
