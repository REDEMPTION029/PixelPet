"""Unified-theme per-pixel-alpha desktop overlays: FocusOverlay, SpeechBubble, QuickCapsule."""
from collections import OrderedDict
import ctypes as C
import logging
import time
from ..core.desktop import PanelFade
from ..core.motion import ease_out_pop, smoothstep
from ..platform import win32 as w
from .canvas import Canvas, FontPool, measure_text
from .theme import MONO_FONTS, UI_FONTS, Theme, argb, get_theme

log = logging.getLogger(__name__)


class FocusPainter:
    W, H = 252, 114
    PAD = 6  # Shadow margin

    def __init__(self):
        self.fonts = FontPool()
        self.cache: OrderedDict = OrderedDict()

    def surface(self, remaining: int, phase: str, paused: bool, progress: float,
                strength: float, theme: Theme, hover_btn: int = -1,
                scale: float = 1.0, task_title: str = "") -> w.Surface:
        level = round(max(0.0, min(1.0, strength)) * 16)
        prog_step = round(max(0.0, min(1.0, progress)) * 100)
        scale = round(max(1.0, min(2.0, scale)), 3)
        short = (task_title[:12] + "…") if len(task_title) > 13 else task_title
        key = (remaining, phase, paused, prog_step, level, theme.name, hover_btn, scale, short)
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]

        is_break = phase == "break"
        accent = theme.rest if is_break else theme.focus
        m, s = divmod(max(0, remaining), 60)
        clock_text = f"{m:02}:{s:02}"

        title_font = self.fonts.font(UI_FONTS, 12.0, bold=False)
        digit_font = self.fonts.font(MONO_FONTS, 27.0, bold=True)
        btn_font = self.fonts.font(UI_FONTS, 11.5, bold=True)

        p = self.PAD
        cw, ch = self.W - p * 2, self.H - p * 2
        with Canvas(self.W, self.H, scale, self.fonts) as cv:
            if level > 0:
                chrome_a = round(246 * level / 16)
                border_a = round(230 * level / 16)
                shadow_a = round((34 if not theme.is_dark else 70) * level / 16)
                cv.card(p, p, cw, ch, 15, argb(theme.surface, chrome_a),
                        argb(theme.border, border_a), theme.shadow_rgb, shadow_a)
            else:
                # Minimal floating pill when idle so the countdown stays legible over any wallpaper.
                cv.card(p + 26, p + 22, cw - 52, 46, 14, argb(theme.surface, 206),
                        argb(theme.border, 150), theme.shadow_rgb, 24)

            if level > 0:
                ta = round(255 * level / 16)
                cv.fill_circle(p + 18, p + 18, 4.0, argb(accent, ta))
                status = "休息一下" if is_break else (f"专注 · {short}" if short else "专注进行中")
                if paused:
                    status += " · 暂停"
                cv.text(status, p + 28, p + 8, cw - 40, 20, title_font, argb(theme.text_secondary, ta), align=0, valign=1)

            # Crisp monospace countdown digits (always visible)
            digit_color = theme.text_muted if paused else theme.text
            cv.text(clock_text, p + 12, p + 25, cw - 24, 36, digit_font, argb(digit_color, 255), align=1, valign=1, ellipsis=False)

            # Thin progress track
            bar_x = p + 18 if level > 0 else p + 42
            bar_w = (cw - 36) if level > 0 else (cw - 84)
            bar_y = p + 61
            cv.fill_round_rect(bar_x, bar_y, bar_w, 3.5, 1.75, argb(theme.surface_subtle, 220 if level else 170))
            if prog_step > 0:
                fill_w = max(4.0, bar_w * (prog_step / 100.0))
                cv.fill_round_rect(bar_x, bar_y, fill_w, 3.5, 1.75, argb(accent, 240))

            # Hoverable pill actions when expanded (optically centered icon + label)
            if level > 0:
                ba = round(255 * level / 16)
                btn_y, btn_h = p + 70, 24
                b1_x, b1_w = p + 14, 104
                b2_x, b2_w = p + 124, 102

                b1_bg = theme.accent_hover if hover_btn == 0 else theme.accent
                cv.fill_round_rect(b1_x, btn_y, b1_w, btn_h, 12, argb(b1_bg, ba))
                b1_lbl = "继续" if paused else "暂停"
                lw1, _ = measure_text(self.fonts, b1_lbl, btn_font, b1_w, btn_h, wrap=False)
                g1_w = 10.0 + 5.0 + lw1
                sx1 = b1_x + (b1_w - g1_w) / 2.0
                cv.draw_icon("play" if paused else "pause", sx1 + 5.0, btn_y + btn_h / 2, 10, argb(theme.on_accent, ba), 1.6)
                cv.text(b1_lbl, sx1 + 14.0, btn_y, lw1 + 4, btn_h, btn_font,
                        argb(theme.on_accent, ba), align=0, valign=1, ellipsis=False)

                b2_bg = theme.danger_soft if hover_btn == 1 else (theme.segment_active if theme.is_dark else theme.surface_subtle)
                b2_fg = theme.danger if hover_btn == 1 else theme.text_secondary
                cv.fill_round_rect(b2_x, btn_y, b2_w, btn_h, 12, argb(b2_bg, ba))
                if theme.is_dark and hover_btn != 1:
                    cv.stroke_round_rect(b2_x + 0.5, btn_y + 0.5, b2_w - 1, btn_h - 1, 11.5, argb(theme.segment_border, ba), 1.0)
                lw2, _ = measure_text(self.fonts, "结束", btn_font, b2_w, btn_h, wrap=False)
                g2_w = 9.0 + 5.0 + lw2
                sx2 = b2_x + (b2_w - g2_w) / 2.0
                cv.draw_icon("stop", sx2 + 4.5, btn_y + btn_h / 2, 8.5, argb(b2_fg, ba), 1.5)
                cv.text("结束", sx2 + 13.0, btn_y, lw2 + 4, btn_h, btn_font,
                        argb(b2_fg, ba), align=0, valign=1, ellipsis=False)

            surf = cv.to_surface()

        self.cache[key] = surf
        while len(self.cache) > 10:
            _, old = self.cache.popitem(last=False)
            old.close()
        return surf

    def close(self):
        for s in self.cache.values():
            s.close()
        self.cache.clear()
        self.fonts.close()


