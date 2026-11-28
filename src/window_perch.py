"""Window-top perching geometry & tracking; independent of Win32."""
from .motion import settle_offset


class WindowPerch:
    """Attach the pet onto a visible application window's top edge and follow it safely."""

    def __init__(self):
        self.hwnd = None
        self.offset_ratio = 0.5  # relative X along the target window width
        self.last_rect = None
        self.settle_elapsed = 0.0
        self.settle_duration = 0.22
        self.settle_amp = 0.0

    @property
    def active(self):
        return self.hwnd is not None

    def clear(self):
        was = self.hwnd is not None
        self.hwnd = None
        self.last_rect = None
        self.settle_elapsed = 0.0
        self.settle_amp = 0.0
        return was

    @staticmethod
    def find_candidate(pet_x, pet_y, pet_w, pet_h, windows, snap=30):
        """Return (hwnd, rect) of the top-most window whose top edge is near the pet's feet."""
        foot_y = pet_y + pet_h
        center_x = pet_x + pet_w / 2
        for hwnd, rect in windows:
            left, top, right, bottom = rect
            if right - left < max(120, pet_w * 0.6) or bottom - top < 80:
                continue
            if top < 40:
                continue  # Too close to top of monitor; no room to sit above it.
            if left - pet_w * 0.2 <= center_x <= right + pet_w * 0.2 and abs(foot_y - top) <= snap:
                return hwnd, rect
        return None

    def attach(self, hwnd, rect, pet_x, pet_w, pet_h, pet_y=None):
        left, top, right, _ = rect
        span = max(1, (right - left) - pet_w)
        self.hwnd = hwnd
        self.offset_ratio = max(0.0, min(1.0, (pet_x - left) / span))
        self.last_rect = rect
        x, y = self.position_for(rect, pet_w, pet_h)
        self.settle_elapsed = 0.0
        self.settle_amp = max(-18.0, min(18.0, (pet_y - y) if pet_y is not None else -6.0))
        return x, y

    def settle_y(self, dt):
        """Return vertical landing cushion offset and advance settle timer."""
        if not self.hwnd or self.settle_amp == 0.0 or self.settle_elapsed >= self.settle_duration:
            return 0.0
        self.settle_elapsed += max(0.0, dt)
        return settle_offset(self.settle_elapsed, self.settle_duration, self.settle_amp)

    def position_for(self, rect, pet_w, pet_h):
        left, top, right, _ = rect
        span = max(0, (right - left) - pet_w)
        x = left + span * self.offset_ratio
        y = top - pet_h + round(pet_h * 0.03)
        return x, y

    def follow(self, rect, work_area, pet_w, pet_h):
        """Return (x, y) if still valid, or None if the target disappeared/became unusable."""
        if not self.hwnd or rect is None:
            self.clear()
            return None
        left, top, right, bottom = rect
        wl, wt, wr, wb = work_area
        if right - left < 120 or bottom - top < 80 or top < wt + 24 or top > wb - 16:
            self.clear()
            return None
        x, y = self.position_for(rect, pet_w, pet_h)
        if x + pet_w < wl + 24 or x > wr - 24 or y < wt - 12:
            self.clear()
            return None
        self.last_rect = rect
        return max(wl, min(x, max(wl, wr - pet_w))), max(wt, min(y, max(wt, wb - pet_h)))
