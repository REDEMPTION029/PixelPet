"""One-shot automatic deadlines and bounded explanations; no backlog or Win32."""
from collections import deque
import math
import time


LABELS = {'walk': '自动散步', 'random': '随机动作', 'sleep': '闲置打盹', 'speech': '闲聊气泡'}
COSTS = {'walk': 2, 'random': 2, 'sleep': 2, 'speech': 1}


class ActionScheduler:
    def __init__(self, delays, now=None, budget=6):
        self.history = deque(maxlen=30)
        self.suspended = ''
        self.budget = budget
        self.starts = deque()
        self.last_start = -math.inf
        self.configure(delays, time.monotonic() if now is None else now)

    def note(self, kind, reason, now=None):
        self.history.append({'time': time.strftime('%H:%M:%S'), 'kind': kind,
                             'reason': reason, 'at': time.monotonic() if now is None else now})

    def configure(self, delays, now):
        self.delays = dict(delays)
        self.deadlines = {k: now + d for k, d in self.delays.items()}

    def reset(self, now, kinds=None):
        for kind in (self.delays if kinds is None else kinds):
            self.deadlines[kind] = now + self.delays[kind]

    def budget_used(self, now):
        while self.starts and self.starts[0][0] <= now - 60:
            self.starts.popleft()
        return sum(cost for _, cost in self.starts)

    def record_started(self, kind, now):
        """Charge only accepted automatic events; manual/timer actions never call this."""
        self.budget_used(now)
        self.starts.append((now, COSTS[kind]))
        self.last_start = now

    def poll(self, now, suspended='', blockers=None):
        """Drop suppressed/competing events. Resuming a scene starts fresh intervals."""
        blockers = blockers or {}
        if suspended != self.suspended:
            self.note('场景', f'暂停自动事件：{suspended}' if suspended else '自动事件恢复，重新等待间隔', now)
            self.reset(now)
            self.suspended = suspended
            # Keep the rolling quota: toggling a scene cannot bypass the minute cap.
            # Reset deadlines instead of paying back missed events.
        due = [k for k in self.delays if now >= self.deadlines[k]]
        eligible = []
        for kind in due:
            reason = suspended or blockers.get(kind)
            if reason:
                self.note(LABELS[kind], f'已延后：{reason}；丢弃本次，不补播', now)
            else:
                cost = COSTS[kind]
                if self.budget_used(now) + cost > self.budget:
                    self.note(LABELS[kind], f'每分钟预算不足（需 {cost} 点），丢弃本次', now)
                elif now - self.last_start < 4:
                    self.note(LABELS[kind], '自动动作最短间隔 4 秒，丢弃本次', now)
                else:
                    eligible.append(kind)
        selected = min(eligible, key=lambda k: self.deadlines[k]) if eligible else None
        # Consume *all* expired deadlines, including those competing with the winner.
        for kind in due:
            self.deadlines[kind] = now + self.delays[kind]
            if kind != selected and kind in eligible:
                self.note(LABELS[kind], '本轮让位给其他动作，不排队', now)
        if selected:
            self.note(LABELS[selected], '到点，准备触发', now)
        return selected

    def summary(self, now):
        lines = [f'滚动 60 秒预算：已用 {self.budget_used(now)} / {self.budget} 点',
                 '散步 / 随机动作 / 打盹各 2 点，闲聊 1 点；手动与计时结束不占预算。',
                 '待机与贴边循环另按动画节奏播放。']
        for kind, deadline in self.deadlines.items():
            wait = deadline - now
            lines.append(f'{LABELS[kind]}：' + ('已关闭' if math.isinf(wait) else f'约 {max(0, math.ceil(wait))} 秒后检查'))
        return '\r\n'.join(lines)
