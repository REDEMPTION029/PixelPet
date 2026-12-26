"""Scene rhythm presets, fullscreen DND, rolling action budget, proximity and wellness."""
from collections import deque
import math
import time

# Single unified preset table coupling rhythm intervals + rolling 60s budget.
SCENE_PRESETS = {
    "quiet": {
        "label": "安静",
        "idle": 20.0, "peek": 20.0, "walk": 60.0, "random": 180.0, "sleep": 600.0,
        "budget": 2,
    },
    "daily": {
        "label": "日常",
        "idle": 10.0, "peek": 10.0, "walk": 25.0, "random": 55.0, "sleep": 180.0,
        "budget": 6,
    },
    "lively": {
        "label": "活泼",
        "idle": 5.0, "peek": 5.0, "walk": 14.0, "random": 30.0, "sleep": 150.0,
        "budget": 10,
    },
}

COSTS = {"walk": 2, "random": 2, "sleep": 2, "speech": 1}

WATER_LINES = (
    "工作一会儿了，喝口温水润润喉吧。",
    "补水时间到，别等口渴才喝水哦。",
    "倒杯水顺便歇 30 秒，眼睛会舒服很多。",
)
STRETCH_LINES = (
    "坐久了，抬头看看远处、活动下肩膀吧。",
    "伸个懒腰松松脖子，再继续会更轻松。",
    "眨眨眼看看窗外，给眼睛放个小假。",
)


def covers_monitor(rect, bounds, tolerance: int = 2) -> bool:
    l, t, r, b = rect
    ml, mt, mr, mb = bounds
    return (
        r > l and b > t
        and l <= ml + tolerance and t <= mt + tolerance
        and r >= mr - tolerance and b >= mb - tolerance
    )


class SceneState:
    def __init__(self, enter_seconds: float = 2.0, exit_seconds: float = 3.0):
        self.enter_seconds = enter_seconds
        self.exit_seconds = exit_seconds
        self.fullscreen = False
        self.candidate = False
        self.since: float | None = None
        self.presentation = False

    def observe(self, detected, now: float, enabled: bool = True) -> bool:
        previous = self.fullscreen
        if not enabled:
            self.fullscreen = self.candidate = False
            self.since = None
        elif detected is not None:
            detected = bool(detected)
            if detected != self.candidate or self.since is None:
                self.candidate, self.since = detected, now
            delay = self.enter_seconds if detected else self.exit_seconds
            if detected != self.fullscreen and now - self.since >= delay:
                self.fullscreen = detected
        else:
            self.since = None
        return previous != self.fullscreen

    @property
    def reason(self) -> str:
        return "演示勿扰" if self.presentation else "全屏勿扰" if self.fullscreen else ""

    @property
    def quiet(self) -> bool:
        return bool(self.reason)


class ActionScheduler:
    """One-shot automatic deadlines with rolling 60s budget; never queues backlogs."""

    def __init__(self, delays: dict[str, float], now: float | None = None, budget: int = 6):
        self.suspended = ""
        self.budget = budget
        self.starts: deque[tuple[float, int]] = deque()
        self.last_start = -math.inf
        self.delays: dict[str, float] = {}
        self.deadlines: dict[str, float] = {}
        self.configure(delays, time.monotonic() if now is None else now)

    def configure(self, delays: dict[str, float], now: float):
        self.delays = dict(delays)
        self.deadlines = {k: now + d for k, d in self.delays.items()}

    def reset(self, now: float, kinds=None):
        for kind in (self.delays if kinds is None else kinds):
            self.deadlines[kind] = now + self.delays[kind]

    def budget_used(self, now: float) -> int:
        while self.starts and self.starts[0][0] <= now - 60.0:
            self.starts.popleft()
        return sum(cost for _, cost in self.starts)

    def record_started(self, kind: str, now: float):
        self.budget_used(now)
        self.starts.append((now, COSTS[kind]))
        self.last_start = now

    def poll(self, now: float, suspended: str = "", blockers: dict[str, str] | None = None) -> str | None:
        blockers = blockers or {}
        if suspended != self.suspended:
            self.reset(now)
            self.suspended = suspended
        due = [k for k in self.delays if now >= self.deadlines[k]]
        eligible = []
        for kind in due:
            if suspended or blockers.get(kind):
                continue
            cost = COSTS[kind]
            if self.budget_used(now) + cost > self.budget:
                continue
            if now - self.last_start < 4.0:
                continue
            eligible.append(kind)
        selected = min(eligible, key=lambda k: self.deadlines[k]) if eligible else None
        for kind in due:
            self.deadlines[kind] = now + self.delays[kind]
        return selected


class Proximity:
    """Hysteresis proximity detector so cursor hover never flickers."""

    def __init__(self, enter_ratio: float = 0.75, exit_ratio: float = 1.1,
                 enter_seconds: float = 2.0, exit_seconds: float = 3.0, cooldown: float = 8.0):
        self.enter_ratio, self.exit_ratio = enter_ratio, exit_ratio
        self.enter_seconds, self.exit_seconds = enter_seconds, exit_seconds
        self.cooldown = cooldown
        self.active = False
        self.side = "left"
        self.near_since: float | None = None
        self.far_since: float | None = None
        self.last_trigger = -math.inf

    def reset(self, now: float | None = None):
        was = self.active
        self.active = False
        self.near_since = self.far_since = None
        if was and now is not None:
            self.last_trigger = now

    def update(self, ratio: float | None, now: float, allowed: bool = True, side: str = "left") -> str | None:
        if not allowed or ratio is None or not math.isfinite(ratio) or ratio < 0:
            if self.active:
                self.reset(now)
                return "exit"
            self.near_since = self.far_since = None
            return None
        if not self.active:
            if ratio <= self.enter_ratio and now - self.last_trigger >= self.cooldown:
                if self.near_since is None:
                    self.near_since = now
                if now - self.near_since >= self.enter_seconds:
                    self.active, self.side = True, side
                    self.near_since = self.far_since = None
                    self.last_trigger = now
                    return "enter"
            else:
                self.near_since = None
            return None
        if ratio >= self.exit_ratio:
            if self.far_since is None:
                self.far_since = now
            if now - self.far_since >= self.exit_seconds:
                self.reset(now)
                return "exit"
        else:
            self.far_since = None
        return None


def cursor_ratio(cursor, x: float, y: float, width: float, height: float) -> tuple[float, str]:
    cx, cy = x + width / 2.0, y + height * 0.45
    dx, dy = cursor[0] - cx, cursor[1] - cy
    return math.hypot(dx, dy) / max(1.0, width), ("left" if dx < 0 else "right")


class WellnessReminder:
    def __init__(self, interval_minutes: int = 0, now: float | None = None):
        self.minutes = 0
        self.turn = 0
        self.deadline = 0.0
        self.configure(interval_minutes, now)

    def configure(self, interval_minutes: int, now: float | None = None):
        self.minutes = interval_minutes if interval_minutes in (0, 30, 45, 60) else 0
        t = time.monotonic() if now is None else now
        self.deadline = t + self.minutes * 60.0 if self.minutes else 0.0

    def poll(self, now: float, suppressed: bool = False):
        if not self.minutes or now < self.deadline:
            return None
        self.deadline = now + self.minutes * 60.0
        if suppressed:
            return None
        kind = "water" if self.turn % 2 == 0 else "stretch"
        pool = WATER_LINES if kind == "water" else STRETCH_LINES
        line = pool[(self.turn // 2) % len(pool)]
        self.turn += 1
        return kind, line
