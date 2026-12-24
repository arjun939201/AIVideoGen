"""Keyframe interpolation, easing curves, and secondary-motion oscillators."""

import math
from dataclasses import dataclass, field
from typing import Callable, List, Sequence, Tuple


def clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if value < lo else hi if value > hi else value


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def linear(t: float) -> float:
    return clamp(t)


def smoothstep(t: float) -> float:
    x = clamp(t)
    return x * x * (3.0 - 2.0 * x)


def smootherstep(t: float) -> float:
    x = clamp(t)
    return x * x * x * (x * (x * 6.0 - 15.0) + 10.0)


def ease_in_out_cubic(t: float) -> float:
    x = clamp(t)
    if x < 0.5:
        return 4.0 * x * x * x
    return 1.0 - ((-2.0 * x + 2.0) ** 3) / 2.0


def ease_out_cubic(t: float) -> float:
    x = clamp(t)
    return 1.0 - (1.0 - x) ** 3


def ease_in_cubic(t: float) -> float:
    x = clamp(t)
    return x * x * x


def ease_out_expo(t: float) -> float:
    x = clamp(t)
    return 1.0 if x >= 1.0 else 1.0 - (2.0 ** (-10.0 * x))


def ease_out_back(t: float, overshoot: float = 1.45) -> float:
    x = clamp(t)
    c3 = overshoot + 1.0
    return 1.0 + c3 * ((x - 1.0) ** 3) + overshoot * ((x - 1.0) ** 2)


def damped_spring(t: float, stiffness: float = 7.5, damping: float = 4.2) -> float:
    """Smooth spring curve starting at 0, gently settling toward 1."""
    x = clamp(t)
    return 1.0 - math.exp(-damping * x) * math.cos(stiffness * x)


def envelope(t: float, fade_in: float = 0.14, fade_out: float = 0.14) -> float:
    """Smooth 0 -> 1 -> 0 envelope across a normalized clip timeline."""
    x = clamp(t)
    attack = smoothstep(x / max(1e-4, fade_in)) if x < fade_in else 1.0
    release = smoothstep((1.0 - x) / max(1e-4, fade_out)) if x > (1.0 - fade_out) else 1.0
    return attack * release


def organic_osc(phase: float, harmonics: Sequence[Tuple[float, float, float]]) -> float:
    """Sums layered sine harmonics `(freq, amp, offset)` for non-robotic living motion."""
    total = 0.0
    for freq, amp, offset in harmonics:
        total += amp * math.sin(phase * freq + offset)
    return total


EASING_FUNCTIONS = {
    "linear": linear,
    "smoothstep": smoothstep,
    "smootherstep": smootherstep,
    "ease_in_out_cubic": ease_in_out_cubic,
    "ease_out_cubic": ease_out_cubic,
    "ease_in_cubic": ease_in_cubic,
    "ease_out_expo": ease_out_expo,
    "ease_out_back": ease_out_back,
    "damped_spring": damped_spring,
}


def get_easing(name: str) -> Callable[[float], float]:
    return EASING_FUNCTIONS.get((name or "").strip().lower(), ease_in_out_cubic)


@dataclass(frozen=True)
class Keyframe:
    t: float
    value: float
    easing: str = "ease_in_out_cubic"


@dataclass
class KeyframeTrack:
    """Evaluates sorted scalar keyframes with per-segment easing."""

    keyframes: List[Keyframe] = field(default_factory=list)

    def __post_init__(self):
        self.keyframes.sort(key=lambda kf: kf.t)

    def sample(self, t: float, default: float = 0.0) -> float:
        if not self.keyframes:
            return default
        x = clamp(t)
        if x <= self.keyframes[0].t:
            return self.keyframes[0].value
        if x >= self.keyframes[-1].t:
            return self.keyframes[-1].value

        for idx in range(len(self.keyframes) - 1):
            a = self.keyframes[idx]
            b = self.keyframes[idx + 1]
            if a.t <= x <= b.t:
                span = max(1e-6, b.t - a.t)
                local_t = (x - a.t) / span
                eased = get_easing(b.easing)(local_t)
                return lerp(a.value, b.value, eased)

        return self.keyframes[-1].value
