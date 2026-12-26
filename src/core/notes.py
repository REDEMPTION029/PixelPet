"""Local todo store with pinning, editing, filtering, focus-linking and celebration."""
import math
from pathlib import Path
import time
from .storage import read_json, write_json

MAX_NOTES = 20
MAX_TEXT = 60


class NoteStore:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else None
        self.notes: list[dict] = []
        self.next_id = 1
        self.focus_id: int | None = None
        self.load()

    def load(self) -> bool:
        self.notes = []
        self.focus_id = None
        raw = read_json(self.path)
        if not isinstance(raw, dict) or raw.get("version") not in (1, 2) or not isinstance(raw.get("notes"), list):
            return False
        for item in raw["notes"][:MAX_NOTES]:
            if not isinstance(item, dict):
                continue
            text = item.get("text")
            if not isinstance(text, str) or not text.strip() or len(text.strip()) > MAX_TEXT:
                continue
            note_id = item.get("id")
            if type(note_id) is not int or note_id < 1 or any(n["id"] == note_id for n in self.notes):
                continue
            done_at = item.get("done_at")
            created_at = item.get("created_at")
            self.notes.append({
                "id": note_id,
                "text": text.strip(),
                "done": item.get("done") is True,
                "done_at": done_at if isinstance(done_at, str) and len(done_at) <= 32 else None,
                "pinned": item.get("pinned") is True,
                "created_at": created_at if isinstance(created_at, str) and len(created_at) <= 32 else "",
            })
        self.next_id = max((n["id"] for n in self.notes), default=0) + 1
        fid = raw.get("focus_id")
        if type(fid) is int and any(n["id"] == fid and not n["done"] for n in self.notes):
            self.focus_id = fid
        return True

    def save(self) -> bool:
        if not self.path:
            return True
        return write_json(self.path, {"version": 2, "focus_id": self.focus_id, "notes": self.notes}, indent=2)

    @staticmethod
    def _clean(text: str) -> tuple[str | None, str]:
        clean = (text or "").replace("\r", " ").replace("\n", " ").strip()
        if not clean:
            return None, "先写点内容再保存。"
        if len(clean) > MAX_TEXT:
            return None, f"待办最多 {MAX_TEXT} 个字。"
        return clean, ""

    def add(self, text: str) -> tuple[bool, str]:
        clean, err = self._clean(text)
        if not clean:
            return False, err if "最多" in err else "先写点内容再添加。"
        if len(self.notes) >= MAX_NOTES:
            return False, f"最多保留 {MAX_NOTES} 条，可先清理已完成项。"
        self.notes.append({
            "id": self.next_id,
            "text": clean,
            "done": False,
            "done_at": None,
            "pinned": False,
            "created_at": time.strftime("%Y-%m-%d %H:%M"),
        })
        self.next_id += 1
        self.save()
        return True, "已添加到待办。"

    def get(self, note_id: int) -> dict | None:
        return next((n for n in self.notes if n["id"] == note_id), None)

    def complete_by_id(self, note_id: int) -> bool:
        note = self.get(note_id)
        if not note or note["done"]:
            return False
        note["done"] = True
        note["done_at"] = time.strftime("%Y-%m-%d %H:%M")
        if self.focus_id == note_id:
            self.focus_id = None
        self.save()
        return True

    def reopen_by_id(self, note_id: int) -> bool:
        note = self.get(note_id)
        if not note or not note["done"]:
            return False
        note["done"] = False
        note["done_at"] = None
        self.save()
        return True

    def edit_by_id(self, note_id: int, text: str) -> tuple[bool, str]:
        note = self.get(note_id)
        if not note:
            return False, "未找到该条待办。"
        clean, err = self._clean(text)
        if not clean:
            return False, err
        note["text"] = clean
        self.save()
        return True, "已更新待办内容。"

    def toggle_pin_by_id(self, note_id: int) -> tuple[bool, bool]:
        note = self.get(note_id)
        if not note:
            return False, False
        note["pinned"] = not note["pinned"]
        self.save()
        return True, note["pinned"]

    def remove_by_id(self, note_id: int) -> bool:
        before = len(self.notes)
        self.notes = [n for n in self.notes if n["id"] != note_id]
        if len(self.notes) == before:
            return False
        if self.focus_id == note_id:
            self.focus_id = None
        self.save()
        return True

    def clear_done(self) -> int:
        before = len(self.notes)
        self.notes = [n for n in self.notes if not n["done"]]
        removed = before - len(self.notes)
        if removed:
            self.save()
        return removed

    def set_focus_task(self, note_id: int | None) -> bool:
        if note_id is None:
            if self.focus_id is not None:
                self.focus_id = None
                self.save()
            return True
        note = self.get(note_id)
        if not note or note["done"]:
            return False
        self.focus_id = note_id
        self.save()
        return True

    def active_focus_note(self) -> dict | None:
        if self.focus_id is None:
            return None
        note = self.get(self.focus_id)
        if not note or note["done"]:
            self.focus_id = None
            return None
        return note

    def ordered_notes(self, view: str = "all") -> list[dict]:
        if view == "open":
            items = [n for n in self.notes if not n["done"]]
        elif view == "done":
            items = [n for n in self.notes if n["done"]]
        else:
            items = list(self.notes)
        return sorted(items, key=lambda n: (n["done"], not n["pinned"], n["id"]))

    @property
    def open_count(self) -> int:
        return sum(not n["done"] for n in self.notes)

    @property
    def done_count(self) -> int:
        return sum(bool(n["done"]) for n in self.notes)


class Celebration:
    """Rate-limit celebratory animations without stacking."""

    def __init__(self, cooldown: float = 20.0, clock=time.monotonic):
        self.cooldown = cooldown
        self.clock = clock
        self.last = -math.inf

    def decide(self, scene_quiet: bool = False, focusing: bool = False, reduced: bool = False) -> str:
        now = self.clock()
        if scene_quiet:
            return "silent"
        if now - self.last < self.cooldown:
            return "bubble"
        self.last = now
        return "bubble" if (focusing or reduced) else "happy"