class FocusOverlay:
    CLASS = "PixelPetCountdownV2"

    def __init__(self, app):
        self.app = app
        self.fade = PanelFade()
        self.painter = FocusPainter()
        self.last = None
        self.position = (0, 0)
        self.scale = 1.0
        self.shown_at = 0.0
        self.was_visible = False
        self.enter_seconds = 0.16
        self.hover_btn = -1
        self.tracking = False
        self.callback = w.WNDPROC(self._dispatch)
        self.definition = w.WNDCLASS(
            lpfnWndProc=self.callback,
            hInstance=app.class_instance,
            hCursor=w.user.LoadCursorW(None, C.c_void_p(32512)),
            lpszClassName=self.CLASS,
        )
        w.checked(w.user.RegisterClassW(C.byref(self.definition)))
        ex = 0x80000 | 0x80 | 0x08000000 | (8 if app.topmost else 0)
        self.hwnd = w.checked(w.user.CreateWindowExW(
            ex, self.CLASS, "PixelPet · 专注倒计时", 0x80000000,
            0, 0, FocusPainter.W, FocusPainter.H, app.hwnd, None, app.class_instance, None,
        ))

    def touch(self):
        self.fade.touch()

    def sync_topmost(self):
        if self.hwnd and w.user.IsWindow(self.hwnd):
            w.user.SetWindowPos(self.hwnd, w.W.HWND(-1 if self.app.topmost else -2), 0, 0, 0, 0, 0x13)

    def _hit_btn(self, lx: float, ly: float) -> int:
        p = FocusPainter.PAD
        if self.fade.strength <= 0.15:
            return -1
        if p + 68 <= ly <= p + 98:
            if p + 12 <= lx <= p + 120:
                return 0
            if p + 122 <= lx <= p + 228:
                return 1
        return -1

    def update(self, force: bool = False):
        app = self.app
        if not self.hwnd or not w.user.IsWindow(self.hwnd):
            return
        if not w.user.IsWindowVisible(app.hwnd) or not app.session.active or app.panel_suppressed:
            self.was_visible = False
            self.hover_btn = -1
            w.user.ShowWindow(self.hwnd, 0)
            return

        now = time.monotonic()
        if not self.was_visible:
            self.shown_at = now
            self.was_visible = True
        enter_t = 1.0 if app.motion_reduced else min(1.0, max(0.0, (now - self.shown_at) / self.enter_seconds))
        enter_e = ease_out_pop(enter_t)
        enter_alpha = 255 if app.motion_reduced else max(36, round(255 * enter_e))

        top_px = app.library.head_top(app.player.action, app.player.index, app.imaging)
        head_y = app.y + top_px * app.pixel_scale - app.lift
        area = app.edge.area if app.edge.side else w.work_area(app.x + app.width / 2, app.y + app.height / 2)
        left, top, right, bottom = area
        self.scale = min(2.0, max(1.0, app.dpi / 96.0), (right - left - 8) / FocusPainter.W, (bottom - top - 8) / FocusPainter.H)
        width, height = round(FocusPainter.W * self.scale), round(FocusPainter.H * self.scale)
        centre = max(left + 40, min(right - 40, app.x + app.width / 2))
        x = max(left + 4, min(round(centre - width / 2), right - width - 4))
        y = round(head_y - height - 4)
        below = y < top + 4
        if below:
            y = min(bottom - height - 4, round(app.y + app.height + 6))
        offset_y = 0 if app.motion_reduced else round((1.0 - enter_e) * 8 * self.scale)
        y = y - offset_y if below else y + offset_y

        note = app.notes.active_focus_note()
        task_title = note["text"] if (note and app.session.phase == "focus") else ""
        strength = self.fade.strength
        prog_step = round(app.session.progress * 100)
        theme = get_theme(app.theme_name)
        key = (
            app.session.remaining, app.session.phase, app.session.paused, prog_step,
            round(strength * 16), theme.name, self.hover_btn, x, y, app.topmost,
            round(self.scale, 3), enter_alpha // 8, task_title,
        )
        if force or key != self.last:
            surf = self.painter.surface(
                app.session.remaining, app.session.phase, app.session.paused,
                app.session.progress, strength, theme, self.hover_btn, self.scale, task_title,
            )
            surf.display(self.hwnd, x, y, alpha=enter_alpha)
            self.sync_topmost()
            self.position = (x, y)
            self.last = key
        w.user.ShowWindow(self.hwnd, 4)

    def _dispatch(self, hwnd, message, wp, lp):
        try:
            if message == 0x21:
                return 3  # MA_NOACTIVATE
            if message in (0x200, 0x202) and not self.app.session.active:
                w.user.ShowWindow(hwnd, 0)
                return 0
            if message == 0x200:
                if not self.tracking:
                    tme = w.TRACKMOUSEEVENT(cbSize=C.sizeof(w.TRACKMOUSEEVENT), dwFlags=2, hwndTrack=hwnd, dwHoverTime=0)
                    w.user.TrackMouseEvent(C.byref(tme))
                    self.tracking = True
                lx = C.c_short(lp & 0xFFFF).value / max(1.0, self.scale)
                ly = C.c_short((lp >> 16) & 0xFFFF).value / max(1.0, self.scale)
                self.touch()
                btn = self._hit_btn(lx, ly)
                if btn != self.hover_btn:
                    self.hover_btn = btn
                    self.update(force=True)
                return 0
            if message == 0x02A3:  # WM_MOUSELEAVE
                self.tracking = False
                if self.hover_btn != -1:
                    self.hover_btn = -1
                    self.update(force=True)
                return 0
            if message == 0x202:
                lx = C.c_short(lp & 0xFFFF).value / max(1.0, self.scale)
                ly = C.c_short((lp >> 16) & 0xFFFF).value / max(1.0, self.scale)
                btn = self._hit_btn(lx, ly)
                self.touch()
                if btn == 0:
                    self.app.toggle_pause_focus()
                elif btn == 1:
                    self.app.stop_focus()
                self.update(force=True)
                return 0
            if message == 0x205:
                self.touch()
                self.app.open_menu()
                return 0
        except Exception:
            log.exception("FocusOverlay event failed")
        return w.user.DefWindowProcW(hwnd, message, wp, lp)

    def close(self):
        if self.hwnd and w.user.IsWindow(self.hwnd):
            w.user.DestroyWindow(self.hwnd)
        self.hwnd = None
        self.painter.close()
        w.user.UnregisterClassW(self.CLASS, self.app.class_instance)


