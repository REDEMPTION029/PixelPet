"""Per-pixel-alpha floating quick action capsule (Mobbin-style compact pill); no Qt."""
import ctypes as C
from collections import OrderedDict
import time
from . import native_api as n
from .focus_overlay import RectF
from .motion import ease_out_pop, smoothstep

# Ensure GdipDrawPath / GdipAddPathLine are bound (speech_bubble binds them too, keep safe).
for _name, _args in {
    'GdipCreateStringFormat': [C.c_int, C.c_int, C.POINTER(n.PTR)],
    'GdipDeleteStringFormat': [n.PTR],
    'GdipSetStringFormatAlign': [n.PTR, C.c_int],
    'GdipSetStringFormatLineAlign': [n.PTR, C.c_int],
    'GdipDrawPath': [n.PTR, n.PTR, n.PTR],
}.items():
    if not hasattr(n.gdip, _name) or getattr(n.gdip, _name).argtypes is None:
        n.bind(n.gdip, _name, C.c_int, *_args)


class CapsulePainter:
    W, H = 244, 44
    PAD = 4

    def __init__(self):
        self.fonts = []
        self.cache = OrderedDict()
        self.font = self._make_font(['Microsoft YaHei UI', 'YouYuan', 'Microsoft YaHei'], 13.0, 1)
        self.fmt = n.PTR()
        n.gdicheck(n.gdip.GdipCreateStringFormat(0, 0, C.byref(self.fmt)))
        n.gdicheck(n.gdip.GdipSetStringFormatAlign(self.fmt, 1))      # Center
        n.gdicheck(n.gdip.GdipSetStringFormatLineAlign(self.fmt, 1))  # Middle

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

    @staticmethod
    def _rounded_rect(path, x, y, w, h, r):
        d = r * 2
        n.gdip.GdipAddPathArc(path, x, y, d, d, 180, 90)
        n.gdip.GdipAddPathArc(path, x + w - d, y, d, d, 270, 90)
        n.gdip.GdipAddPathArc(path, x + w - d, y + h - d, d, d, 0, 90)
        n.gdip.GdipAddPathArc(path, x, y + h - d, d, d, 90, 90)
        n.gdip.GdipClosePathFigure(path)

    def surface(self, focusing, hover_idx, scale=1.0):
        scale = round(max(1.0, min(2.0, scale)), 3)
        key = (bool(focusing), int(hover_idx), scale)
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        width, height = max(1, round(self.W * scale)), max(1, round(self.H * scale))
        bitmap, graphics = n.PTR(), n.PTR()
        n.gdicheck(n.gdip.GdipCreateBitmapFromScan0(width, height, 0, 0xE200B, None, C.byref(bitmap)))
        try:
            n.gdicheck(n.gdip.GdipGetImageGraphicsContext(bitmap, C.byref(graphics)))
            try:
                n.gdip.GdipGraphicsClear(graphics, 0)
                n.gdip.GdipSetSmoothingMode(graphics, 4)
                n.gdip.GdipSetTextRenderingHint(graphics, 4)
                n.gdicheck(n.gdip.GdipScaleWorldTransform(graphics, scale, scale, 0))

                # Warm paper background & pine border
                bg_path = n.PTR()
                n.gdicheck(n.gdip.GdipCreatePath(0, C.byref(bg_path)))
                fill = n.PTR()
                pen = n.PTR()
                n.gdicheck(n.gdip.GdipCreateSolidFill(0xFAFFFEFA, C.byref(fill)))
                n.gdicheck(n.gdip.GdipCreatePen1(0xFFD5DDD4, 1.2, 2, C.byref(pen)))
                try:
                    self._rounded_rect(bg_path, 1, 1, self.W - 2, self.H - 2, 20)
                    n.gdip.GdipFillPath(graphics, fill, bg_path)
                    n.gdip.GdipDrawPath(graphics, pen, bg_path)
                finally:
                    n.gdip.GdipDeleteBrush(fill)
                    n.gdip.GdipDeletePen(pen)
                    n.gdip.GdipDeletePath(bg_path)

                labels = ('暂停' if focusing else '专注', '便签', '热茶', '设置')
                slot_w = (self.W - self.PAD * 2) / 4.0
                for idx, label in enumerate(labels):
                    sx = self.PAD + idx * slot_w + 2
                    sy = self.PAD + 1
                    sw = slot_w - 4
                    sh = self.H - self.PAD * 2 - 2
                    is_primary = idx == 0
                    hovered = idx == hover_idx
                    pill_color = (0xFF2F5B49 if hovered else 0xFF396B57) if is_primary else (0xFFDCE8DF if hovered else 0xFFE8F0EA)
                    ink_color = 0xFFFFFEFA if is_primary else 0xFF203632
                    p_path = n.PTR()
                    p_fill = n.PTR()
                    t_ink = n.PTR()
                    n.gdicheck(n.gdip.GdipCreatePath(0, C.byref(p_path)))
                    n.gdicheck(n.gdip.GdipCreateSolidFill(pill_color, C.byref(p_fill)))
                    n.gdicheck(n.gdip.GdipCreateSolidFill(ink_color, C.byref(t_ink)))
                    try:
                        self._rounded_rect(p_path, sx, sy, sw, sh, 16)
                        n.gdip.GdipFillPath(graphics, p_fill, p_path)
                        box = RectF(sx, sy, sw, sh)
                        n.gdip.GdipDrawString(graphics, label, len(label), self.font, C.byref(box), self.fmt, t_ink)
                    finally:
                        n.gdip.GdipDeleteBrush(t_ink)
                        n.gdip.GdipDeleteBrush(p_fill)
                        n.gdip.GdipDeletePath(p_path)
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
        if self.fmt:
            n.gdip.GdipDeleteStringFormat(self.fmt)
            self.fmt = None
        for font, family in self.fonts:
            n.gdip.GdipDeleteFont(font)
            n.gdip.GdipDeleteFontFamily(family)
        self.fonts.clear()


