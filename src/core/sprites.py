"""Lazy-decoding sprite library, bounded GDI+ surface cache, and frame player."""
from collections import OrderedDict
import json
import math
from pathlib import Path
from ..platform.paths import ROOT


class SpriteLibrary:
    """Validates frame metadata at startup without decoding all PNGs into RAM upfront."""

    CANVAS = (512, 512)

    def __init__(self, root: Path | None = None):
        self.root = (Path(root) if root else ROOT / "assets").resolve()
        self.paths: dict[str, list[Path]] = {}
        self.meta: dict[str, dict] = {}
        self.head_tops: dict[Path, int] = {}
        self._load_metadata()
        self.canvas = self.CANVAS

    def _load_metadata(self):
        specs = json.loads((self.root / "frame_meta.json").read_text(encoding="utf-8-sig"))
        for action, spec in specs.items():
            if "frame_files" in spec:
                paths = []
                for name in spec["frame_files"]:
                    path = (self.root / name).resolve()
                    if not path.is_relative_to(self.root) or not path.is_file():
                        raise ValueError(f"Invalid frame reference: {name}")
                    paths.append(path)
            else:
                paths = sorted((self.root / action).glob(f"{action}_[0-9][0-9].png"))
            if not paths:
                continue
            duration = spec.get("duration_ms", 200)
            if not isinstance(duration, (int, float)) or not 10 <= duration <= 10000:
                raise ValueError(f"Invalid frame duration in {action}")
            durations = spec.get("frame_durations_ms")
            if durations is not None and (
                len(durations) != len(paths)
                or any(not isinstance(d, (int, float)) or not 10 <= d <= 10000 for d in durations)
            ):
                raise ValueError(f"Invalid per-frame timing in {action}")
            if not 0 <= spec.get("loop_start", 0) < len(paths):
                raise ValueError(f"Invalid loop start in {action}")
            anchors = spec.get("anchors")
            if anchors and (
                len(anchors) != len(paths)
                or any(
                    len(a) != 2 or any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 512 for v in a)
                    for a in anchors
                )
            ):
                raise ValueError(f"Invalid anchors in {action}")
            if spec.get("base_facing", "left") not in ("left", "right"):
                raise ValueError(f"Invalid base_facing in {action}")
            self.paths[action] = paths
            self.meta[action] = spec

        if not self.paths.get("idle"):
            raise ValueError("Missing idle frames")
        for action, spec in self.meta.items():
            for key in ("enter", "exit", "next"):
                if spec.get(key) and spec[key] not in self.paths:
                    raise ValueError(f"Missing {key} animation in {action}")

    @property
    def actions(self) -> tuple[str, ...]:
        return tuple(self.paths)

    def frame_count(self, action: str) -> int:
        return len(self.paths[action])

    def total_frames(self) -> int:
        return sum(len(v) for v in self.paths.values())

    def frame_path(self, action: str, index: int) -> Path:
        return self.paths[action][index]

    def head_top(self, action: str, index: int, imaging) -> int:
        """Lazily locate the highest opaque pixel row (in 512px source coordinates)."""
        path = self.frame_path(action, index)
        if path in self.head_tops:
            return self.head_tops[path]
        w, h, data = imaging.decode(path)
        top = next((y for y in range(h) if max(data[y * w * 4 + 3:(y + 1) * w * 4:4], default=0) >= 128), 0)
        self.head_tops[path] = top
        return top


class Player:
    def __init__(self, library: SpriteLibrary):
        self.library = library
        self.action = ""
        self.index = 0
        self.elapsed = 0.0
        self.once = False
        self.cycle_intervals: dict[str, float] = {}
        self.play("idle")

    def set_cycle_interval(self, action: str, seconds: float):
        self.cycle_intervals[action] = seconds
        if self.action == action and not self.once:
            self.index, self.elapsed = 0, 0.0

    def play(self, action: str, once: bool = False):
        action = action if action in self.library.paths else "idle"
        self.action, self.index, self.elapsed = action, 0, 0.0
        self.once = once or not self.library.meta[action].get("loop", True)

    def advance(self, seconds: float):
        if not self.once and math.isinf(self.cycle_intervals.get(self.action, 0)):
            self.index, self.elapsed = 0, 0.0
            return None
        self.elapsed += max(0.0, seconds) * 1000.0
        finished = None
        for _ in range(1000):
            spec = self.library.meta[self.action]
            durations = spec.get("frame_durations_ms")
            duration = durations[self.index] if durations else spec.get("duration_ms", 200)
            if not self.once and self.index == 0 and self.action in self.cycle_intervals:
                cycle = sum(durations) if durations else duration * self.library.frame_count(self.action)
                duration += max(0.0, self.cycle_intervals[self.action] * 1000.0 - cycle)
            if self.elapsed < duration:
                break
            self.elapsed -= duration
            self.index += 1
            if self.index == self.library.frame_count(self.action):
                if self.once:
                    finished = self.action
                    carry = self.elapsed
                    self.play(spec.get("next") or "idle")
                    self.elapsed = carry
                    break
                self.index = spec.get("loop_start", 0)
        return finished

    @property
    def frame_path(self) -> Path:
        return self.library.frame_path(self.action, self.index)

    @property
    def anchor(self) -> tuple[float, float]:
        anchors = self.library.meta[self.action].get("anchors")
        return tuple(anchors[self.index]) if anchors else (256.0, 496.0)


class SpriteCache:
    """Bounded LRU cache of scaled GDI DIB surfaces; decodes frames strictly on demand."""

    def __init__(self, imaging, create_surface, limit: int = 48, byte_budget: int = 16 * 1024 * 1024):
        self.imaging = imaging
        self.create = create_surface
        self.limit = limit
        self.byte_budget = max(4 * 1024 * 1024, byte_budget)
        self.items: OrderedDict = OrderedDict()
        self.bytes = 0

    def get(self, player: Player, scale: float, flip: bool):
        key = (player.frame_path, round(scale, 5), bool(flip))
        if key not in self.items:
            w, h, pixels = self.imaging.decode_scaled(player.frame_path, scale, flip)
            size = w * h * 4
            while self.items and (self.bytes + size > self.byte_budget or len(self.items) >= self.limit):
                _, old = self.items.popitem(last=False)
                self.bytes -= old.width * old.height * 4
                old.close()
            self.items[key] = self.create(w, h, pixels)
            self.bytes += size
        self.items.move_to_end(key)
        return self.items[key]

    def clear(self):
        for surf in self.items.values():
            surf.close()
        self.items.clear()
        self.bytes = 0
