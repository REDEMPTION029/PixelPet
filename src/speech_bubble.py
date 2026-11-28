"""Per-pixel-alpha rounded cartoon speech bubble matching FocusOverlay; no Qt."""
import ctypes as C
from collections import OrderedDict
import time
from . import native_api as n
from .focus_overlay import RectF
from .motion import ease_out_pop, smoothstep

# Bind extra GDI+ helpers needed for bubble tail & text measurement.
for _name, _args in {
    'GdipMeasureString': [n.PTR, n.W.LPCWSTR, C.c_int, n.PTR, C.POINTER(RectF), n.PTR, C.POINTER(RectF), C.POINTER(C.c_int), C.POINTER(C.c_int)],
    'GdipAddPathLine': [n.PTR, C.c_float, C.c_float, C.c_float, C.c_float],
    'GdipDrawPath': [n.PTR, n.PTR, n.PTR],
}.items():
    if not hasattr(n.gdip, _name) or getattr(n.gdip, _name).argtypes is None:
        n.bind(n.gdip, _name, C.c_int, *_args)


class BubblePainter:
    MAX_W = 264
    PAD_X = 14
    PAD_Y = 10
    TAIL_H = 8

    def __init__(self):
        self.fonts = []
        self.cache = OrderedDict()
        self.font = self._make_font(['YouYuan', '幼圆', 'Microsoft YaHei UI', 'Microsoft YaHei'], 14.5, 0)

    def _make_font(self, names, size, style):
        family = n.PTR()
        for name in names:
            if n.gdip.GdipCreateFontFamilyFromName(name, None, C.byref(family)) == 0:
                break
        else:
            n.gdicheck(n.gdip.GdipGetGenericFontFamilySansSerif(C.byref(family)))
        font = n.PTR()
        n.gdicheck(n.gdip.GdipCreateFont(family, size, style, 2, C.byref(font)))
        self.fonts.append((font, family))
        return font

    def _measure(self, text):
        bitmap, graphics = n.PTR(), n.PTR()
        n.gdicheck(n.gdip.GdipCreateBitmapFromScan0(4, 4, 0, 0xE200B, None, C.byref(bitmap)))
        try:
            n.gdicheck(n.gdip.GdipGetImageGraphicsContext(bitmap, C.byref(graphics)))
            try:
                layout = RectF(0, 0, self.MAX_W - self.PAD_X * 2, 160)
                bounds = RectF()
                n.gdicheck(n.gdip.GdipMeasureString(graphics, text, len(text), self.font,
                                                    C.byref(layout), None, C.byref(bounds), None, None))
                w = max(84, min(self.MAX_W, int(bounds.Width + 6) + self.PAD_X * 2))
                h = max(36, min(140, int(bounds.Height + 4) + self.PAD_Y * 2))
                return w, h
            finally:
                n.gdip.GdipDeleteGraphics(graphics)
        finally:
            n.gdip.GdipDisposeImage(bitmap)

    def surface(self, text, scale=1.0, tail_up=False):
        scale = round(max(1.0, min(2.0, scale)), 3)
        key = (text, scale, bool(tail_up))
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        bw, bh = self._measure(text)
        total_h = bh + self.TAIL_H + 4
        total_w = bw + 4
        width, height = max(1, round(total_w * scale)), max(1, round(total_h * scale))
        bitmap, graphics = n.PTR(), n.PTR()
        n.gdicheck(n.gdip.GdipCreateBitmapFromScan0(width, height, 0, 0xE200B, None, C.byref(bitmap)))
        try:
            n.gdicheck(n.gdip.GdipGetImageGraphicsContext(bitmap, C.byref(graphics)))
            try:
                n.gdip.GdipGraphicsClear(graphics, 0)
                n.gdip.GdipSetSmoothingMode(graphics, 4)
                n.gdip.GdipSetTextRenderingHint(graphics, 4)
                n.gdicheck(n.gdip.GdipScaleWorldTransform(graphics, scale, scale, 0))
                top = self.TAIL_H + 2 if tail_up else 2
                left = 2
                r = 14
                path = n.PTR()
                n.gdicheck(n.gdip.GdipCreatePath(0, C.byref(path)))
                try:
                    # Rounded rectangle with subtle pointer tail toward the character.
                    cx = left + bw / 2
                    n.gdip.GdipAddPathArc(path, left, top, r * 2, r * 2, 180, 90)
                    if tail_up:
                        n.gdip.GdipAddPathLine(path, cx - 7, top, cx, top - self.TAIL_H)
                        n.gdip.GdipAddPathLine(path, cx, top - self.TAIL_H, cx + 7, top)
                    n.gdip.GdipAddPathArc(path, left + bw - r * 2, top, r * 2, r * 2, 270, 90)
                    n.gdip.GdipAddPathArc(path, left + bw - r * 2, top + bh - r * 2, r * 2, r * 2, 0, 90)
                    if not tail_up:
                        n.gdip.GdipAddPathLine(path, cx + 7, top + bh, cx, top + bh + self.TAIL_H)
                        n.gdip.GdipAddPathLine(path, cx, top + bh + self.TAIL_H, cx - 7, top + bh)
                    n.gdip.GdipAddPathArc(path, left, top + bh - r * 2, r * 2, r * 2, 90, 90)
                    n.gdip.GdipClosePathFigure(path)
                    fill = n.PTR()
                    pen = n.PTR()
                    n.gdicheck(n.gdip.GdipCreateSolidFill(0xF5FFF9FE, C.byref(fill)))
                    n.gdicheck(n.gdip.GdipCreatePen1(0xD8BFA9D9, 1.5, 2, C.byref(pen)))
                    try:
                        n.gdip.GdipFillPath(graphics, fill, path)
                        n.gdip.GdipDrawPath(graphics, pen, path)
                    finally:
                        n.gdip.GdipDeleteBrush(fill)
                        n.gdip.GdipDeletePen(pen)
                finally:
                    n.gdip.GdipDeletePath(path)
                ink = n.PTR()
                n.gdicheck(n.gdip.GdipCreateSolidFill(0xFF4B3D5E, C.byref(ink)))
                try:
                    box = RectF(left + self.PAD_X, top + self.PAD_Y - 1, bw - self.PAD_X * 2 + 4, bh - self.PAD_Y + 4)
                    n.gdicheck(n.gdip.GdipDrawString(graphics, text, len(text), self.font, C.byref(box), None, ink))
                finally:
                    n.gdip.GdipDeleteBrush(ink)
            finally:
                n.gdip.GdipDeleteGraphics(graphics)
            bits = n.BITMAPDATA()
            rect = n.GDIRECT(0, 0, width, height)
            n.gdicheck(n.gdip.GdipBitmapLockBits(bitmap, C.byref(rect), 1, 0xE200B, C.byref(bits)))
            try:
                pixels = b''.join(C.string_at(bits.Scan0 + y * bits.Stride, width * 4) for y in range(height))
            finally:
                n.gdip.GdipBitmapUnlockBits(bitmap, C.byref(bits))
            surface = n.Surface(width, height, pixels)
        finally:
            n.gdip.GdipDisposeImage(bitmap)
        self.cache[key] = surface
        if len(self.cache) > 12:
            _, old = self.cache.popitem(last=False)
            old.close()
        return surface

    def close(self):
        for surface in self.cache.values():
            surface.close()
        self.cache.clear()
        for font, family in self.fonts:
            n.gdip.GdipDeleteFont(font)
            n.gdip.GdipDeleteFontFamily(family)
        self.fonts.clear()


