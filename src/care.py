"""Gentle, zero-punishment companion affection & treat tracker (offline JSON)."""
import json
import os
import time
from pathlib import Path

LEVELS = (
    (0, '初次见面'),
    (30, '桌面熟人'),
    (100, '默契同桌'),
    (250, '安心伙伴'),
    (500, '最佳拍档'),
)
REWARDS = {
    'pet': (2, 'pets'),
    'tea': (5, 'teas'),
    'snack': (5, 'snacks'),
    'focus': (12, 'focus_rounds'),
    'task': (6, 'tasks_done'),
}
TEA_LINES = (
    '谢谢你的热茶～ 暖呼呼的真舒服！',
    '刚泡好的茶香真好闻，你也喝一口吧。',
    '捧着热茶的感觉最放松了，谢谢你！',
)
SNACK_LINES = (
    '哇，是小点心！超级开心～',
    '补充一点甜甜的能量，继续陪你加油！',
    '咔嚓咔嚓～ 谢谢投喂，今天心情满分！',
)


class CareState:
    """Strictly positive companion log: never decays, never punishes, never requires streaks."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.data = self._empty()
        self.load()

    @staticmethod
    def _empty():
        return {'version': 1, 'xp': 0, 'pets': 0, 'teas': 0, 'snacks': 0,
                'focus_rounds': 0, 'tasks_done': 0, 'last_kind': '', 'last_at': ''}

    def load(self):
        self.data = self._empty()
        if not self.path:
            return False
        try:
            raw = json.loads(self.path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            return False
        if not isinstance(raw, dict) or raw.get('version') != 1:
            return False
        for key in ('xp', 'pets', 'teas', 'snacks', 'focus_rounds', 'tasks_done'):
            v = raw.get(key, 0)
            if type(v) is int and 0 <= v <= 10_000_000:
                self.data[key] = v
        for key in ('last_kind', 'last_at'):
            v = raw.get(key, '')
            if isinstance(v, str) and len(v) <= 40:
                self.data[key] = v
        return True

    def save(self):
        if not self.path:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(tmp, self.path)
        return True

    def record(self, kind):
        if kind not in REWARDS:
            return False
        points, field = REWARDS[kind]
        self.data['xp'] += points
        self.data[field] += 1
        self.data['last_kind'] = kind
        self.data['last_at'] = time.strftime('%Y-%m-%d %H:%M')
        try:
            self.save()
        except OSError:
            pass
        return True

    def level(self):
        xp = self.data['xp']
        current_idx = 0
        for idx, (need, _) in enumerate(LEVELS):
            if xp >= need:
                current_idx = idx
        next_need = LEVELS[current_idx + 1][0] if current_idx + 1 < len(LEVELS) else None
        return current_idx + 1, LEVELS[current_idx][1], xp, next_need

    def reset(self):
        self.data = self._empty()
        self.save()

    def summary(self):
        lv, title, xp, next_need = self.level()
        progress = f'距离下一阶段还需 {next_need - xp} 点' if next_need is not None else '已达最高陪伴阶段'
        d = self.data
        return '\r\n'.join([
            f'陪伴等级：Lv.{lv} · {title}',
            f'累计陪伴值：{xp} 点（{progress}）',
            '',
            f'摸头互动：{d["pets"]} 次',
            f'共饮热茶：{d["teas"]} 杯',
            f'投喂点心：{d["snacks"]} 次',
            f'共同专注：{d["focus_rounds"]} 轮',
            f'完成便签：{d["tasks_done"]} 件',
            '',
            '说明：纯正向陪伴记录，永远不会掉级、饥饿或要求连续打卡。',
        ])