class BubblePainter:
    MAX_W = 256
    PAD_X = 14
    PAD_Y = 9
    TAIL_H = 7
    MARGIN = 6

    def __init__(self):
        self.fonts = FontPool()
        self.cache: OrderedDict = OrderedDict()

    def surface(self, text: str, theme: Theme, scale: float = 1.0, tail_up: bool = False) -> w.Surface:
        scale = round(max(1.0, min(2.0, scale)), 3)
        key = (text, theme.name, scale, bool(tail_up))
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]

        font = self.fonts.font(UI_FONTS, 13.0, bold=False)
        tw, th = measure_text(self.fonts, text, font, self.MAX_W - self.PAD_X * 2, 140.0, wrap=True)
        bw = max(72.0, min(float(self.MAX_W), tw + self.PAD_X * 2))
        bh = max(34.0, min(130.0, th + 2.0 + self.PAD_Y * 2))
        single_line = th <= 24.0
        m = self.MARGIN
        total_w = bw + m * 2
        total_h = bh + self.TAIL_H + m * 2

        top = (m + self.TAIL_H) if tail_up else m
        left = m
        r = 12.0
        cx = left + bw / 2.0

        def build_path(ox: float = 0.0, oy: float = 0.0):
            path = w.PTR()
            w.gdicheck(w.gdip.GdipCreatePath(0, C.byref(path)))
            lx, ty = left + ox, top + oy
            d = r * 2.0
            w.gdip.GdipAddPathArc(path, lx, ty, d, d, 180, 90)
            if tail_up:
                w.gdip.GdipAddPathLine(path, cx + ox - 6, ty, cx + ox, ty - self.TAIL_H)
                w.gdip.GdipAddPathLine(path, cx + ox, ty - self.TAIL_H, cx + ox + 6, ty)
            w.gdip.GdipAddPathArc(path, lx + bw - d, ty, d, d, 270, 90)
            w.gdip.GdipAddPathArc(path, lx + bw - d, ty + bh - d, d, d, 0, 90)
            if not tail_up:
                w.gdip.GdipAddPathLine(path, cx + ox + 6, ty + bh, cx + ox, ty + bh + self.TAIL_H)
                w.gdip.GdipAddPathLine(path, cx + ox, ty + bh + self.TAIL_H, cx + ox - 6, ty + bh)
            w.gdip.GdipAddPathArc(path, lx, ty + bh - d, d, d, 90, 90)
            w.gdip.GdipClosePathFigure(path)
            return path

        with Canvas(total_w, total_h, scale, self.fonts) as cv:
            # Soft shadow
            sh_path = build_path(0.0, 2.0)
            sh_brush = w.PTR()
            w.gdicheck(w.gdip.GdipCreateSolidFill(argb(theme.shadow_rgb, 36 if not theme.is_dark else 76), C.byref(sh_brush)))
            try:
                w.gdip.GdipFillPath(cv._gfx, sh_brush, sh_path)
            finally:
                w.gdip.GdipDeleteBrush(sh_brush)
                w.gdip.GdipDeletePath(sh_path)

            # Main bubble body + crisp border
            path = build_path()
            fill = w.PTR()
            pen = w.PTR()
            w.gdicheck(w.gdip.GdipCreateSolidFill(argb(theme.surface, 246), C.byref(fill)))
            w.gdicheck(w.gdip.GdipCreatePen1(argb(theme.border_strong, 230), 1.1, 2, C.byref(pen)))
            try:
                w.gdip.GdipFillPath(cv._gfx, fill, path)
                w.gdip.GdipDrawPath(cv._gfx, pen, path)
            finally:
                w.gdip.GdipDeleteBrush(fill)
                w.gdip.GdipDeletePen(pen)
                w.gdip.GdipDeletePath(path)

            cv.text(text, left + self.PAD_X - 2, top + self.PAD_Y - 1, bw - self.PAD_X * 2 + 4,
                    bh - self.PAD_Y * 2 + 2, font, argb(theme.text),
                    align=1 if single_line else 0, valign=1, ellipsis=False, wrap=True)
            surf = cv.to_surface()

        self.cache[key] = surf
        while len(self.cache) > 12:
            _, old = self.cache.popitem(last=False)
            old.close()
        return surf

    def close(self):
        for s in self.cache.values():
            s.close()
        self.cache.clear()
        self.fonts.close()


