"""Non-blocking focus timer and offline 7-day focus statistics."""
from collections import deque
import math
from pathlib import Path
import time
import uuid
from ..platform.paths import DATA_DIR
from .storage import read_json, write_json

KEEP_DAYS = 120


def local_day(wall: float | None = None) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(time.time() if wall is None else wall))


class FocusSession:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.phase = "idle"
        self.paused = False
        self.deadline = 0.0
        self.held = 0.0
        self.break_seconds = 300
        self.session_id = ""
        self.planned = 0
        self.offline_events: list[str] = []

    def start(self, minutes: int = 25, break_minutes: int = 5):
        if not 1 <= minutes <= 180 or not 1 <= break_minutes <= 60:
            raise ValueError("Invalid session duration")
        self.phase, self.paused = "focus", False
        self.deadline = self.clock() + minutes * 60
        self.break_seconds = break_minutes * 60
        self.planned = minutes * 60
        self.session_id = uuid.uuid4().hex[:16]

    def focused_seconds(self) -> int:
        if self.phase != "focus":
            return 0
        return max(0, min(self.planned, self.planned - self.remaining))

    @property
    def active(self) -> bool:
        return self.phase in ("focus", "break")

    @property
    def remaining(self) -> int:
        if not self.active:
            return 0
        return max(0, math.ceil(self.held if self.paused else self.deadline - self.clock()))

    @property
    def progress(self) -> float:
        """Return completion ratio in [0.0, 1.0] for the active phase."""
        if self.phase == "focus" and self.planned > 0:
            rem = self.held if self.paused else max(0.0, self.deadline - self.clock())
            return max(0.0, min(1.0, 1.0 - rem / self.planned))
        if self.phase == "break" and self.break_seconds > 0:
            rem = self.held if self.paused else max(0.0, self.deadline - self.clock())
            return max(0.0, min(1.0, 1.0 - rem / self.break_seconds))
        return 0.0

    @property
    def quiet(self) -> bool:
        return self.phase == "focus"

    def pause_resume(self):
        if not self.active:
            return
        if self.paused:
            self.deadline = self.clock() + self.held
        else:
            self.held = max(0.0, self.deadline - self.clock())
        self.paused = not self.paused

    def stop(self):
        self.phase, self.paused = "idle", False

    def poll(self) -> str | None:
        if self.paused or not self.active or self.clock() < self.deadline:
            return None
        if self.phase == "focus":
            self.phase = "break"
            self.deadline += self.break_seconds
            if self.clock() >= self.deadline:
                self.phase = "ready"
                return "break_done"
            return "focus_done"
        self.phase = "ready"
        return "break_done"

    def snapshot(self, wall_time: float | None = None) -> dict:
        rem = max(0.0, self.held if self.paused else self.deadline - self.clock())
        return {
            "version": 1,
            "phase": self.phase,
            "paused": self.paused,
            "remaining": rem if self.active else 0,
            "break_seconds": self.break_seconds,
            "saved_at": time.time() if wall_time is None else wall_time,
            "session_id": self.session_id,
            "planned": self.planned,
        }

    def restore(self, raw, wall_time: float | None = None) -> bool:
        self.stop()
        self.offline_events = []
        if not isinstance(raw, dict) or type(raw.get("version")) is not int or raw["version"] != 1:
            return False
        phase = raw.get("phase")
        if phase not in ("focus", "break", "ready", "idle") or type(raw.get("paused")) is not bool:
            return False
        for key, maximum in (("remaining", 10800), ("break_seconds", 3600), ("saved_at", 1e12)):
            val = raw.get(key)
            if type(val) not in (int, float) or not math.isfinite(val) or not 0 <= val <= maximum:
                return False
        if raw["break_seconds"] < 60:
            return False
        self.break_seconds = raw["break_seconds"]
        sid = raw.get("session_id")
        self.session_id = sid if isinstance(sid, str) and 0 < len(sid) <= 32 and sid.isalnum() else uuid.uuid4().hex[:16]
        planned = raw.get("planned")
        self.planned = planned if type(planned) is int and 60 <= planned <= 10800 else int(min(10800, raw["remaining"]))
        self.phase = phase
        if phase in ("idle", "ready"):
            return True
        now = time.time() if wall_time is None else wall_time
        elapsed = now - raw["saved_at"]
        rem = raw["remaining"]
        self.paused = raw["paused"] or elapsed < -2
        if not self.paused:
            rem -= max(0.0, elapsed)
        if rem <= 0 and not self.paused:
            if phase == "focus":
                rem += self.break_seconds
                self.phase = "break"
                self.offline_events.append("focus_done")
            if rem <= 0:
                self.phase = "ready"
                self.offline_events.append("break_done")
        self.held = max(0.0, rem)
        self.deadline = self.clock() + self.held
        return True

    @property
    def label(self) -> str:
        if self.phase == "idle":
            return "未开始专注"
        if self.phase == "ready":
            return "休息完成 · 随时开始下一轮"
        m, s = divmod(self.remaining, 60)
        return f"{'专注' if self.phase == 'focus' else '休息'} {m:02}:{s:02}" + (" · 已暂停" if self.paused else "")


