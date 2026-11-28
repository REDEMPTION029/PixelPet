"""Pure motion easing and settle curves; zero Win32 dependencies."""
import math


def _bezier_sample(p1, p2, u):
    inv = 1.0 - u
    return 3.0 * inv * inv * u * p1 + 3.0 * inv * u * u * p2 + u * u * u


def _bezier_slope(p1, p2, u):
    inv = 1.0 - u
    return 3.0 * inv * inv * p1 + 6.0 * inv * u * (p2 - p1) + 3.0 * u * u * (1.0 - p2)


def cubic_bezier(p1x, p1y, p2x, p2y, t):
    """Evaluate a monotonic cubic-bezier(p1x, p1y, p2x, p2y) at progress t in [0, 1]."""
    t = max(0.0, min(1.0, float(t)))
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    lo, hi = 0.0, 1.0
    u = t
    for _ in range(8):
        x = _bezier_sample(p1x, p2x, u)
        err = x - t
        if abs(err) < 1e-6:
            break
        if err < 0.0:
            lo = u
        else:
            hi = u
        slope = _bezier_slope(p1x, p2x, u)
        if abs(slope) > 1e-6:
            nxt = u - err / slope
            if lo < nxt < hi:
                u = nxt
                continue
        u = 0.5 * (lo + hi)
    return max(0.0, min(1.0, _bezier_sample(p1y, p2y, u)))


def ease_out_pop(t):
    """Crisp entrance curve matching cubic-bezier(0.22, 1, 0.36, 1)."""
    return cubic_bezier(0.22, 1.0, 0.36, 1.0, t)


def smoothstep(t):
    """Smooth Hermite fade curve in [0, 1]."""
    t = max(0.0, min(1.0, float(t)))
    return t * t * (3.0 - 2.0 * t)


def settle_offset(elapsed, duration=0.22, amplitude=10.0):
    """Lightly damped landing cushion that settles cleanly to 0.0 at duration."""
    if duration <= 0.0 or elapsed >= duration or elapsed < 0.0:
        return 0.0
    u = elapsed / duration
    return amplitude * math.exp(-10.0 * u) * math.cos(11.0 * u)
