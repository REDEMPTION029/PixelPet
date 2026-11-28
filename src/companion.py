"""Hysteresis for the 'notice the cursor' reaction and weighted, non-repeating variants."""
import math
import random
from collections import deque


class Proximity:
    """Enter after a continuous near dwell, exit after a continuous far dwell, then cool down.

    Distances are normalised by the character height, so the behaviour is the same at
    every scale/DPI. Only the instantaneous cursor position is used; nothing is logged.
    """

    def __init__(self, enter_ratio=.75, exit_ratio=1.1, enter_seconds=2, exit_seconds=3, cooldown=8):
        self.enter_ratio, self.exit_ratio = enter_ratio, exit_ratio
        self.enter_seconds, self.exit_seconds, self.cooldown = enter_seconds, exit_seconds, cooldown
        self.active = False
        self.since = None
        self.ready_at = -math.inf
        self.side = 'left'

    def reset(self, now=None):
        was = self.active
        self.active, self.since = False, None
        if was and now is not None:
            self.ready_at = now + self.cooldown
        return was

    def update(self, ratio, now, allowed=True, side='left'):
        """Return 'enter', 'exit' or None."""
        if not allowed or ratio is None:
            return 'exit' if self.reset(now) else None
        if not self.active:
            if ratio <= self.enter_ratio and now >= self.ready_at:
                if self.since is None:
                    self.since = now
                if now - self.since >= self.enter_seconds:
                    self.active, self.since, self.side = True, None, side
                    return 'enter'
            else:
                self.since = None
            return None
        if ratio >= self.exit_ratio:
            if self.since is None:
                self.since = now
            if now - self.since >= self.exit_seconds:
                self.reset(now)
                return 'exit'
        else:
            self.since = None
        return None


def cursor_ratio(cursor, x, y, width, height):
    """Distance from the cursor to the character's upper-body centre, in character heights."""
    cx, cy = x + width / 2, y + height * .45
    return math.hypot(cursor[0] - cx, cursor[1] - cy) / max(1, height), ('right' if cursor[0] > cx else 'left')


class VariantPicker:
    """Weighted choice that never plays the same variant three times in a row."""

    def __init__(self, rng=None, memory=6):
        self.rng = rng or random.Random()
        self.recent = deque(maxlen=memory)

    def pick(self, weights):
        options = {a: w for a, w in weights.items() if w > 0}
        if not options:
            return None
        if len(self.recent) >= 2 and self.recent[-1] == self.recent[-2] and len(options) > 1:
            options.pop(self.recent[-1], None)
        if self.recent and self.recent[-1] in options and len(options) > 1:
            options[self.recent[-1]] = options[self.recent[-1]] / 2
        total = sum(options.values())
        point = self.rng.random() * total
        for action, weight in options.items():
            point -= weight
            if point < 0:
                break
        self.recent.append(action)
        return action
