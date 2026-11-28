"""Offline focus review: per-day totals, idempotent per session and event."""
import json
import os
import time
from collections import deque
from pathlib import Path

KEEP_DAYS = 120


def local_day(wall=None):
    return time.strftime('%Y-%m-%d', time.localtime(time.time() if wall is None else wall))


class FocusStats:
    """Totals are attributed to the local date at the moment an event is credited."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.days = {}
        self.credited = deque(maxlen=64)
        self.load()

    def load(self):
        self.days, self.credited = {}, deque(maxlen=64)
        if not self.path:
            return False
        try:
            raw = json.loads(self.path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            return False
        if not isinstance(raw, dict) or raw.get('version') != 1:
            return False
        days = raw.get('days')
        if isinstance(days, dict):
            for day, item in days.items():
                if not (isinstance(day, str) and len(day) == 10 and day[4] == '-' and day[7] == '-' and isinstance(item, dict)):
                    continue
                clean = {}
                for key, limit in (('focus_seconds', 86400), ('completed', 500), ('breaks', 500), ('stopped', 500)):
                    value = item.get(key, 0)
                    clean[key] = value if type(value) is int and 0 <= value <= limit else 0
                self.days[day] = clean
        for key in raw.get('credited', [])[-64:]:
            if isinstance(key, str) and len(key) <= 80:
                self.credited.append(key)
        return True

    def save(self):
        if not self.path:
            return True
        for day in sorted(self.days)[:-KEEP_DAYS]:
            del self.days[day]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps({'version': 1, 'days': self.days, 'credited': list(self.credited)},
                                        ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(temporary, self.path)
        return True

    def credit(self, session_id, kind, seconds=0, wall=None):
        """kind: focus (completed), partial (stopped early), break. Returns False if already counted."""
        if not session_id or kind not in ('focus', 'partial', 'break'):
            return False
        key = f'{session_id}:{kind}'
        # A completed focus supersedes a partial credit and vice versa: never both.
        if key in self.credited or (kind in ('focus', 'partial') and
                                    {f'{session_id}:focus', f'{session_id}:partial'} & set(self.credited)):
            return False
        day = self.days.setdefault(local_day(wall), {'focus_seconds': 0, 'completed': 0, 'breaks': 0, 'stopped': 0})
        if kind == 'focus':
            day['completed'] += 1
            day['focus_seconds'] = min(86400, day['focus_seconds'] + max(0, int(seconds)))
        elif kind == 'partial':
            if seconds < 60:
                return False  # Very short attempts are not counted as focus time.
            day['stopped'] += 1
            day['focus_seconds'] = min(86400, day['focus_seconds'] + int(seconds))
        else:
            day['breaks'] += 1
        self.credited.append(key)
        try:
            self.save()
        except OSError:
            pass
        return True

    def clear(self):
        self.days.clear()
        self.save()

    def today(self, wall=None):
        return self.days.get(local_day(wall), {'focus_seconds': 0, 'completed': 0, 'breaks': 0, 'stopped': 0})

    def summary(self, wall=None, span=7):
        now = time.time() if wall is None else wall
        today = self.today(now)
        lines = [f'今天（{local_day(now)}）',
                 f'专注 {today["focus_seconds"] // 60} 分钟 · 完成 {today["completed"]} 轮 · '
                 f'休息 {today["breaks"]} 次 · 提前结束 {today["stopped"]} 次', '', f'最近 {span} 天：']
        total = 0
        for offset in range(span):
            day = local_day(now - offset * 86400)
            item = self.days.get(day)
            minutes = item['focus_seconds'] // 60 if item else 0
            total += minutes
            bar = '▮' * min(20, minutes // 10)
            lines.append(f'{day[5:]}  {minutes:>4} 分钟  {bar}')
        lines += ['', f'合计 {total} 分钟。暂停时间不计入；提前结束不足 1 分钟不计入。',
                  '数据只保存在本机，按完成时刻的本地日期归属。']
        return '\r\n'.join(lines)