class SpeechBubble:
    """Click-through layered speech bubble matching the unified theme."""
    CLASS = "PixelPetBubbleV3"

    def __init__(self, app):
        self.app = app
        self.painter = BubblePainter()
        self.text = ""
        self.until = 0.0
        self.shown_at = 0.0
        self.enter_seconds = 0.15
        self.fade_seconds = 0.45
        self.last = None
        self.callback = w.WNDPROC(self._dispatch)
        self.definition = w.WNDCLASS(lpfnWndProc=self.callback, hInstance=app.class_instance, lpszClassName=self.CLASS)
        w.checked(w.user.RegisterClassW(C.byref(self.definition)))
        ex = 0x80000 | 0x80 | 0x20 | 0x08000000 | (8 if app.topmost else 0)
        self.hwnd = w.checked(w.user.CreateWindowExW(
            ex, self.CLASS, "", 0x80000000, 0, 0, 10, 10, app.hwnd, None, app.class_instance, None,
        ))

    def _dispatch(self, hwnd, message, wp, lp):
        if message == 0x21:
            return 3
        return w.user.DefWindowProcW(hwnd, message, wp, lp)

    def sync_topmost(self):
        if self.hwnd and w.user.IsWindow(self.hwnd):
            w.user.SetWindowPos(self.hwnd, w.W.HWND(-1 if self.app.topmost else -2), 0, 0, 0, 0, 0x13)

    def show(self, text: str, duration: float = 4.2):
        self.text = str(text or "").strip()[:120]
        if not self.text:
            self.hide()
            return
        now = time.monotonic()
        self.shown_at = now
        self.until = now + max(1.0, duration)
        self.update(now=now, force=True)

    def hide(self):
        self.until = self.shown_at = 0.0
        self.last = None
        if self.hwnd and w.user.IsWindow(self.hwnd):
            w.user.ShowWindow(self.hwnd, 0)

    def update(self, now: float | None = None, force: bool = False):
        if not self.hwnd or not w.user.IsWindow(self.hwnd):
            return
        now = time.monotonic() if now is None else now
        app = self.app
        if not self.until or not self.text or now >= self.until or not w.user.IsWindowVisible(app.hwnd):
            if self.until:
                self.hide()
            return
        remaining = self.until - now
        enter_t = 1.0 if app.motion_reduced else min(1.0, max(0.0, (now - self.shown_at) / self.enter_seconds))
        enter_e = ease_out_pop(enter_t)
        fade_e = 1.0 if remaining >= self.fade_seconds else smoothstep(max(0.0, remaining / self.fade_seconds))
        base_alpha = 255.0 * (1.0 if app.motion_reduced else max(0.2, enter_e)) * fade_e
        alpha = max(0, min(255, round(base_alpha * (1.0 if app.safe_mode else app.opacity))))

        area = app.edge.area if app.edge.side else w.work_area(app.x + app.width / 2, app.y + app.height / 2)
        left, top, right, bottom = area
        scale = min(2.0, max(1.0, app.dpi / 96.0))
        theme = get_theme(app.theme_name)
        probe = self.painter.surface(self.text, theme, scale, False)
        bw, bh = probe.width, probe.height
        x = max(left + 6, min(round(app.x + app.width / 2 - bw / 2), right - bw - 6))
        top_px = app.library.head_top(app.player.action, app.player.index, app.imaging)
        anchor_y = round(app.y + top_px * app.pixel_scale - app.lift - bh - 4)
        if app.overlay and w.user.IsWindowVisible(app.overlay.hwnd):
            anchor_y = app.overlay.position[1] - bh - 2
        tail_up = anchor_y < top + 4
        offset_y = 0 if app.motion_reduced else round((1.0 - enter_e) * 8 * scale)
        y = (min(bottom - bh - 6, round(app.y + app.height + 4)) - offset_y) if tail_up else (anchor_y + offset_y)

        key = (self.text, theme.name, round(scale, 3), tail_up, x, y, alpha // 8, app.topmost)
        if force or key != self.last:
            surf = self.painter.surface(self.text, theme, scale, tail_up)
            surf.display(self.hwnd, x, y, alpha=alpha)
            self.sync_topmost()
            self.last = key
        w.user.ShowWindow(self.hwnd, 4)

    def close(self):
        if self.hwnd and w.user.IsWindow(self.hwnd):
            w.user.DestroyWindow(self.hwnd)
        self.hwnd = None
        self.painter.close()
        w.user.UnregisterClassW(self.CLASS, self.app.class_instance)


class CapsulePainter:
    W, H = 296, 54
    PAD = 6  # shadow padding

    def __init__(self):
        self.fonts = FontPool()
        self.cache: OrderedDict = OrderedDict()

    def surface(self, focusing: bool, paused: bool, hover_idx: int, theme: Theme, scale: float = 1.0) -> w.Surface:
        scale = round(max(1.0, min(2.0, scale)), 3)
        key = (bool(focusing), bool(paused), int(hover_idx), theme.name, scale)
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]

        font = self.fonts.font(UI_FONTS, 12.0, bold=True)
        p = self.PAD
        cw, ch = self.W - p * 2, self.H - p * 2
        slots = (
            ("play" if (focusing and paused) else ("pause" if focusing else "clock"),
             "继续" if (focusing and paused) else ("暂停" if focusing else "专注")),
            ("list", "待办"),
            ("tea", "热茶"),
            ("sliders", "面板"),
        )
        with Canvas(self.W, self.H, scale, self.fonts) as cv:
            cv.card(p, p, cw, ch, ch / 2.0, argb(theme.surface, 248),
                    argb(theme.border, 235), theme.shadow_rgb, 36 if not theme.is_dark else 76)
            inner_pad = 4.0
            slot_w = (cw - inner_pad * 2) / 4.0
            for idx, (icon_name, label) in enumerate(slots):
                sx = p + inner_pad + idx * slot_w + 1.5
                sy = p + inner_pad
                sw = slot_w - 3.0
                sh = ch - inner_pad * 2
                primary = idx == 0
                hovered = idx == hover_idx
                if primary:
                    bg = theme.accent_hover if hovered else theme.accent
                    fg = theme.on_accent
                else:
                    bg = theme.surface_hover if hovered else (theme.segment_active if theme.is_dark else theme.surface_subtle)
                    fg = theme.text
                cv.fill_round_rect(sx, sy, sw, sh, sh / 2.0, argb(bg))
                if not primary and theme.is_dark and not hovered:
                    cv.stroke_round_rect(sx + 0.5, sy + 0.5, sw - 1.0, sh - 1.0, sh / 2.0, argb(theme.segment_border, 190), 1.0)
                lw, _ = measure_text(self.fonts, label, font, sw, sh, wrap=False)
                gw = 12.0 + 4.0 + lw
                gx = sx + (sw - gw) / 2.0
                cv.draw_icon(icon_name, gx + 6.0, sy + sh / 2.0, 12.0, argb(fg), 1.6)
                cv.text(label, gx + 15.0, sy, lw + 4.0, sh, font, argb(fg), align=0, valign=1, ellipsis=False)
            surf = cv.to_surface()

        self.cache[key] = surf
        while len(self.cache) > 16:
            _, old = self.cache.popitem(last=False)
            old.close()
        return surf

    def close(self):
        for s in self.cache.values():
            s.close()
        self.cache.clear()
        self.fonts.close()


