"""Desktop geometry, drag inertia, edge docking, window perching and panel fade."""
from collections import deque
import math
import time
from .motion import settle_offset, smoothstep


def fitted_scale(user_scale: float, area, dpi: int = 96) -> float:
    width, height = max(1, area[2] - area[0]), max(1, area[3] - area[1])
    return min(4.0, user_scale * max(96, min(384, dpi)) / 96.0, width / 512.0, height / 512.0)


def clamped_position(x: float, y: float, width: float, height: float, area) -> tuple[float, float]:
    left, top, right, bottom = area
    return max(left, min(x, max(left, right - width))), max(top, min(y, max(top, bottom - height)))


def dragged_position(x: float, y: float, width: float, height: float, area, areas) -> tuple[float, float]:
    if len(areas) < 2:
        return clamped_position(x, y, width, height, area)
    union = (
        min(a[0] for a in areas), min(a[1] for a in areas),
        max(a[2] for a in areas), max(a[3] for a in areas),
    )
    x, y = clamped_position(x, y, width, height, union)
    visible = min(32, width, height)
    x = max(area[0] - width + visible, min(x, area[2] - visible))
    y = max(area[1] - height + visible, min(y, area[3] - visible))
    return x, y


def mirrored_for(direction: str, base_facing: str) -> bool:
    if direction not in ("left", "right") or base_facing not in ("left", "right"):
        raise ValueError("Facing must be left or right")
    return direction != base_facing


def inward_direction(side: str) -> str:
    if side not in ("left", "right"):
        raise ValueError("Unknown screen edge")
    return "right" if side == "left" else "left"


def horizontal_clip(x: float, width: float, area) -> tuple[int, int]:
    return max(0, round(area[0] - x)), min(int(width), round(area[2] - x))


