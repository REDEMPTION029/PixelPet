"""Animation priority arbitration and non-repeating variant selection."""
from collections import deque
import math
import random
import time


class Director:
    AUTO, USER, SESSION, DRAG = 1, 3, 4, 10

    def __init__(self, player):
        self.player = player
        self.priority = 0
        self.pending = None
        self.last_user = -math.inf
        self.intent = "idle"
        self.single_action = None

    def request(self, action: str, priority: int = USER, once: bool = False,
                force: bool = False, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        if action not in self.player.library.paths:
            return False
        if not force:
            if (action == self.player.action or action == self.intent) and not (
                once and priority >= self.USER and not self.player.once
            ):
                return False
            if self.player.once:
                if priority < self.priority or priority == self.AUTO:
                    return False
                self.pending = (action, once, priority)
                return True
            if priority == self.AUTO and self.player.action != "idle":
                return False
            if priority == self.USER and now - self.last_user < 0.35:
                return False
        if priority >= self.USER:
            self.last_user = now
        if force:
            self.pending = None
            self.single_action = None
        else:
            exit_action = self.player.library.meta[self.player.action].get("exit")
            if exit_action and exit_action in self.player.library.paths:
                self.pending = (action, once, priority)
                self.single_action = None
                self.priority = priority
                self.player.play(exit_action, once=True)
                return True
        self._start(action, once, priority)
        return True

    def _start(self, action: str, once: bool, priority: int):
        self.priority = priority
        self.intent = action
        spec = self.player.library.meta[action]
        enter = spec.get("enter")
        self.single_action = (action, enter, spec.get("exit")) if once else None
        self.player.play(enter if enter else action, once=True if enter else once)

    def advance(self, dt: float):
        finished = self.player.advance(dt)
        if finished and self.single_action:
            action, enter, exit_action = self.single_action
            if finished == enter and self.player.action == action:
                self.player.once = True
            elif finished == action:
                self.single_action = None
                if exit_action:
                    self.player.play(exit_action, once=True)
                    return finished
        if finished and self.pending:
            self.single_action = None
            action, once, priority = self.pending
            self.pending = None
            exit_action = self.player.library.meta[self.player.action].get("exit")
            if exit_action and self.player.action != action:
                self.pending = (action, once, priority)
                self.priority = priority
                self.player.play(exit_action, once=True)
            else:
                self._start(action, once, priority)
        elif finished and self.player.action == "idle":
            self.priority = 0
            self.intent = "idle"
        return finished

    @property
    def protected(self) -> bool:
        return self.player.once


class VariantPicker:
    """Weighted random selector preventing triple-repeats when alternatives exist."""

    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.recent = deque(maxlen=2)

    def pick(self, weights: dict[str, float]) -> str | None:
        items = [(name, float(w)) for name, w in weights.items() if w > 0]
        if not items:
            return None
        if len(items) == 1:
            chosen = items[0][0]
            self.recent.append(chosen)
            return chosen
        blocked = self.recent[-1] if len(self.recent) == 2 and self.recent[0] == self.recent[1] else None
        pool = [(n, w) for n, w in items if n != blocked] or items
        total = sum(w for _, w in pool)
        roll = self.rng.random() * total
        chosen = pool[-1][0]
        for name, weight in pool:
            roll -= weight
            if roll <= 0:
                chosen = name
                break
        self.recent.append(chosen)
        return chosen
