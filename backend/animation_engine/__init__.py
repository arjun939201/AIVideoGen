"""FrameFlow Studio 2.5D Frame-to-Frame Animation & Transition Engine."""

from .camera import CameraState, VirtualCameraRig, apply_camera_transform, build_deformed_mesh
from .compositor import FrameComposer, RenderTelemetry
from .depth import DepthLayerBundle, build_depth_layers, estimate_depth_mask
from .easing import EASING_FUNCTIONS, Keyframe, KeyframeTrack, get_easing
from .effects import CinemaPostProcessor, DepthParticleSystem
from .transitions import (
    BloomFadeTransition,
    FrameTransition,
    IrisRevealTransition,
    LightLeakSweepTransition,
    RackFocusTransition,
    TemporalShutterBlend,
    TransitionContext,
    build_transition_stack,
    choreograph_scene_transitions,
)

__all__ = [
    "CameraState",
    "VirtualCameraRig",
    "apply_camera_transform",
    "build_deformed_mesh",
    "FrameComposer",
    "RenderTelemetry",
    "DepthLayerBundle",
    "build_depth_layers",
    "estimate_depth_mask",
    "EASING_FUNCTIONS",
    "Keyframe",
    "KeyframeTrack",
    "get_easing",
    "CinemaPostProcessor",
    "DepthParticleSystem",
    "BloomFadeTransition",
    "FrameTransition",
    "IrisRevealTransition",
    "LightLeakSweepTransition",
    "RackFocusTransition",
    "TemporalShutterBlend",
    "TransitionContext",
    "build_transition_stack",
    "choreograph_scene_transitions",
]
