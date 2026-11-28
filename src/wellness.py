"""Gentle offline wellness micro-reminders (water / posture / stretch)."""
import time

REMINDER_CHOICES = (0, 30, 45, 60)
WATER_LINES = (
    '工作一会儿了，喝口温水润润喉吧。',
    '补水时间到，别等口渴才喝水哦。',
    '倒杯水顺便歇 30 秒，眼睛会舒服很多。',
)
STRETCH_LINES = (
    '坐久了，抬头看看远处、活动下肩膀吧。',
    '伸个懒腰松松脖子，再继续会更轻松。',
    '眨眨眼看看窗外，给眼睛放个小假。',
)


class WellnessReminder:
    """Scene-respecting periodic reminder; never queues backlogs during quiet periods."""

    def __init__(self, interval_minutes=0, now=None):
        self.minutes = interval_minutes if interval_minutes in REMINDER_CHOICES else 0
        self.turn = 0
        now = time.monotonic() if now is None else now
        self.deadline = now + self.minutes * 60 if self.minutes else 0.0

    def configure(self, interval_minutes, now=None):
        self.minutes = interval_minutes if interval_minutes in REMINDER_CHOICES else 0
        now = time.monotonic() if now is None else now
        self.deadline = now + self.minutes * 60 if self.minutes else 0.0

    def poll(self, now, suppressed=False):
        """Return ('water'|'stretch', line) when due and allowed; else None."""
        if not self.minutes or now < self.deadline:
            return None
        self.deadline = now + self.minutes * 60
        if suppressed:
            return None  # Drop during focus/DND; never pile up alerts.
        kind = 'water' if self.turn % 2 == 0 else 'stretch'
        pool = WATER_LINES if kind == 'water' else STRETCH_LINES
        line = pool[(self.turn // 2) % len(pool)]
        self.turn += 1
        return kind, line