def save_session(session: FocusSession, path: Path | None = None) -> bool:
    return write_json(path or DATA_DIR / "session.json", session.snapshot(), indent=None)


def load_session(session: FocusSession, path: Path | None = None) -> bool:
    raw = read_json(path or DATA_DIR / "session.json")
    return session.restore(raw) if raw is not None else False


class FocusStats:
    """Idempotent local daily focus totals with structured 7-day history for charts."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else None
        self.days: dict[str, dict[str, int]] = {}
        self.credited: deque[str] = deque(maxlen=64)
        self.load()

    def load(self) -> bool:
        self.days, self.credited = {}, deque(maxlen=64)
        raw = read_json(self.path)
        if not isinstance(raw, dict) or raw.get("version") != 1:
            return False
        days = raw.get("days")
        if isinstance(days, dict):
            for day, item in days.items():
                if not (isinstance(day, str) and len(day) == 10 and day[4] == "-" and day[7] == "-" and isinstance(item, dict)):
                    continue
                clean = {}
                for key, limit in (("focus_seconds", 86400), ("completed", 500), ("breaks", 500), ("stopped", 500)):
                    val = item.get(key, 0)
                    clean[key] = val if type(val) is int and 0 <= val <= limit else 0
                self.days[day] = clean
        for key in raw.get("credited", [])[-64:]:
            if isinstance(key, str) and len(key) <= 80:
                self.credited.append(key)
        return True

    def save(self) -> bool:
        if not self.path:
            return True
        for day in sorted(self.days)[:-KEEP_DAYS]:
            del self.days[day]
        return write_json(self.path, {"version": 1, "days": self.days, "credited": list(self.credited)}, indent=1)

    def credit(self, session_id: str, kind: str, seconds: int = 0, wall: float | None = None) -> bool:
        if not session_id or kind not in ("focus", "partial", "break"):
            return False
        key = f"{session_id}:{kind}"
        if key in self.credited or (
            kind in ("focus", "partial") and {f"{session_id}:focus", f"{session_id}:partial"} & set(self.credited)
        ):
            return False
        day = self.days.setdefault(local_day(wall), {"focus_seconds": 0, "completed": 0, "breaks": 0, "stopped": 0})
        if kind == "focus":
            day["completed"] += 1
            day["focus_seconds"] = min(86400, day["focus_seconds"] + max(0, int(seconds)))
        elif kind == "partial":
            if seconds < 60:
                return False
            day["stopped"] += 1
            day["focus_seconds"] = min(86400, day["focus_seconds"] + int(seconds))
        else:
            day["breaks"] += 1
        self.credited.append(key)
        try:
            self.save()
        except OSError:
            pass
        return True

    def clear(self):
        self.days.clear()
        self.save()

    def today(self, wall: float | None = None) -> dict[str, int]:
        return self.days.get(local_day(wall), {"focus_seconds": 0, "completed": 0, "breaks": 0, "stopped": 0})

    def recent_days(self, span: int = 7, wall: float | None = None) -> list[dict]:
        """Return oldest-to-newest list of {day, label, minutes, completed, is_today}."""
        now = time.time() if wall is None else wall
        out = []
        for offset in range(span - 1, -1, -1):
            day = local_day(now - offset * 86400)
            item = self.days.get(day)
            out.append({
                "day": day,
                "label": day[5:],
                "minutes": item["focus_seconds"] // 60 if item else 0,
                "completed": item["completed"] if item else 0,
                "is_today": offset == 0,
            })
        return out