class SpeechBubble:
    """Click-through layered cartoon speech bubble with smooth fade-out."""
    CLASS = 'PixelPetBubbleV2'

    def __init__(self, app):
        self.app = app
        self.painter = BubblePainter()
        self.text = ''
        self.until = 0.0
        self.shown_at = 0.0
        self.enter_seconds = 0.15
        self.fade_seconds = 0.5
        self.last = None
        self.callback = n.WNDPROC(self._dispatch)
        self.definition = n.WNDCLASS(lpfnWndProc=self.callback, hInstance=app.class_instance, lpszClassName=self.CLASS)
        n.checked(n.user.RegisterClassW(C.byref(self.definition)))
        # Layered + toolwindow + click-through + no-activate: never steals focus or clicks.
        style_ex = 0x80000 | 0x80 | 0x20 | 0x08000000 | (8 if app.topmost else 0)
        self.hwnd = n.checked(n.user.CreateWindowExW(style_ex, self.CLASS, '', 0x80000000,
            0, 0, 10, 10, app.hwnd, None, app.class_instance, None))

    def _dispatch(self, hwnd, message, wp, lp):
        if message == 0x21:
            return 3  # MA_NOACTIVATE
        return n.user.DefWindowProcW(hwnd, message, wp, lp)

    def show(self, text, duration=4.2):
        self.text = str(text or '').strip()[:120]
        if not self.text:
            self.hide()
            return
        now = time.monotonic()
        self.shown_at = now
        self.until = now + max(1.0, duration)
        self.update(now=now, force=True)

    def hide(self):
        self.until = 0.0
        self.shown_at = 0.0
        self.last = None
        if self.hwnd and n.user.IsWindow(self.hwnd):
            n.user.ShowWindow(self.hwnd, 0)

    def update(self, now=None, force=False):
        if not self.hwnd or not n.user.IsWindow(self.hwnd):
            return
        now = time.monotonic() if now is None else now
        app = self.app
        if not self.until or not self.text or now >= self.until or not n.user.IsWindowVisible(app.hwnd):
            if self.until:
                self.hide()
            return
        remaining = self.until - now
        enter_t = 1.0 if app.motion_reduced else min(1.0, max(0.0, (now - self.shown_at) / self.enter_seconds))
        enter_e = ease_out_pop(enter_t)
        fade_e = 1.0 if remaining >= self.fade_seconds else smoothstep(max(0.0, remaining / self.fade_seconds))
        base_alpha = 255.0 * (1.0 if app.motion_reduced else max(0.15, enter_e)) * fade_e
        alpha = max(0, min(255, round(base_alpha * (app.opacity if not app.safe_mode else 1.0))))
        area = app.edge.area if app.edge.side else n.work_area(app.x + app.width / 2, app.y + app.height / 2)
        left, top, right, bottom = area
        scale = min(2.0, max(1.0, app.dpi / 96))
        probe = self.painter.surface(self.text, scale, False)
        w, h = probe.width, probe.height
        x = max(left + 6, min(round(app.x + app.width / 2 - w / 2), right - w - 6))
        anchor_y = round(app.y - h - 6)
        if app.overlay and n.user.IsWindowVisible(app.overlay.hwnd):
            anchor_y = app.overlay.position[1] - h - 4
        tail_up = anchor_y < top + 4
        offset_y = 0 if app.motion_reduced else round((1.0 - enter_e) * 10 * scale)
        y = (min(bottom - h - 6, round(app.y + app.height + 6)) - offset_y) if tail_up else (anchor_y + offset_y)
        key = (self.text, scale, tail_up, x, y, alpha // 8, app.topmost)
        if force or key != self.last:
            surf = self.painter.surface(self.text, scale, tail_up)
            surf.display(self.hwnd, x, y, alpha=alpha)
            n.user.SetWindowPos(self.hwnd, n.W.HWND(-1 if app.topmost else -2), 0, 0, 0, 0, 0x13)
            self.last = key
        n.user.ShowWindow(self.hwnd, 4)

    def close(self):
        if self.hwnd and n.user.IsWindow(self.hwnd):
            n.user.DestroyWindow(self.hwnd)
        self.hwnd = None
        self.painter.close()
        n.user.UnregisterClassW(self.CLASS, self.app.class_instance)
