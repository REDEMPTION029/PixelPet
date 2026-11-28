"""Small local notes beside the character, plus a cooled-down completion celebration.

Only text the user typed and saved is stored. Nothing is collected automatically.
"""
import json
import math
import os
import time
from pathlib import Path

MAX_NOTES = 8
MAX_TEXT = 60


class NoteStore:
    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.notes = []
        self.next_id = 1
        self.load()

    def load(self):
        self.notes = []
        if not self.path:
            return False
        try:
            raw = json.loads(self.path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            return False
        if not isinstance(raw, dict) or raw.get('version') != 1 or not isinstance(raw.get('notes'), list):
            return False
        for item in raw['notes'][:MAX_NOTES]:
            if not isinstance(item, dict):
                continue
            text = item.get('text')
            if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
                continue
            note_id = item.get('id')
            if type(note_id) is not int or note_id < 1 or any(n['id'] == note_id for n in self.notes):
                continue
            done_at = item.get('done_at')
            self.notes.append({'id': note_id, 'text': text.strip(), 'done': item.get('done') is True,
                               'done_at': done_at if isinstance(done_at, str) and len(done_at) <= 32 else None})
        self.next_id = max([n['id'] for n in self.notes], default=0) + 1
        return True

    def save(self):
        if not self.path:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps({'version': 1, 'notes': self.notes}, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temporary, self.path)
        return True

    def add(self, text):
        """Return (ok, reason). Empty text is never saved."""
        text = (text or '').replace('\r', ' ').replace('\n', ' ').strip()
        if not text:
            return False, '先写点内容再添加。'
        if len(text) > MAX_TEXT:
            return False, f'便签最多 {MAX_TEXT} 个字。'
        if len(self.notes) >= MAX_NOTES:
            return False, f'最多保留 {MAX_NOTES} 条，请先删除已完成的。'
        self.notes.append({'id': self.next_id, 'text': text, 'done': False, 'done_at': None})
        self.next_id += 1
        self.save()
        return True, '已保存。'

    def complete(self, index):
        """Return True only when an open note becomes done (a user-confirmed event)."""
        if not 0 <= index < len(self.notes) or self.notes[index]['done']:
            return False
        self.notes[index]['done'] = True
        self.notes[index]['done_at'] = time.strftime('%Y-%m-%d %H:%M')
        self.save()
        return True

    def reopen(self, index):
        if not 0 <= index < len(self.notes) or not self.notes[index]['done']:
            return False
        self.notes[index]['done'] = False
        self.notes[index]['done_at'] = None
        self.save()
        return True

    def remove(self, index):
        if not 0 <= index < len(self.notes):
            return False
        del self.notes[index]
        self.save()
        return True

    def lines(self):
        return [('☑ ' if n['done'] else '☐ ') + n['text'] for n in self.notes]

    @property
    def open_count(self):
        return sum(not n['done'] for n in self.notes)


class Celebration:
    """Decide how to react to a completed note without stacking animations."""

    def __init__(self, cooldown=20, clock=time.monotonic):
        self.cooldown, self.clock = cooldown, clock
        self.last = -math.inf

    def decide(self, scene_quiet=False, focusing=False, reduced=False):
        """Return 'silent', 'bubble' or 'happy'."""
        now = self.clock()
        if scene_quiet:
            return 'silent'  # Presentation / fullscreen: never interrupt.
        if now - self.last < self.cooldown:
            return 'bubble'  # Repeated ticks do not replay the animation.
        self.last = now
        if focusing or reduced:
            return 'bubble'
        return 'happy'
