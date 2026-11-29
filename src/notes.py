"""Local todo notes beside the character, with pinning, filtering, focus linking and celebration.

Only text the user typed and saved is stored. Nothing is collected automatically.
"""
import json
import math
import os
import time
from pathlib import Path

MAX_NOTES = 20
MAX_TEXT = 60


class NoteStore:
    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.notes = []
        self.next_id = 1
        self.focus_id = None
        self.load()

    def load(self):
        self.notes = []
        self.focus_id = None
        if not self.path:
            return False
        try:
            raw = json.loads(self.path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            return False
        if not isinstance(raw, dict) or raw.get('version') not in (1, 2) or not isinstance(raw.get('notes'), list):
            return False
        for item in raw['notes'][:MAX_NOTES]:
            if not isinstance(item, dict):
                continue
            text = item.get('text')
            if not isinstance(text, str) or not text.strip() or len(text.strip()) > MAX_TEXT:
                continue
            note_id = item.get('id')
            if type(note_id) is not int or note_id < 1 or any(n['id'] == note_id for n in self.notes):
                continue
            done_at = item.get('done_at')
            created_at = item.get('created_at')
            self.notes.append({
                'id': note_id,
                'text': text.strip(),
                'done': item.get('done') is True,
                'done_at': done_at if isinstance(done_at, str) and len(done_at) <= 32 else None,
                'pinned': item.get('pinned') is True,
                'created_at': created_at if isinstance(created_at, str) and len(created_at) <= 32 else '',
            })
        self.next_id = max([n['id'] for n in self.notes], default=0) + 1
        fid = raw.get('focus_id')
        if type(fid) is int and any(n['id'] == fid and not n['done'] for n in self.notes):
            self.focus_id = fid
        return True

    def save(self):
        if not self.path:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        payload = {'version': 2, 'focus_id': self.focus_id, 'notes': self.notes}
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temporary, self.path)
        return True

    @staticmethod
    def _clean_text(text):
        clean = (text or '').replace('\r', ' ').replace('\n', ' ').strip()
        if not clean:
            return None, '先写点内容再保存。'
        if len(clean) > MAX_TEXT:
            return None, f'待办最多 {MAX_TEXT} 个字。'
        return clean, ''

    def add(self, text):
        """Return (ok, reason). Empty text is never saved."""
        clean, err = self._clean_text(text)
        if not clean:
            return False, err if '最多' in err else '先写点内容再添加。'
        if len(self.notes) >= MAX_NOTES:
            return False, f'最多保留 {MAX_NOTES} 条，可先清理已完成项。'
        self.notes.append({
            'id': self.next_id,
            'text': clean,
            'done': False,
            'done_at': None,
            'pinned': False,
            'created_at': time.strftime('%Y-%m-%d %H:%M'),
        })
        self.next_id += 1
        self.save()
        return True, '已添加到待办。'

    def get(self, note_id):
        return next((n for n in self.notes if n['id'] == note_id), None)

    def index_by_id(self, note_id):
        for idx, note in enumerate(self.notes):
            if note['id'] == note_id:
                return idx
        return -1

    def complete(self, index):
        """Return True only when an open note becomes done (a user-confirmed event)."""
        if not 0 <= index < len(self.notes) or self.notes[index]['done']:
            return False
        self.notes[index]['done'] = True
        self.notes[index]['done_at'] = time.strftime('%Y-%m-%d %H:%M')
        if self.focus_id == self.notes[index]['id']:
            self.focus_id = None
        self.save()
        return True

    def complete_by_id(self, note_id):
        idx = self.index_by_id(note_id)
        return False if idx < 0 else self.complete(idx)

    def reopen(self, index):
        if not 0 <= index < len(self.notes) or not self.notes[index]['done']:
            return False
        self.notes[index]['done'] = False
        self.notes[index]['done_at'] = None
        self.save()
        return True

    def reopen_by_id(self, note_id):
        idx = self.index_by_id(note_id)
        return False if idx < 0 else self.reopen(idx)

    def toggle_by_id(self, note_id):
        note = self.get(note_id)
        if not note:
            return None
        if note['done']:
            return 'reopened' if self.reopen_by_id(note_id) else None
        return 'completed' if self.complete_by_id(note_id) else None

    def edit_by_id(self, note_id, text):
        note = self.get(note_id)
        if not note:
            return False, '未找到该条待办。'
        clean, err = self._clean_text(text)
        if not clean:
            return False, err
        note['text'] = clean
        self.save()
        return True, '已更新待办内容。'

    def toggle_pin_by_id(self, note_id):
        note = self.get(note_id)
        if not note:
            return False, False
        note['pinned'] = not note['pinned']
        self.save()
        return True, note['pinned']

    def remove(self, index):
        if not 0 <= index < len(self.notes):
            return False
        removed = self.notes[index]['id']
        del self.notes[index]
        if self.focus_id == removed:
            self.focus_id = None
        self.save()
        return True

    def remove_by_id(self, note_id):
        idx = self.index_by_id(note_id)
        return False if idx < 0 else self.remove(idx)

    def clear_done(self):
        before = len(self.notes)
        self.notes = [n for n in self.notes if not n['done']]
        removed = before - len(self.notes)
        if removed:
            self.save()
        return removed

    def set_focus_task(self, note_id):
        if note_id is None:
            if self.focus_id is not None:
                self.focus_id = None
                self.save()
            return True
        note = self.get(note_id)
        if not note or note['done']:
            return False
        self.focus_id = note_id
        self.save()
        return True

    def active_focus_note(self):
        if self.focus_id is None:
            return None
        note = self.get(self.focus_id)
        if not note or note['done']:
            self.focus_id = None
            return None
        return note

    def ordered_notes(self, view='all'):
        if view == 'open':
            items = [n for n in self.notes if not n['done']]
        elif view == 'done':
            items = [n for n in self.notes if n['done']]
        else:
            items = list(self.notes)
        return sorted(items, key=lambda n: (n['done'], not n['pinned'], n['id']))

    @staticmethod
    def format_line(note, focusing_id=None):
        is_focus = focusing_id is not None and note['id'] == focusing_id and not note['done']
        prefix = '▶ ' if is_focus else ('★ ' if note.get('pinned') and not note['done'] else '')
        mark = '☑ ' if note['done'] else '☐ '
        return prefix + mark + note['text']

    def lines(self, view='all', focusing_id=None):
        fid = self.focus_id if focusing_id is None else focusing_id
        return [self.format_line(n, fid) for n in self.ordered_notes(view)]

    @property
    def open_count(self):
        return sum(not n['done'] for n in self.notes)

    @property
    def done_count(self):
        return sum(bool(n['done']) for n in self.notes)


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