class DragInertia:
    """Recent drag velocity estimator with exponential friction."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.samples: deque[tuple[float, float, float]] = deque()
        self.vx = self.vy = 0.0

    @property
    def active(self) -> bool:
        return bool(self.vx or self.vy)

    def stop(self):
        self.vx = self.vy = 0.0
        self.samples.clear()

    def begin(self, x: float, y: float):
        self.stop()
        self.sample(x, y)

    def sample(self, x: float, y: float):
        now = self.clock()
        self.samples.append((now, x, y))
        while len(self.samples) > 1 and self.samples[0][0] < now - 0.12:
            self.samples.popleft()

    def release(self) -> bool:
        now = self.clock()
        if len(self.samples) < 2 or now - self.samples[-1][0] > 0.1:
            self.stop()
            return False
        start, end = self.samples[0], self.samples[-1]
        elapsed = end[0] - start[0]
        if elapsed < 0.012:
            self.stop()
            return False
        self.vx, self.vy = (end[1] - start[1]) / elapsed, (end[2] - start[2]) / elapsed
        speed = math.hypot(self.vx, self.vy)
        factor = min(1.0, 900.0 / max(1.0, speed)) * math.exp(-7.0 * max(0.0, now - end[0]))
        self.vx *= factor
        self.vy *= factor
        self.samples.clear()
        if math.hypot(self.vx, self.vy) < 35.0:
            self.stop()
        return self.active

    def advance(self, dt: float) -> tuple[float, float]:
        decay = math.exp(-7.0 * max(0.0, dt))
        dist = (1.0 - decay) / 7.0
        dx, dy = self.vx * dist, self.vy * dist
        self.vx *= decay
        self.vy *= decay
        if math.hypot(self.vx, self.vy) < 18.0:
            self.stop()
        return dx, dy


class PanelFade:
    def __init__(self, clock=time.monotonic, hold: float = 5.5, fade: float = 1.1):
        self.clock, self.hold, self.fade = clock, hold, fade
        self.last_touch = clock()

    def touch(self):
        self.last_touch = self.clock()

    @property
    def strength(self) -> float:
        u = max(0.0, min(1.0, 1.0 - (self.clock() - self.last_touch - self.hold) / self.fade))
        return smoothstep(u)


class EdgeDock:
    def __init__(self):
        self.side: str | None = None
        self.area = None
        self.restore = None
        self.start = 0.0
        self.goal = 0.0
        self.elapsed = 0.0

    @staticmethod
    def choose(x: float, width: float, area, margin: int = 14) -> str | None:
        left, _, right, _ = area
        if x <= left + margin:
            return "left"
        if x + width >= right - margin:
            return "right"
        return None

    def begin(self, side: str, area, x: float, y: float, width: float, scale: float, grip_x: float = 160.0):
        self.side, self.area, self.restore = side, area, (x, y)
        self.start, self.elapsed = x, 0.0
        self.goal = area[0] - grip_x * scale if side == "left" else area[2] - (512.0 - grip_x) * scale

    def advance(self, dt: float) -> float:
        self.elapsed = min(0.28, self.elapsed + max(0.0, dt))
        t = self.elapsed / 0.28
        t = 1.0 - (1.0 - t) ** 3
        return self.start + (self.goal - self.start) * t

    def clear(self):
        pos = self.restore
        self.side = self.area = self.restore = None
        return pos


class WindowPerch:
    """Attach the pet gently onto a visible application window's top edge."""

    def __init__(self):
        self.hwnd = None
        self.offset_ratio = 0.5
        self.last_rect = None
        self.settle_elapsed = 0.0
        self.settle_duration = 0.22
        self.settle_amp = 0.0

    @property
    def active(self) -> bool:
        return self.hwnd is not None

    def clear(self) -> bool:
        was = self.hwnd is not None
        self.hwnd = None
        self.last_rect = None
        self.settle_elapsed = 0.0
        self.settle_amp = 0.0
        return was

    @staticmethod
    def find_candidate(pet_x: float, pet_y: float, pet_w: float, pet_h: float, windows, snap: int = 30):
        foot_y = pet_y + pet_h
        center_x = pet_x + pet_w / 2.0
        for hwnd, rect in windows:
            left, top, right, bottom = rect
            if right - left < max(120, pet_w * 0.6) or bottom - top < 80:
                continue
            if top < 40:
                continue
            if left - pet_w * 0.2 <= center_x <= right + pet_w * 0.2 and abs(foot_y - top) <= snap:
                return hwnd, rect
        return None

    def attach(self, hwnd, rect, pet_x: float, pet_w: float, pet_h: float, pet_y: float | None = None):
        left, top, right, _ = rect
        span = max(1.0, (right - left) - pet_w)
        self.hwnd = hwnd
        self.offset_ratio = max(0.0, min(1.0, (pet_x - left) / span))
        self.last_rect = rect
        x, y = self.position_for(rect, pet_w, pet_h)
        self.settle_elapsed = 0.0
        self.settle_amp = max(-18.0, min(18.0, (pet_y - y) if pet_y is not None else -6.0))
        return x, y

    def settle_y(self, dt: float) -> float:
        if not self.hwnd or self.settle_amp == 0.0 or self.settle_elapsed >= self.settle_duration:
            return 0.0
        self.settle_elapsed += max(0.0, dt)
        return settle_offset(self.settle_elapsed, self.settle_duration, self.settle_amp)

    def position_for(self, rect, pet_w: float, pet_h: float) -> tuple[float, float]:
        left, top, right, _ = rect
        span = max(0.0, (right - left) - pet_w)
        return left + span * self.offset_ratio, top - pet_h + round(pet_h * 0.03)

    def follow(self, rect, work_area, pet_w: float, pet_h: float):
        if not self.hwnd or rect is None:
            self.clear()
            return None
        left, top, right, bottom = rect
        wl, wt, wr, wb = work_area
        if right - left < 120 or bottom - top < 80 or top < wt + 24 or top > wb - 16:
            self.clear()
            return None
        x, y = self.position_for(rect, pet_w, pet_h)
        if x + pet_w < wl + 24 or x > wr - 24 or y < wt - 12:
            self.clear()
            return None
        self.last_rect = rect
        return max(wl, min(x, max(wl, wr - pet_w))), max(wt, min(y, max(wt, wb - pet_h)))