class QuickCapsule:
    """Floating 4-action pill toggled by middle-click or menu; zero focus steal."""
    CLASS = "PixelPetQuickCapsuleV2"

    def __init__(self, app):
        self.app = app
        self.painter = CapsulePainter()
        self.visible = False
        self.shown_at = 0.0
        self.until = 0.0
        self.enter_seconds = 0.15
        self.fade_seconds = 0.4
        self.hover_idx = -1
        self.tracking = False
        self.scale = 1.0
        self.last = None
        self.callback = w.WNDPROC(self._dispatch)
        self.definition = w.WNDCLASS(
            lpfnWndProc=self.callback,
            hInstance=app.class_instance,
            hCursor=w.user.LoadCursorW(None, C.c_void_p(32649)),  # IDC_HAND
            lpszClassName=self.CLASS,
        )
        w.checked(w.user.RegisterClassW(C.byref(self.definition)))
        ex = 0x80000 | 0x80 | 0x08000000 | (8 if app.topmost else 0)
        self.hwnd = w.checked(w.user.CreateWindowExW(
            ex, self.CLASS, "", 0x80000000, 0, 0, CapsulePainter.W, CapsulePainter.H,
            app.hwnd, None, app.class_instance, None,
        ))

    def sync_topmost(self):
        if self.hwnd and w.user.IsWindow(self.hwnd):
            w.user.SetWindowPos(self.hwnd, w.W.HWND(-1 if self.app.topmost else -2), 0, 0, 0, 0, 0x13)

    def toggle(self):
        if self.visible:
            self.hide()
        else:
            self.show()

    def show(self, duration: float = 5.0):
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
        if self.hwnd and w.user.IsWindow(self.hwnd):
            w.user.ShowWindow(self.hwnd, 0)

    def _slot_at(self, px: int) -> int:
        lx = px / max(1.0, self.scale)
        inner_left = CapsulePainter.PAD + 4.0
        inner_w = CapsulePainter.W - (CapsulePainter.PAD + 4.0) * 2
        rel = lx - inner_left
        if rel < 0 or rel >= inner_w:
            return -1
        idx = int(rel // (inner_w / 4.0))
        return idx if 0 <= idx < 4 else -1

    def trigger_slot(self, idx: int):
        self.hide()
        if idx == 0:
            if self.app.session.active:
                self.app.toggle_pause_focus()
            else:
                self.app.begin_focus()
        elif idx == 1:
            self.app.open_hub("todo")
        elif idx == 2:
            self.app.serve_tea()
        elif idx == 3:
            self.app.open_hub("settings")

    def _dispatch(self, hwnd, message, wp, lp):
        if message == 0x21:
            return 3
        if message == 0x200:
            if not self.tracking:
                tme = w.TRACKMOUSEEVENT(cbSize=C.sizeof(w.TRACKMOUSEEVENT), dwFlags=2, hwndTrack=hwnd, dwHoverTime=0)
                w.user.TrackMouseEvent(C.byref(tme))
                self.tracking = True
            idx = self._slot_at(C.c_short(lp & 0xFFFF).value)
            now = time.monotonic()
            self.until = max(self.until, now + 3.0)
            if idx != self.hover_idx:
                self.hover_idx = idx
                self.update(now=now, force=True)
            return 0
        if message == 0x02A3:
            self.tracking = False
            if self.hover_idx != -1:
                self.hover_idx = -1
                self.update(force=True)
            return 0
        if message == 0x202:
            idx = self._slot_at(C.c_short(lp & 0xFFFF).value)
            if 0 <= idx < 4:
                self.trigger_slot(idx)
            else:
                self.hide()
            return 0
        if message == 0x205:
            self.hide()
            self.app.open_menu()
            return 0
        return w.user.DefWindowProcW(hwnd, message, wp, lp)

    def update(self, now: float | None = None, force: bool = False):
        if not self.hwnd or not w.user.IsWindow(self.hwnd) or not self.visible:
            return
        now = time.monotonic() if now is None else now
        app = self.app
        if now >= self.until or not w.user.IsWindowVisible(app.hwnd) or app.dragging or app.scene.quiet:
            self.hide()
            return
        remaining = self.until - now
        enter_t = 1.0 if app.motion_reduced else min(1.0, max(0.0, (now - self.shown_at) / self.enter_seconds))
        enter_e = ease_out_pop(enter_t)
        fade_e = 1.0 if remaining >= self.fade_seconds else smoothstep(max(0.0, remaining / self.fade_seconds))
        alpha = max(0, min(255, round(255.0 * (1.0 if app.motion_reduced else max(0.2, enter_e)) * fade_e)))
        area = app.edge.area if app.edge.side else w.work_area(app.x + app.width / 2, app.y + app.height / 2)
        left, top, right, bottom = area
        self.scale = min(2.0, max(1.0, app.dpi / 96.0), (right - left - 8) / CapsulePainter.W)
        cw = round(CapsulePainter.W * self.scale)
        ch = round(CapsulePainter.H * self.scale)
        x = max(left + 6, min(round(app.x + app.width / 2 - cw / 2), right - cw - 6))
        offset_y = 0 if app.motion_reduced else round((1.0 - enter_e) * 8 * self.scale)
        y = round(app.y + app.height - ch - 2) + offset_y
        if y < top + 4:
            y = min(bottom - ch - 4, round(app.y + 8))
        focusing = app.session.active
        paused = app.session.paused
        theme = get_theme(app.theme_name)
        key = (focusing, paused, self.hover_idx, theme.name, round(self.scale, 3), x, y, alpha // 8, app.topmost)
        if force or key != self.last:
            surf = self.painter.surface(focusing, paused, self.hover_idx, theme, self.scale)
            surf.display(self.hwnd, x, y, alpha=alpha)
            self.sync_topmost()
            self.last = key
        w.user.ShowWindow(self.hwnd, 4)

    def close(self):
        if self.hwnd and w.user.IsWindow(self.hwnd):
            w.user.DestroyWindow(self.hwnd)
        self.hwnd = None
        self.painter.close()
        w.user.UnregisterClassW(self.CLASS, self.app.class_instance)