class QuickCapsule:
    """Floating 4-action pill toggled by middle-click or menu; no focus steal."""
    CLASS = 'PixelPetQuickCapsuleV1'

    def __init__(self, app):
        self.app = app
        self.painter = CapsulePainter()
        self.visible = False
        self.shown_at = 0.0
        self.until = 0.0
        self.enter_seconds = 0.15
        self.fade_seconds = 0.4
        self.hover_idx = -1
        self.scale = 1.0
        self.last = None
        self.callback = n.WNDPROC(self._dispatch)
        self.definition = n.WNDCLASS(lpfnWndProc=self.callback, hInstance=app.class_instance, lpszClassName=self.CLASS)
        n.checked(n.user.RegisterClassW(C.byref(self.definition)))
        style_ex = 0x80000 | 0x80 | 0x08000000 | (8 if app.topmost else 0)
        self.hwnd = n.checked(n.user.CreateWindowExW(style_ex, self.CLASS, '', 0x80000000,
            0, 0, CapsulePainter.W, CapsulePainter.H, app.hwnd, None, app.class_instance, None))

    def toggle(self):
        if self.visible:
            self.hide()
        else:
            self.show()

    def show(self, duration=5.0):
        now = time.monotonic()
        self.visible = True
        self.shown_at = now
        self.until = now + max(1.5, duration)
        self.hover_idx = -1
        self.update(now=now, force=True)

    def hide(self):
        self.visible = False
        self.until = 0.0
        self.hover_idx = -1
        self.last = None
        if self.hwnd and n.user.IsWindow(self.hwnd):
            n.user.ShowWindow(self.hwnd, 0)

    def _slot_at(self, px):
        lx = px / max(1.0, self.scale)
        inner = lx - CapsulePainter.PAD
        if inner < 0 or inner >= CapsulePainter.W - CapsulePainter.PAD * 2:
            return -1
        slot_w = (CapsulePainter.W - CapsulePainter.PAD * 2) / 4.0
        idx = int(inner // slot_w)
        return idx if 0 <= idx < 4 else -1

    def trigger_slot(self, idx):
        focusing = self.app.session.phase in ('focus', 'break')
        cmd = (16 if focusing else 14, 37, 49, 12)[idx]
        self.hide()
        self.app.command(cmd)

    def _dispatch(self, hwnd, message, wp, lp):
        if message == 0x21:
            return 3  # MA_NOACTIVATE
        if message == 0x200:
            x = C.c_short(lp & 0xffff).value
            idx = self._slot_at(x)
            now = time.monotonic()
            self.until = max(self.until, now + 3.0)
            if idx != self.hover_idx:
                self.hover_idx = idx
                self.update(now=now, force=True)
            return 0
        if message == 0x202:
            x = C.c_short(lp & 0xffff).value
            idx = self._slot_at(x)
            if 0 <= idx < 4:
                self.trigger_slot(idx)
            else:
                self.hide()
            return 0
        if message == 0x205:
            self.hide()
            self.app.menu()
            return 0
        return n.user.DefWindowProcW(hwnd, message, wp, lp)

    def update(self, now=None, force=False):
        if not self.hwnd or not n.user.IsWindow(self.hwnd):
            return
        if not self.visible:
            return
        now = time.monotonic() if now is None else now
        app = self.app
        if now >= self.until or not n.user.IsWindowVisible(app.hwnd) or app.dragging or app.scene.quiet:
            self.hide()
            return
        remaining = self.until - now
        enter_t = 1.0 if app.motion_reduced else min(1.0, max(0.0, (now - self.shown_at) / self.enter_seconds))
        enter_e = ease_out_pop(enter_t)
        fade_e = 1.0 if remaining >= self.fade_seconds else smoothstep(max(0.0, remaining / self.fade_seconds))
        alpha = max(0, min(255, round(255.0 * (1.0 if app.motion_reduced else max(0.2, enter_e)) * fade_e)))
        area = app.edge.area if app.edge.side else n.work_area(app.x + app.width / 2, app.y + app.height / 2)
        left, top, right, bottom = area
        self.scale = min(2.0, max(1.0, app.dpi / 96), (right - left - 8) / CapsulePainter.W)
        w = round(CapsulePainter.W * self.scale)
        h = round(CapsulePainter.H * self.scale)
        x = max(left + 6, min(round(app.x + app.width / 2 - w / 2), right - w - 6))
        offset_y = 0 if app.motion_reduced else round((1.0 - enter_e) * 8 * self.scale)
        y = round(app.y + app.height - h - 6) + offset_y
        if y < top + 4:
            y = min(bottom - h - 4, round(app.y + 8))
        focusing = app.session.phase in ('focus', 'break')
        key = (focusing, self.hover_idx, self.scale, x, y, alpha // 8, app.topmost)
        if force or key != self.last:
            surf = self.painter.surface(focusing, self.hover_idx, self.scale)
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
