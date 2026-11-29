"""Temporary scene overrides and stable fullscreen detection, without Win32."""

PRESETS = {
    'quiet': {'animation_frequency': .5, 'idle_interval': 20, 'peek_interval': 20,
              'random_interval': 90, 'walk_interval': 30, 'sleep_interval': 300},
    'daily': {'animation_frequency': 1, 'idle_interval': 10, 'peek_interval': 10,
              'random_interval': 45, 'walk_interval': 10, 'sleep_interval': 180},
    'lively': {'animation_frequency': 1.5, 'idle_interval': 5, 'peek_interval': 5,
               'random_interval': 30, 'walk_interval': 10, 'sleep_interval': 180},
}
MODE_LABELS = {'quiet': '安静', 'daily': '日常', 'lively': '活泼', 'custom': '自定义'}
SCENE_BUDGETS = {'quiet': 2, 'daily': 6, 'lively': 10}


def covers_monitor(rect, bounds, tolerance=2):
    """Visible bounds must cover a whole monitor, not merely its work area."""
    l, t, r, b = rect
    ml, mt, mr, mb = bounds
    return (r > l and b > t and l <= ml + tolerance and t <= mt + tolerance
            and r >= mr - tolerance and b >= mb - tolerance)


class SceneState:
    def __init__(self, enter_seconds=2, exit_seconds=3):
        self.enter_seconds, self.exit_seconds = enter_seconds, exit_seconds
        self.fullscreen = False
        self.candidate = False
        self.since = None
        self.presentation = False

    def observe(self, detected, now, enabled=True):
        previous = self.fullscreen
        if not enabled:
            self.fullscreen = self.candidate = False
            self.since = None
        elif detected is not None:  # An activation gap/API failure is not an exit.
            detected = bool(detected)
            if detected != self.candidate or self.since is None:
                self.candidate, self.since = detected, now
            delay = self.enter_seconds if detected else self.exit_seconds
            if detected != self.fullscreen and now - self.since >= delay:
                self.fullscreen = detected
        else:
            # Unknown samples cannot count towards a continuous dwell period.
            self.since = None
        return previous != self.fullscreen

    @property
    def reason(self):
        return '演示勿扰' if self.presentation else '全屏勿扰' if self.fullscreen else ''

    @property
    def quiet(self):
        return bool(self.reason)
