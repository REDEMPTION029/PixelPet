"""Pure-math easing curves for lightweight desktop micro-interactions."""
import math


def _bezier_sample(p1: float, p2: float, u: float) -> float:
    inv = 1.0 - u
    return 3.0 * inv * inv * u * p1 + 3.0 * inv * u * u * p2 + u * u * u


def _bezier_slope(p1: float, p2: float, u: float) -> float:
    inv = 1.0 - u
    return 3.0 * inv * inv * p1 + 6.0 * inv * u * (p2 - p1) + 3.0 * u * u * (1.0 - p2)


def cubic_bezier(p1x: float, p1y: float, p2x: float, p2y: float, t: float) -> float:
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    u = t
    for _ in range(6):
        err = _bezier_sample(p1x, p2x, u) - t
        if abs(err) < 1e-5:
            break
        slope = _bezier_slope(p1x, p2x, u)
        if abs(slope) < 1e-6:
            break
        u = max(0.0, min(1.0, u - err / slope))
    else:
        lo, hi = 0.0, 1.0
        for _ in range(12):
            mid = 0.5 * (lo + hi)
            if _bezier_sample(p1x, p2x, mid) < t:
                lo = mid
            else:
                hi = mid
        u = 0.5 * (lo + hi)
    return _bezier_sample(p1y, p2y, u)


def ease_out_pop(t: float) -> float:
    """Crisp decelerating ease for overlay entrance."""
    return cubic_bezier(0.22, 1.0, 0.36, 1.0, t)


def smoothstep(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def settle_offset(elapsed: float, duration: float = 0.22, amplitude: float = 10.0) -> float:
    """Damped landing cushion when snapping onto a window top edge."""
    if duration <= 0 or elapsed <= 0.0:
        return amplitude if elapsed <= 0.0 else 0.0
    if elapsed >= duration:
        return 0.0
    t = elapsed / duration
    return amplitude * (1.0 - ease_out_pop(t)) * math.cos(t * math.pi * 0.5)
