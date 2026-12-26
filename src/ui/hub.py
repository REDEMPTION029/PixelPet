"""Modern single-window PixelPet Control Hub (custom GDI+ cards, toggles, segmented controls & charts)."""
import ctypes as C
from dataclasses import dataclass
import logging
import os
import threading
import time
from ..core.config import DEFAULTS
from ..core.updater import RELEASES_PAGE, backup_private_data, describe_short, fetch_latest
from ..platform import paths
from ..platform import win32 as w
from ..version import VERSION
from .canvas import Canvas, FontPool, measure_text
from .theme import MONO_FONTS, UI_FONTS, Theme, argb, colorref, get_theme

log = logging.getLogger(__name__)
UPDATE_MSG = 0x8020
TOAST_TIMER = 201
TICK_TIMER = 202

TABS = (
    ("todo", "待办", "list"),
    ("focus", "专注", "clock"),
    ("settings", "设置", "sliders"),
    ("data", "数据", "database"),
)

TODO_FILTERS = (("open", "待办"), ("all", "全部"), ("done", "已完成"))
CHAT_OPTIONS = (
    ("关闭", (False, 75)),
    ("偶尔", (True, 150)),
    ("适中", (True, 75)),
    ("频繁", (True, 45)),
)


@dataclass
class Hit:
    id: str
    rect: tuple[float, float, float, float]
    action: str
    payload: object = None
    focusable: bool = True
    cursor: str = "hand"


def _in_rect(x: float, y: float, r: tuple[float, float, float, float]) -> bool:
    rx, ry, rw, rh = r
    return rx <= x <= rx + rw and ry <= y <= ry + rh


class PixelPetHub:
    """Unified, custom-rendered Fluent-minimal control hub replacing 9 legacy dialogs."""

    CLASS = "PixelPetHubV1"
    W, H = 472, 586
    HEADER_H = 52
    NAV_Y = 58
    NAV_H = 38
    CONTENT_Y = 108
    CONTENT_H = 446
    FOOTER_Y = 556

    def __init__(self, app):
        self.app = app
        self.hwnd = None
        self.edit_hwnd = None
        self._orig_edit_proc = None
        self._edit_proc_cb = None
        self.edit_font = None
        self.edit_brush = None
        self.edit_brush_rgb = None
        self.fonts = FontPool()

        self.scale = 1.0
        self.tab = "todo"
        self.todo_filter = "all"
        self.editing_id: int | None = None
        self.selected_todo_id: int | None = None
        self.confirm_clear_stats = False
        self.update_checking = False
        self.update_status = "未检查（手动触发，不自动覆盖程序）"
        self.release_url = RELEASES_PAGE
        self.toast_text = ""
        self.toast_until = 0.0

        self.scroll = {"todo": 0.0, "focus": 0.0, "settings": 0.0, "data": 0.0}
        self.max_scroll = 0.0
        self.hits: list[Hit] = []
        self._hit_clip: tuple[float, float, float, float] | None = None
        self.hover_id: str | None = None
        self.pressed_id: str | None = None
        self.focus_id: str | None = None
        self.tracking = False
        self._surface: w.Surface | None = None

        self._cursor_arrow = w.user.LoadCursorW(None, C.c_void_p(32512))
        self._cursor_hand = w.user.LoadCursorW(None, C.c_void_p(32649))
        self.callback = w.WNDPROC(self._dispatch)
        self.definition = w.WNDCLASS(
            style=0x0008,  # CS_DBLCLKS
            lpfnWndProc=self.callback,
            hInstance=app.class_instance,
            hIcon=app.icon_big,
            hCursor=self._cursor_arrow,
            lpszClassName=self.CLASS,
        )
        w.checked(w.user.RegisterClassW(C.byref(self.definition)))

    @property
    def visible(self) -> bool:
        return bool(self.hwnd and w.user.IsWindowVisible(self.hwnd))

    @property
    def theme(self) -> Theme:
        return get_theme(self.app.theme_name)

    def _ensure_window(self):
        if self.hwnd and w.user.IsWindow(self.hwnd):
            return
        area = w.work_area(self.app.x, self.app.y)
        self.scale = self._compute_scale(area, self.app.dpi)
        pw, ph = round(self.W * self.scale), round(self.H * self.scale)
        cx = (area[0] + area[2] - pw) // 2
        cy = (area[1] + area[3] - ph) // 2
        style = 0x80000000 | 0x02000000  # WS_POPUP | WS_CLIPCHILDREN
        self.hwnd = w.checked(w.user.CreateWindowExW(
            0x00040000, self.CLASS, "PixelPet · 控制中心", style,
            cx, cy, pw, ph, self.app.hwnd, None, self.app.class_instance, None,
        ))
        w.user.SendMessageW(self.hwnd, 0x80, 1, self.app.icon_big)
        w.user.SendMessageW(self.hwnd, 0x80, 0, self.app.icon_small)
        self._sync_chrome()
        self._create_edit()
        w.user.SetTimer(self.hwnd, TICK_TIMER, 500, None)

    def _create_edit(self):
        # Borderless native EDIT for rock-solid Chinese IME composition inside our custom rounded card.
        self.edit_hwnd = w.checked(w.user.CreateWindowExW(
            0, "EDIT", "", 0x40000000 | 0x0080,  # WS_CHILD | ES_AUTOHSCROLL (hidden initially)
            0, 0, 200, 24, self.hwnd, w.W.HMENU(41), self.app.class_instance, None,
        ))
        w.user.SendMessageW(self.edit_hwnd, 0xC5, 60, 0)  # EM_LIMITTEXT = 60
        cue = C.c_wchar_p("输入一条待办，按回车添加…")
        w.user.SendMessageW(self.edit_hwnd, 0x1501, 1, C.cast(cue, C.c_void_p).value)  # EM_SETCUEBANNER
        self._edit_proc_cb = w.WNDPROC(self._edit_dispatch)
        self._orig_edit_proc = w.user.SetWindowLongPtrW(
            self.edit_hwnd, -4, C.cast(self._edit_proc_cb, C.c_void_p).value
        )
        self._sync_edit_style()

    def _edit_dispatch(self, hwnd, message, wp, lp):
        if message == 0x100:  # WM_KEYDOWN
            if wp == 0x0D:  # Enter -> submit todo
                self._submit_todo_input()
                return 0
            if wp == 0x1B:  # Esc -> cancel edit or hide hub
                if self.editing_id is not None:
                    self._cancel_edit()
                    self.toast("已取消编辑")
                else:
                    self.hide()
                return 0
            if wp == 0x09:  # Tab -> cycle custom focusable controls
                shift = bool(w.user.GetAsyncKeyState(0x10) & 0x8000)
                w.user.SetFocus(self.hwnd)
                self._advance_focus(-1 if shift else 1)
                return 0
        if message == 0x102 and wp in (0x0D, 0x1B, 0x09):  # Suppress default ding beep
            return 0
        if message in (0x0007, 0x0008):  # WM_SETFOCUS / WM_KILLFOCUS -> repaint input ring
            self.invalidate()
        return w.user.DefWindowProcW(hwnd, message, wp, lp) if not self._orig_edit_proc else self._call_orig_edit(hwnd, message, wp, lp)

    def _call_orig_edit(self, hwnd, message, wp, lp):
        call_prev = getattr(self, "_call_window_proc", None)
        if call_prev is None:
            call_prev = w.bind(w.user, "CallWindowProcW", w.LRESULT, w.PTR, w.W.HWND, w.W.UINT, w.UINT_PTR, w.LRESULT)
            self._call_window_proc = call_prev
        return call_prev(w.PTR(self._orig_edit_proc), hwnd, message, wp, lp)

    def _compute_scale(self, area, dpi: int) -> float:
        left, top, right, bottom = area
        return min(2.0, max(1.0, dpi / 96.0), (right - left - 24) / self.W, (bottom - top - 24) / self.H)

    def _sync_chrome(self):
        if not self.hwnd or not w.user.IsWindow(self.hwnd):
            return
        t = self.theme
        w.apply_dwm_chrome(self.hwnd, dark=t.is_dark, rounded=True, border_color=colorref(t.border_strong))
        self._sync_edit_style()

    def _sync_edit_style(self):
        t = self.theme
        if self.edit_brush_rgb != t.surface:
            if self.edit_brush:
                w.gdi.DeleteObject(self.edit_brush)
            self.edit_brush = w.checked(w.gdi.CreateSolidBrush(colorref(t.surface)))
            self.edit_brush_rgb = t.surface
        if self.edit_hwnd and w.user.IsWindow(self.edit_hwnd):
            old_font = self.edit_font
            self.edit_font = w.checked(w.gdi.CreateFontW(
                -round(14.5 * self.scale), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Microsoft YaHei UI"
            ))
            w.user.SendMessageW(self.edit_hwnd, 0x30, self.edit_font, 1)
            if old_font:
                w.gdi.DeleteObject(old_font)
            w.user.InvalidateRect(self.edit_hwnd, None, True)

    def _position_edit(self):
        if not self.edit_hwnd or not w.user.IsWindow(self.edit_hwnd):
            return
        if self.tab == "todo" and self.visible:
            # Logical input text rect inside the rounded input box
            ex = round(30 * self.scale)
            ey = round((self.CONTENT_Y + 12) * self.scale)
            ew = round((296 if self.editing_id is None else 244) * self.scale)
            eh = round(22 * self.scale)
            w.user.SetWindowPos(self.edit_hwnd, None, ex, ey, ew, eh, 0x0014)
            w.user.ShowWindow(self.edit_hwnd, 5)
        else:
            w.user.ShowWindow(self.edit_hwnd, 0)

    def _read_edit_text(self) -> str:
        if not self.edit_hwnd:
            return ""
        buf = C.create_unicode_buffer(128)
        w.user.SendMessageW(self.edit_hwnd, 0x0D, 128, C.cast(buf, C.c_void_p).value)
        return buf.value

    def _set_edit_text(self, value: str):
        if self.edit_hwnd and w.user.IsWindow(self.edit_hwnd):
            w.user.SetWindowTextW(self.edit_hwnd, value)

    def open(self, tab: str = "todo", beside_pet: bool = False):
        self._ensure_window()
        if tab in ("todo", "focus", "settings", "data"):
            self.tab = tab
        self.confirm_clear_stats = False
        self._relayout_window(beside_pet=beside_pet)
        self._sync_chrome()
        w.user.ShowWindow(self.hwnd, 5)
        w.user.SetForegroundWindow(self.hwnd)
        self._position_edit()
        if self.tab == "todo" and self.edit_hwnd:
            w.user.SetFocus(self.edit_hwnd)
        else:
            w.user.SetFocus(self.hwnd)
        self.invalidate()

    def _relayout_window(self, beside_pet: bool = False, x: int | None = None, y: int | None = None):
        app = self.app
        area = app.edge.area if app.edge.side else w.work_area(app.x + app.width / 2, app.y + app.height / 2)
        left, top, right, bottom = area
        new_scale = self._compute_scale(area, app.dpi)
        if abs(new_scale - self.scale) > 0.002:
            self.scale = new_scale
            self._sync_edit_style()
        pw, ph = round(self.W * self.scale), round(self.H * self.scale)
        if x is None or y is None:
            if beside_pet:
                if app.edge.side == "left":
                    px = left + round(app.width * 0.6) + 12
                elif app.edge.side == "right":
                    px = right - round(app.width * 0.6) - pw - 12
                elif app.x - left > right - (app.x + app.width):
                    px = round(app.x - pw - 14)
                else:
                    px = round(app.x + app.width + 14)
                py = round(app.y + (app.height - ph) / 2)
            else:
                px = (left + right - pw) // 2
                py = (top + bottom - ph) // 2
            x = max(left + 8, min(px, right - pw - 8))
            y = max(top + 8, min(py, bottom - ph - 8))
        w.user.SetWindowPos(self.hwnd, None, x, y, pw, ph, 0x0014)

    def hide(self):
        self._cancel_edit(repaint=False)
        self.confirm_clear_stats = False
        if self.hwnd and w.user.IsWindow(self.hwnd):
            w.user.ShowWindow(self.hwnd, 0)

    def sync_theme(self):
        self._sync_chrome()
        self.invalidate()

    def toast(self, text: str, duration: float = 2.8):
        self.toast_text = text
        self.toast_until = time.monotonic() + duration
        if self.hwnd and w.user.IsWindow(self.hwnd):
            w.user.SetTimer(self.hwnd, TOAST_TIMER, int(duration * 1000) + 100, None)
        self.invalidate()

    def invalidate(self):
        if self.hwnd and w.user.IsWindow(self.hwnd):
            w.user.InvalidateRect(self.hwnd, None, False)

    def _cancel_edit(self, repaint: bool = True):
        self.editing_id = None
        self._set_edit_text("")
        self._position_edit()
        if repaint:
            self.invalidate()

    def _submit_todo_input(self):
        text = self._read_edit_text()
        if self.editing_id is not None:
            nid = self.editing_id
            ok, msg = self.app.notes.edit_by_id(nid, text)
            if ok:
                self._cancel_edit(repaint=False)
                self.selected_todo_id = nid
            self.toast(msg)
        else:
            ok, msg = self.app.notes.add(text)
            if ok:
                self._set_edit_text("")
                self.selected_todo_id = self.app.notes.notes[-1]["id"]
                if self.todo_filter == "done":
                    self.todo_filter = "all"
            self.toast(msg)

    # ------------------------------------------------------------------
    # Painting (declarative layout + hit registration in one crisp pass)
    # ------------------------------------------------------------------
    def render_surface(self) -> w.Surface:
        t = self.theme
        self.hits = []
        with Canvas(self.W, self.H, self.scale, self.fonts) as cv:
            cv.clear(argb(t.bg))
            self._paint_header(cv, t)
            self._paint_nav(cv, t)

            # Clip content viewport
            self._hit_clip = (0.0, float(self.CONTENT_Y), float(self.W), float(self.CONTENT_H))
            cv.set_clip(*self._hit_clip)
            if self.tab == "todo":
                self._paint_todo(cv, t)
            elif self.tab == "focus":
                self._paint_focus(cv, t)
            elif self.tab == "settings":
                self._paint_settings(cv, t)
            else:
                self._paint_data(cv, t)
            cv.reset_clip()
            self._hit_clip = None

            self._paint_scrollbar(cv, t)
            self._paint_footer(cv, t)
            # Subtle 1px outer frame (crisp on Windows 10 & 11 alike)
            cv.stroke_round_rect(0.5, 0.5, self.W - 1.0, self.H - 1.0, 10, argb(t.border_strong, 170), 1.0)
            return cv.to_surface()

    def _add_hit(self, hit_id: str, rect, action: str, payload=None, focusable: bool = True, cursor: str = "hand"):
        x, y, rw, rh = rect
        if self._hit_clip is not None:
            cx, cy, cw, ch = self._hit_clip
            x1 = max(x, cx)
            y1 = max(y, cy)
            x2 = min(x + rw, cx + cw)
            y2 = min(y + rh, cy + ch)
            if x2 <= x1 or y2 <= y1:
                return
            rect = (x1, y1, x2 - x1, y2 - y1)
        self.hits.append(Hit(hit_id, rect, action, payload, focusable, cursor))

    def _draw_focus_ring(self, cv: Canvas, t: Theme, rect, r: float):
        x, y, rw, rh = rect
        cv.stroke_round_rect(x - 1.5, y - 1.5, rw + 3.0, rh + 3.0, r + 1.5, argb(t.ring), 1.8)

    def _paint_header(self, cv: Canvas, t: Theme):
        f_title = self.fonts.font(UI_FONTS, 15.5, bold=True)
        f_ver = self.fonts.font(MONO_FONTS, 10.5, bold=True)

        cv.draw_icon("pet_mark", 30, 26, 20, argb(t.accent), 1.6, inner_color=argb(t.on_accent))
        cv.text("PixelPet", 48, 12, 92, 28, f_title, argb(t.text), align=0, valign=1, ellipsis=False)
        # Version pill
        cv.fill_round_rect(126, 17, 50, 19, 9.5, argb(t.accent_soft))
        cv.text(f"v{VERSION}", 126, 17, 50, 19, f_ver, argb(t.accent), align=1, valign=1, ellipsis=False)

        # Theme button & Close button
        theme_rect = (self.W - 84, 12, 30, 30)
        close_rect = (self.W - 46, 12, 30, 30)
        self._add_hit("hdr:theme", theme_rect, "toggle_theme")
        self._add_hit("hdr:close", close_rect, "close")

        for hid, rect, icon, is_danger in (
            ("hdr:theme", theme_rect, "sun" if t.is_dark else "moon", False),
            ("hdr:close", close_rect, "close", True),
        ):
            hov = self.hover_id == hid
            prs = self.pressed_id == hid
            if hov or prs:
                bg = t.danger_soft if is_danger else (t.surface_pressed if prs else t.surface_hover)
                cv.fill_round_rect(*rect, 8, argb(bg))
            fg = (t.danger if (is_danger and hov) else t.text_secondary)
            cv.draw_icon(icon, rect[0] + rect[2] / 2, rect[1] + rect[3] / 2, 14, argb(fg), 1.6)
            if self.focus_id == hid:
                self._draw_focus_ring(cv, t, rect, 8)

    def _paint_nav(self, cv: Canvas, t: Theme):
        x0, y0, nw, nh = 20.0, float(self.NAV_Y), self.W - 40.0, float(self.NAV_H)
        cv.fill_round_rect(x0, y0, nw, nh, 11, argb(t.segment_track))
        if t.is_dark:
            cv.stroke_round_rect(x0 + 0.5, y0 + 0.5, nw - 1.0, nh - 1.0, 10.5, argb(t.border, 180), 1.0)
        slot_w = (nw - 8.0) / len(TABS)
        f_tab = self.fonts.font(UI_FONTS, 12.5, bold=True)
        f_badge = self.fonts.font(MONO_FONTS, 10.0, bold=True)

        for idx, (key, label, icon) in enumerate(TABS):
            tx = x0 + 4.0 + idx * slot_w
            ty = y0 + 4.0
            tw = slot_w
            th = nh - 8.0
            hid = f"tab:{key}"
            rect = (tx, ty, tw, th)
            self._add_hit(hid, rect, "switch_tab", key)
            active = self.tab == key
            hovered = self.hover_id == hid
            if active:
                cv.card(tx, ty, tw, th, 8, argb(t.segment_active), argb(t.segment_border, 210),
                        t.shadow_rgb, 18 if not t.is_dark else 42)
            elif hovered:
                cv.fill_round_rect(tx, ty, tw, th, 8, argb(t.surface_hover))
            fg = t.accent if active else t.text_secondary
            has_badge = key == "todo" and self.app.notes.open_count > 0
            lw, _ = measure_text(self.fonts, label, f_tab, tw, th, wrap=False)
            badge_w = 20.0 if has_badge else 0.0
            total_w = 13.0 + 4.0 + lw + (4.0 + badge_w if has_badge else 0.0)
            gx = tx + (tw - total_w) / 2.0
            cv.draw_icon(icon, gx + 6.5, ty + th / 2, 13, argb(fg), 1.6)
            cv.text(label, gx + 16.0, ty, lw + 4.0, th, f_tab, argb(fg), align=0, valign=1, ellipsis=False)
            if has_badge:
                cnt = str(self.app.notes.open_count)
                bx = gx + 16.0 + lw + 3.0
                cv.fill_round_rect(bx, ty + 6, badge_w, 18, 9, argb(t.accent_soft))
                cv.text(cnt, bx, ty + 6, badge_w, 18, f_badge, argb(t.accent), align=1, valign=1, ellipsis=False)
            if self.focus_id == hid:
                self._draw_focus_ring(cv, t, rect, 8)

    def _paint_button(self, cv: Canvas, t: Theme, hid: str, rect, label: str, action: str, payload=None,
                      variant: str = "secondary", icon: str | None = None, font_size: float = 12.0, r: float = 9.0):
        self._add_hit(hid, rect, action, payload)
        hov = self.hover_id == hid
        prs = self.pressed_id == hid
        if variant == "primary":
            bg = t.accent_hover if (hov or prs) else t.accent
            fg = t.on_accent
            bd = None
        elif variant == "danger":
            bg = t.danger_soft if (hov or prs) else t.surface
            fg = t.danger
            bd = t.danger if hov else t.border
        elif variant == "subtle":
            bg = t.surface_pressed if prs else (t.surface_hover if hov else t.surface_subtle)
            fg = t.text
            bd = None
        else:
            bg = t.surface_pressed if prs else (t.surface_hover if hov else t.surface)
            fg = t.text
            bd = t.border_strong if hov else t.border
        cv.fill_round_rect(*rect, r, argb(bg))
        if bd is not None:
            cv.stroke_round_rect(rect[0] + 0.5, rect[1] + 0.5, rect[2] - 1, rect[3] - 1, r, argb(bd), 1.0)
        font = self.fonts.font(UI_FONTS, font_size, bold=(variant == "primary"))
        if icon:
            lw, _ = measure_text(self.fonts, label, font, rect[2] - 24, rect[3], wrap=False)
            icon_sz = 12.0
            gap = 5.0
            gw = icon_sz + gap + lw
            gx = rect[0] + max(10.0, (rect[2] - gw) / 2.0)
            cv.draw_icon(icon, gx + icon_sz / 2.0, rect[1] + rect[3] / 2.0, icon_sz, argb(fg), 1.6)
            cv.text(label, gx + icon_sz + gap - 1.0, rect[1], lw + 6.0, rect[3], font, argb(fg), align=0, valign=1, ellipsis=False)
        else:
            cv.text(label, rect[0] + 6, rect[1], rect[2] - 12, rect[3], font, argb(fg), align=1, valign=1, ellipsis=False)
        if self.focus_id == hid:
            self._draw_focus_ring(cv, t, rect, r)

    def _paint_segmented(self, cv: Canvas, t: Theme, prefix: str, rect, options: list[tuple[str, object]],
                         current_val, action: str):
        x, y, rw, rh = rect
        cv.fill_round_rect(x, y, rw, rh, 9, argb(t.segment_track))
        if t.is_dark:
            cv.stroke_round_rect(x + 0.5, y + 0.5, rw - 1.0, rh - 1.0, 8.5, argb(t.border, 170), 1.0)
        pad = 3.0
        sw = (rw - pad * 2) / len(options)
        font = self.fonts.font(UI_FONTS, 11.5, bold=False)
        font_b = self.fonts.font(UI_FONTS, 11.5, bold=True)
        for idx, (label, val) in enumerate(options):
            ox = x + pad + idx * sw
            oy = y + pad
            oh = rh - pad * 2
            hid = f"seg:{prefix}:{idx}"
            orect = (ox, oy, sw, oh)
            self._add_hit(hid, orect, action, val)
            active = val == current_val
            hov = self.hover_id == hid
            if active:
                cv.card(ox, oy, sw, oh, 6.5, argb(t.segment_active), argb(t.segment_border, 210),
                        t.shadow_rgb, 14 if not t.is_dark else 36)
            elif hov:
                cv.fill_round_rect(ox, oy, sw, oh, 6.5, argb(t.surface_hover))
            cv.text(label, ox + 2, oy, sw - 4, oh, font_b if active else font,
                    argb(t.accent if active else t.text_secondary), align=1, valign=1, ellipsis=False)
            if self.focus_id == hid:
                self._draw_focus_ring(cv, t, orect, 6.5)

    # ------------------------------------------------------------------
    # Tab 1: Todo
    # ------------------------------------------------------------------
    def _paint_todo(self, cv: Canvas, t: Theme):
        store = self.app.notes
        y = float(self.CONTENT_Y)

        # Input card container (hosts native EDIT cleanly)
        input_focused = bool(self.edit_hwnd and w.user.GetFocus() == self.edit_hwnd)
        in_w = 316.0 if self.editing_id is None else 264.0
        cv.card(20, y + 2, in_w, 40, 11, argb(t.surface),
                argb(t.ring if input_focused else t.border_strong if self.editing_id else t.border),
                t.shadow_rgb, 12 if not t.is_dark else 26)
        if input_focused:
            cv.stroke_round_rect(20.5, y + 2.5, in_w - 1, 39, 10.5, argb(t.ring), 1.6)

        if self.editing_id is not None:
            self._paint_button(cv, t, "todo:submit", (292, y + 3, 76, 38), "保存", "todo_submit", variant="primary", r=10)
            self._paint_button(cv, t, "todo:cancel", (374, y + 3, 78, 38), "取消", "todo_cancel", variant="secondary", r=10)
        else:
            self._paint_button(cv, t, "todo:submit", (344, y + 3, 108, 38), "添加", "todo_submit",
                               variant="primary", icon="plus", r=10)

        # Filter bar + clear done
        fy = y + 52
        filter_opts = [
            (f"待办 {store.open_count}", "open"),
            (f"全部 {len(store.notes)}", "all"),
            (f"已完成 {store.done_count}", "done"),
        ]
        self._paint_segmented(cv, t, "todo_filter", (20, fy, 260, 32), filter_opts, self.todo_filter, "todo_filter")
        if store.done_count > 0:
            self._paint_button(cv, t, "todo:clear_done", (352, fy, 100, 32), "清理已完成", "todo_clear_done",
                               variant="danger", font_size=11.5, r=8)

        # List viewport
        list_top = fy + 42
        list_h = self.CONTENT_Y + self.CONTENT_H - list_top
        items = store.ordered_notes(self.todo_filter)
        row_h = 54.0
        gap = 8.0
        total_h = len(items) * (row_h + gap)
        self.max_scroll = max(0.0, total_h - list_h + 6.0)
        self.scroll["todo"] = max(0.0, min(self.scroll["todo"], self.max_scroll))

        self._hit_clip = (14.0, list_top, float(self.W - 28), list_h)
        cv.set_clip(*self._hit_clip)
        if not items:
            f_empty = self.fonts.font(UI_FONTS, 13.0, bold=False)
            f_sub = self.fonts.font(UI_FONTS, 11.5, bold=False)
            msg = "还没有待办事项" if self.todo_filter != "done" else "还没有已完成的事项"
            cv.text(msg, 20, list_top + 68, self.W - 40, 24, f_empty, argb(t.text_secondary), align=1, valign=1)
            cv.text("在上方输入框写下一件小事，按回车即可添加", 20, list_top + 94, self.W - 40, 20,
                    f_sub, argb(t.text_muted), align=1, valign=1)
            return

        focus_note = store.active_focus_note()
        focusing_id = focus_note["id"] if (focus_note and self.app.session.active) else store.focus_id
        f_item = self.fonts.font(UI_FONTS, 13.0, bold=False)
        f_meta = self.fonts.font(UI_FONTS, 10.5, bold=True)

        for idx, note in enumerate(items):
            ry = list_top + idx * (row_h + gap) - self.scroll["todo"]
            if ry + row_h < list_top - 4 or ry > list_top + list_h + 4:
                continue
            nid = note["id"]
            is_done = note["done"]
            is_pinned = bool(note.get("pinned")) and not is_done
            is_focusing = focusing_id == nid and not is_done
            row_hid = f"todo:row:{nid}"
            row_rect = (20.0, ry, self.W - 40.0, row_h)
            hov_row = self.hover_id is not None and self.hover_id.startswith(f"todo:") and self.hover_id.endswith(f":{nid}")

            border_col = t.focus if is_focusing else (t.border_strong if hov_row else t.border)
            bg_col = t.focus_soft if is_focusing else (t.surface_subtle if is_done else t.surface)
            cv.card(*row_rect, 11, argb(bg_col), argb(border_col), t.shadow_rgb, 10 if (not is_done and not t.is_dark) else 0)

            # Checkbox hit
            chk_rect = (32.0, ry + 17.0, 20.0, 20.0)
            chk_hid = f"todo:chk:{nid}"
            self._add_hit(chk_hid, chk_rect, "todo_toggle", nid)
            cv.draw_checkbox(chk_rect[0], chk_rect[1], 20.0, is_done, t, hovered=(self.hover_id == chk_hid))

            # Text area (also click/dblclick target)
            text_x = 62.0
            text_w = 248.0
            self._add_hit(row_hid, (text_x, ry, text_w, row_h), "todo_select", nid, focusable=False)
            ty_main = ry + (8.0 if (is_focusing or is_pinned) else 15.0)
            txt_color = t.text_muted if is_done else t.text
            cv.text(note["text"], text_x, ty_main, text_w, 22, f_item, argb(txt_color), align=0, valign=1, ellipsis=True)
            if is_done:
                measured_w, _ = measure_text(self.fonts, note["text"], f_item, text_w, 22, wrap=False)
                line_w = min(text_w - 4, max(20.0, measured_w - 2.0))
                cv.line(text_x + 1, ty_main + 11, text_x + line_w, ty_main + 11, argb(t.text_muted, 190), 1.1)

            if is_focusing:
                cv.fill_round_rect(text_x, ry + 32, 54, 16, 8, argb(t.focus, 36))
                cv.text("专注中", text_x, ry + 32, 54, 16, f_meta, argb(t.focus), align=1, valign=1, ellipsis=False)
            elif is_pinned:
                cv.fill_round_rect(text_x, ry + 32, 46, 16, 8, argb(t.accent_soft))
                cv.text("已置顶", text_x, ry + 32, 46, 16, f_meta, argb(t.accent), align=1, valign=1, ellipsis=False)

            # Right-side crisp vector icon buttons: Focus | Pin | Edit | Delete
            bx = self.W - 20.0 - 12.0
            btns = [
                ("del", "trash", "todo_delete", t.danger, t.danger_soft),
                ("edit", "edit", "todo_edit", t.text_secondary, t.surface_hover),
            ]
            if not is_done:
                btns.append(("pin", "pin_filled" if is_pinned else "pin", "todo_pin",
                             t.accent if is_pinned else t.text_secondary, t.accent_soft))
                btns.append(("foc", "play", "todo_focus",
                             t.focus if is_focusing else t.accent, t.focus_soft if is_focusing else t.accent_soft))

            for tag, icon, act, fg_col, bg_hov in btns:
                bx -= 30.0
                brect = (bx, ry + 13.0, 26.0, 28.0)
                bhid = f"todo:{tag}:{nid}"
                self._add_hit(bhid, brect, act, nid)
                if self.hover_id == bhid:
                    cv.fill_round_rect(*brect, 7, argb(bg_hov))
                cv.draw_icon(icon, brect[0] + 13, brect[1] + 14, 12.5,
                             argb(fg_col if (self.hover_id == bhid or tag in ("pin", "foc") and (is_pinned or is_focusing)) else t.text_secondary), 1.5)
                if self.focus_id == bhid:
                    self._draw_focus_ring(cv, t, brect, 7)

    # ------------------------------------------------------------------
    # Tab 2: Focus & 7-Day Review
    # ------------------------------------------------------------------
    def _paint_focus(self, cv: Canvas, t: Theme):
        self.max_scroll = 0.0
        self.scroll["focus"] = 0.0
        app = self.app
        s = app.session
        y = float(self.CONTENT_Y) + 2

        # Hero Focus Card
        is_break = s.phase == "break"
        accent = t.rest if is_break else (t.focus if s.active else t.accent)
        cv.card(20, y, self.W - 40, 140, 14, argb(t.surface), argb(t.border), t.shadow_rgb, 14 if not t.is_dark else 30)

        f_badge = self.fonts.font(UI_FONTS, 11.5, bold=True)
        f_clock = self.fonts.font(MONO_FONTS, 35.0, bold=True)
        f_sub = self.fonts.font(UI_FONTS, 12.0, bold=False)

        badge_text = "休息中" if is_break else ("专注已暂停" if (s.active and s.paused) else ("专注中" if s.active else "准备就绪"))
        badge_bg = t.rest_soft if is_break else (t.focus_soft if s.active else t.accent_soft)
        cv.fill_round_rect(36, y + 12, 82, 22, 11, argb(badge_bg))
        cv.text(badge_text, 36, y + 12, 82, 22, f_badge, argb(accent), align=1, valign=1, ellipsis=False)

        note = app.notes.active_focus_note()
        if note and s.phase == "focus":
            cv.text(f"当前任务：{note['text']}", 128, y + 12, self.W - 164, 22, f_sub, argb(t.text_secondary), align=0, valign=1, ellipsis=True)
        else:
            cv.text(f"默认 {app.focus_minutes} 分钟专注 · {app.break_minutes} 分钟休息", 128, y + 12,
                    self.W - 164, 22, f_sub, argb(t.text_muted), align=0, valign=1)

        rem = s.remaining if s.active else app.focus_minutes * 60
        mm, ss = divmod(rem, 60)
        cv.text(f"{mm:02}:{ss:02}", 36, y + 36, 200, 46, f_clock, argb(t.text), align=0, valign=1, ellipsis=False)

        # Progress bar
        cv.fill_round_rect(36, y + 86, self.W - 72, 5, 2.5, argb(t.surface_subtle))
        if s.active and s.progress > 0:
            cv.fill_round_rect(36, y + 86, max(8.0, (self.W - 72) * s.progress), 5, 2.5, argb(accent))

        # Action row
        if s.active:
            self._paint_button(cv, t, "foc:pause", (36, y + 99, 136, 32),
                               "继续计时" if s.paused else "暂停计时", "focus_pause",
                               variant="primary", icon="play" if s.paused else "pause", r=9)
            self._paint_button(cv, t, "foc:stop", (182, y + 99, 112, 32),
                               "结束本轮", "focus_stop", variant="danger", icon="stop", r=9)
        else:
            self._paint_button(cv, t, "foc:start", (36, y + 99, 146, 32),
                               f"开始 {app.focus_minutes} 分钟", "focus_start",
                               variant="primary", icon="play", r=9)
            self._paint_button(cv, t, "foc:quick5", (192, y + 99, 118, 32),
                               "短时 5 分钟", "focus_quick5", variant="secondary", r=9)

        # 3-KPI strip
        ky = y + 150
        today = app.stats.today()
        kpis = (
            (str(today["focus_seconds"] // 60), "今日专注(分)"),
            (str(today["completed"]), "完成轮次"),
            (str(today["breaks"]), "休息次数"),
        )
        kw = (self.W - 40 - 16) / 3.0
        f_num = self.fonts.font(MONO_FONTS, 20.0, bold=True)
        f_lbl = self.fonts.font(UI_FONTS, 11.0, bold=False)
        for i, (num, lbl) in enumerate(kpis):
            kx = 20 + i * (kw + 8)
            cv.card(kx, ky, kw, 58, 11, argb(t.surface), argb(t.border))
            cv.text(num, kx, ky + 7, kw, 26, f_num, argb(t.accent if i == 0 else t.text), align=1, valign=1, ellipsis=False)
            cv.text(lbl, kx, ky + 34, kw, 18, f_lbl, argb(t.text_muted), align=1, valign=1, ellipsis=False)

        # 7-Day Focus Bar Chart Card
        cy = ky + 68
        cv.card(20, cy, self.W - 40, 122, 12, argb(t.surface), argb(t.border))
        f_sec = self.fonts.font(UI_FONTS, 12.5, bold=True)
        f_tiny = self.fonts.font(MONO_FONTS, 10.0, bold=False)
        recent = app.stats.recent_days(7)
        total_7d = sum(d["minutes"] for d in recent)
        cv.text(f"近 7 天专注 · 合计 {total_7d} 分钟", 34, cy + 9, 260, 20, f_sec, argb(t.text), align=0, valign=1)

        clear_label = "确认清空?" if self.confirm_clear_stats else "清空统计"
        self._paint_button(cv, t, "foc:clear", (self.W - 112, cy + 7, 78, 24), clear_label,
                           "focus_clear_stats", variant="danger" if self.confirm_clear_stats else "subtle", font_size=11.0, r=7)

        max_m = max([d["minutes"] for d in recent] + [30])
        chart_x, chart_w = 34.0, self.W - 68.0
        base_y = cy + 95.0
        bar_max_h = 44.0
        col_w = chart_w / 7.0
        cv.line(chart_x, base_y, chart_x + chart_w, base_y, argb(t.border), 1.0, round_cap=False)
        for i, item in enumerate(recent):
            bx = chart_x + i * col_w + (col_w - 24.0) / 2.0
            mins = item["minutes"]
            bh = max(4.0, bar_max_h * (mins / max_m)) if mins > 0 else 3.0
            bar_col = t.accent if item["is_today"] else (t.accent_soft if mins > 0 else t.surface_subtle)
            cv.fill_round_rect(bx, base_y - bh, 24.0, bh, 4.0, argb(bar_col))
            if mins > 0:
                cv.text(str(mins), bx - 6, base_y - bh - 16, 36, 14, f_tiny,
                        argb(t.accent if item["is_today"] else t.text_muted), align=1, valign=1, ellipsis=False)
            cv.text(item["label"], bx - 10, base_y + 4, 44, 16, f_tiny,
                    argb(t.text if item["is_today"] else t.text_muted), align=1, valign=1, ellipsis=False)

        # Compact Timer Preferences Card (with clean 10px breathing space above footer)
        py = cy + 132
        cv.card(20, py, self.W - 40, 82, 12, argb(t.surface), argb(t.border))
        f_row = self.fonts.font(UI_FONTS, 12.0, bold=False)
        cv.text("专注时长", 34, py + 11, 68, 28, f_row, argb(t.text_secondary), align=0, valign=1)
        self._paint_segmented(cv, t, "foc_min", (104, py + 11, 180, 28),
                              [(f"{m}分", m) for m in (15, 25, 45, 60)], app.focus_minutes, "set_focus_min")
        cv.text("提示音", 322, py + 11, 56, 28, f_row, argb(t.text_secondary), align=0, valign=1)
        snd_rect = (398, py + 14, 38, 22)
        self._add_hit("foc:sound", snd_rect, "toggle_cfg", "clock_sound")
        cv.draw_toggle(snd_rect[0], snd_rect[1], app.clock_sound, t, hovered=(self.hover_id == "foc:sound"),
                       focused=(self.focus_id == "foc:sound"))

        cv.text("休息时长", 34, py + 45, 68, 28, f_row, argb(t.text_secondary), align=0, valign=1)
        self._paint_segmented(cv, t, "brk_min", (104, py + 45, 180, 28),
                              [(f"{m}分", m) for m in (5, 10, 15)], app.break_minutes, "set_break_min")

    # ------------------------------------------------------------------
    # Tab 3: Settings (Scrollable Grouped Cards, Instant Apply)
    # ------------------------------------------------------------------
    def _paint_settings(self, cv: Canvas, t: Theme):
        app = self.app
        scroll = self.scroll["settings"]
        base_y = float(self.CONTENT_Y) + 2 - scroll
        y = base_y

        f_sec = self.fonts.font(UI_FONTS, 12.0, bold=True)
        f_lbl = self.fonts.font(UI_FONTS, 12.5, bold=False)
        f_sub = self.fonts.font(UI_FONTS, 11.0, bold=False)

        def section(title: str, height: float) -> float:
            nonlocal y
            cv.text(title, 26, y, 300, 20, f_sec, argb(t.accent), align=0, valign=1)
            y += 24
            card_top = y
            cv.card(20, card_top, self.W - 40, height, 12, argb(t.surface), argb(t.border))
            y += height + 14
            return card_top

        def seg_row(cy: float, label: str, key: str, opts, current, action: str, divider: bool = True):
            cv.text(label, 34, cy + 8, 92, 28, f_lbl, argb(t.text), align=0, valign=1)
            self._paint_segmented(cv, t, key, (130, cy + 8, self.W - 164, 28), opts, current, action)
            if divider:
                cv.line(34, cy + 44, self.W - 34, cy + 44, argb(t.border, 150), 1.0, round_cap=False)

        def toggle_row(cy: float, label: str, desc: str, cfg_key: str, divider: bool = True):
            cv.text(label, 34, cy + 6, 300, 20, f_lbl, argb(t.text), align=0, valign=1)
            cv.text(desc, 34, cy + 25, 320, 16, f_sub, argb(t.text_muted), align=0, valign=1)
            hid = f"tgl:{cfg_key}"
            trect = (self.W - 72.0, cy + 12.0, 38.0, 22.0)
            self._add_hit(hid, trect, "toggle_cfg", cfg_key)
            cv.draw_toggle(trect[0], trect[1], bool(getattr(app, cfg_key)), t,
                           hovered=(self.hover_id == hid), focused=(self.focus_id == hid))
            if divider:
                cv.line(34, cy + 46, self.W - 34, cy + 46, argb(t.border, 150), 1.0, round_cap=False)

        # Card 1: 外观与窗口 (3 seg + 3 toggles = 3*44 + 3*46 = 270)
        c1 = section("外观与窗口", 272)
        seg_row(c1, "界面主题", "theme", [("浅色", "light"), ("深色", "dark")], app.theme_name, "set_theme")
        seg_row(c1 + 44, "人物大小", "scale",
                [(f"{int(v*100)}%", v) for v in (0.5, 0.75, 1.0, 1.25, 1.5)],
                app.scale if app.scale in (0.5, 0.75, 1.0, 1.25, 1.5) else 0.5, "set_scale")
        seg_row(c1 + 88, "透明度", "opacity",
                [(f"{int(v*100)}%", v) for v in (1.0, 0.8, 0.6, 0.4)], app.opacity, "set_opacity")
        toggle_row(c1 + 132, "始终置顶", "让人物和浮层保持在其他窗口上方", "topmost")
        toggle_row(c1 + 178, "减少动态", "关闭自动动画与弹入动效，仅保留计时与气泡", "reduce_motion")
        toggle_row(c1 + 224, "窗口顶部栖息", "拖到应用窗口顶边松手后可坐到窗口上", "window_perch", divider=False)

        # Card 2: 陪伴与互动 (2 seg + 5 toggles = 2*44 + 5*46 = 318)
        c2 = section("陪伴与互动", 320)
        seg_row(c2, "陪伴节奏", "scene", [("安静", "quiet"), ("日常", "daily"), ("活泼", "lively")],
                app.scene_mode, "set_scene")
        cur_chat = (app.idle_chat, app.chat_interval) if app.idle_chat else (False, 75)
        seg_row(c2 + 44, "闲聊频率", "chat", list(CHAT_OPTIONS), cur_chat, "set_chat")
        toggle_row(c2 + 88, "自动散步", "空闲时在桌面轻轻走动一小段", "auto_move")
        toggle_row(c2 + 134, "随机小动作", "偶尔扶眼镜、喝热茶或招手打招呼", "auto_random")
        toggle_row(c2 + 180, "闲置打盹", "长时间无操作时坐下打个盹", "auto_sleep")
        toggle_row(c2 + 226, "边缘探头", "拖到屏幕左右边缘收起并侧身探头", "edge_peek")
        toggle_row(c2 + 272, "鼠标靠近回应", "指针停留在人物附近时轻柔注视回应", "mouse_react", divider=False)

        # Card 3: 提醒、勿扰与系统 (1 seg + 6 toggles = 44 + 6*46 = 320)
        c3 = section("提醒、勿扰与系统", 322)
        seg_row(c3, "健康提醒", "wellness", [("关闭", 0), ("30分", 30), ("45分", 45), ("60分", 60)],
                app.wellness_minutes, "set_wellness")
        toggle_row(c3 + 44, "全屏自动勿扰", "检测到游戏或全屏演示时自动安静", "fullscreen_dnd")
        toggle_row(c3 + 90, "勿扰隐藏浮层并静音", "勿扰期间隐藏倒计时并静音提示音", "dnd_quiet")
        toggle_row(c3 + 136, "老板键 Ctrl+Alt+P", "全局快捷键一键快速隐藏/恢复桌宠与面板", "boss_hotkey")
        toggle_row(c3 + 182, "开机自动启动", "随当前 Windows 账户登录自动启动", "auto_start")
        toggle_row(c3 + 228, "锁定位置", "禁止拖动移动，但仍支持点击互动", "position_locked")
        toggle_row(c3 + 274, "鼠标穿透", "点击穿透桌宠窗口（可通过托盘或此处恢复）", "mouse_passthrough", divider=False)

        # Card 4: 快捷恢复
        c4 = section("防误触与重置", 54)
        bw = (self.W - 40 - 24 - 18) / 4.0
        for i, (lbl, act, var) in enumerate((
            ("恢复交互", "recover_all", "secondary"),
            ("临时 15 秒", "recover_temp", "secondary"),
            ("找回人物", "find_pet", "secondary"),
            ("恢复默认", "reset_defaults", "danger"),
        )):
            self._paint_button(cv, t, f"rec:{act}", (32 + i * (bw + 6), c4 + 11, bw, 32),
                               lbl, act, variant=var, font_size=11.5, r=8)

        total_h = (y - base_y) + 8
        self.max_scroll = max(0.0, total_h - self.CONTENT_H)
        self.scroll["settings"] = max(0.0, min(self.scroll["settings"], self.max_scroll))

    # ------------------------------------------------------------------
    # Tab 4: About, Portability & Data Backup
    # ------------------------------------------------------------------
    def _paint_data(self, cv: Canvas, t: Theme):
        self.max_scroll = 0.0
        self.scroll["data"] = 0.0
        y = float(self.CONTENT_Y) + 2

        f_title = self.fonts.font(UI_FONTS, 15.0, bold=True)
        f_sec = self.fonts.font(UI_FONTS, 12.5, bold=True)
        f_body = self.fonts.font(UI_FONTS, 12.0, bold=False)
        f_mono = self.fonts.font(MONO_FONTS, 11.0, bold=False)
        f_badge = self.fonts.font(UI_FONTS, 11.0, bold=True)

        # Identity Card
        cv.card(20, y, self.W - 40, 82, 13, argb(t.surface), argb(t.border), t.shadow_rgb, 12 if not t.is_dark else 26)
        cv.draw_icon("pet_mark", 52, y + 41, 32, argb(t.accent), 2.0, inner_color=argb(t.on_accent))
        cv.text(f"PixelPet v{VERSION}", 82, y + 16, 220, 24, f_title, argb(t.text), align=0, valign=1)
        cv.text("轻量原生 Windows 桌宠 · 纯 Python 标准库 + GDI+", 82, y + 42, self.W - 110, 22,
                f_body, argb(t.text_secondary), align=0, valign=1)

        # Portable Mode & Data Dir Card (generous room for 2-line tip above action buttons)
        py = y + 94
        cv.card(20, py, self.W - 40, 168, 13, argb(t.surface), argb(t.border))
        cv.text("运行模式与数据存储", 34, py + 14, 200, 22, f_sec, argb(t.text), align=0, valign=1)
        mode_lbl = "便携模式" if paths.IS_PORTABLE else "标准模式"
        cv.fill_round_rect(self.W - 110, py + 14, 74, 22, 11, argb(t.accent_soft))
        cv.text(mode_lbl, self.W - 110, py + 14, 74, 22, f_badge, argb(t.accent), align=1, valign=1, ellipsis=False)

        cv.fill_round_rect(34, py + 44, self.W - 68, 30, 8, argb(t.surface_subtle))
        cv.text(str(paths.DATA_DIR), 44, py + 44, self.W - 88, 30, f_mono, argb(t.text_secondary), align=0, valign=1, ellipsis=True)

        cv.text("便携提示：在 exe 同级目录新建 data 文件夹或 portable.txt，即可随身带走全部配置、待办与统计。",
                34, py + 82, self.W - 68, 36, f_body, argb(t.text_muted), align=0, valign=0, ellipsis=False, wrap=True)
        self._paint_button(cv, t, "data:open_dir", (34, py + 124, 130, 32), "打开数据目录", "data_open_dir",
                           variant="secondary", icon="folder", font_size=11.5, r=8)
        self._paint_button(cv, t, "data:backup", (172, py + 124, 130, 32), "备份个人数据", "data_backup",
                           variant="primary", font_size=11.5, r=8)

        # Manual Update Card
        uy = py + 180
        cv.card(20, uy, self.W - 40, 126, 13, argb(t.surface), argb(t.border))
        cv.text("版本检查（手动）", 34, uy + 14, 220, 22, f_sec, argb(t.text), align=0, valign=1)
        cv.text(self.update_status, 34, uy + 42, self.W - 68, 34, f_body, argb(t.text_secondary),
                align=0, valign=0, ellipsis=False, wrap=True)
        self._paint_button(cv, t, "data:check_upd", (34, uy + 82, 130, 32),
                           "检查中…" if self.update_checking else "检查更新", "data_check_update",
                           variant="secondary", icon="refresh", font_size=11.5, r=8)
        self._paint_button(cv, t, "data:releases", (172, uy + 82, 146, 32), "打开 GitHub 发布页", "data_open_releases",
                           variant="secondary", font_size=11.5, r=8)

    def _paint_scrollbar(self, cv: Canvas, t: Theme):
        if self.max_scroll <= 1.0:
            return
        # Subtle viewport boundary separator above footer when scrollable
        cv.line(20, self.CONTENT_Y + self.CONTENT_H, self.W - 20, self.CONTENT_Y + self.CONTENT_H,
                argb(t.border, 150), 1.0, round_cap=False)
        cur = self.scroll.get(self.tab, 0.0)
        track_top = self.CONTENT_Y + 6.0
        track_h = self.CONTENT_H - 12.0
        ratio = self.CONTENT_H / (self.CONTENT_H + self.max_scroll)
        thumb_h = max(32.0, track_h * ratio)
        thumb_y = track_top + (track_h - thumb_h) * (cur / self.max_scroll)
        cv.fill_round_rect(self.W - 9.0, thumb_y, 4.0, thumb_h, 2.0, argb(t.border_strong, 175))

    def _paint_footer(self, cv: Canvas, t: Theme):
        f_hint = self.fonts.font(UI_FONTS, 11.0, bold=False)
        now = time.monotonic()
        if self.toast_text and now < self.toast_until:
            cv.fill_round_rect(20, self.FOOTER_Y, self.W - 40, 22, 7, argb(t.accent_soft))
            cv.text(self.toast_text, 30, self.FOOTER_Y, self.W - 60, 22, f_hint, argb(t.accent), align=1, valign=1)
        else:
            self.toast_text = ""
            hint = "中键桌宠唤出快捷胶囊 · Esc 收起面板 · 更改即时生效"
            cv.text(hint, 20, self.FOOTER_Y, self.W - 40, 22, f_hint, argb(t.text_muted), align=1, valign=1)

    # ------------------------------------------------------------------
    # Action Dispatching
    # ------------------------------------------------------------------
    def _activate(self, hit: Hit):
        app = self.app
        act, val = hit.action, hit.payload
        if act == "close":
            self.hide()
            return
        if act == "toggle_theme":
            app.set_theme("light" if app.theme_name == "dark" else "dark")
            self.toast("已切换深色主题" if app.theme_name == "dark" else "已切换浅色主题")
            return
        if act == "switch_tab":
            if self.tab != val:
                self._cancel_edit(repaint=False)
                self.tab = val
                self.focus_id = None
                self.confirm_clear_stats = False
                self._position_edit()
                if self.tab == "todo" and self.edit_hwnd:
                    w.user.SetFocus(self.edit_hwnd)
                self.invalidate()
            return
        # Todo actions
        if act == "todo_submit":
            self._submit_todo_input()
            return
        if act == "todo_cancel":
            self._cancel_edit()
            self.toast("已取消编辑")
            return
        if act == "todo_filter":
            self.todo_filter = val
            self.scroll["todo"] = 0.0
            self.invalidate()
            return
        if act == "todo_toggle":
            note = app.notes.get(val)
            if not note:
                return
            if not note["done"]:
                if app.complete_note_by_id(val):
                    self.toast("已完成！继续保持好节奏")
            elif app.notes.reopen_by_id(val):
                self.toast("已重新打开待办")
            self.invalidate()
            return
        if act == "todo_select":
            self.selected_todo_id = val
            self.invalidate()
            return
        if act == "todo_pin":
            ok, pinned = app.notes.toggle_pin_by_id(val)
            if ok:
                self.toast("已置顶待办" if pinned else "已取消置顶")
            return
        if act == "todo_edit":
            note = app.notes.get(val)
            if note:
                self.editing_id = val
                self._set_edit_text(note["text"])
                self._position_edit()
                if self.edit_hwnd:
                    w.user.SetFocus(self.edit_hwnd)
                    w.user.SendMessageW(self.edit_hwnd, 0xB1, 0, -1)  # EM_SETSEL all
                self.toast("编辑模式：回车保存，Esc 取消")
            return
        if act == "todo_focus":
            note = app.notes.get(val)
            if note and not note["done"]:
                app.focus_note(val)
                self.toast(f"开始专注：{note['text']}")
            return
        if act == "todo_delete":
            if self.editing_id == val:
                self._cancel_edit(repaint=False)
            if app.notes.remove_by_id(val):
                if app.overlay:
                    app.overlay.update(force=True)
                self.toast("已删除待办")
            return
        if act == "todo_clear_done":
            removed = app.notes.clear_done()
            self.toast(f"已清理 {removed} 条已完成待办" if removed else "没有已完成待办")
            return
        # Focus actions
        if act == "focus_start":
            app.begin_focus()
            self.invalidate()
            return
        if act == "focus_quick5":
            app.begin_focus(minutes=5)
            self.invalidate()
            return
        if act == "focus_pause":
            app.toggle_pause_focus()
            self.invalidate()
            return
        if act == "focus_stop":
            app.stop_focus()
            self.invalidate()
            return
        if act == "focus_clear_stats":
            if not self.confirm_clear_stats:
                self.confirm_clear_stats = True
                self.toast("再次点击“确认清空?”以清除全部统计")
            else:
                self.confirm_clear_stats = False
                app.stats.clear()
                self.toast("已清空本地专注统计")
            return
        if act == "set_focus_min":
            app.apply_settings({"focus_minutes": val}, silent=True)
            self.toast(f"默认专注时长已设为 {val} 分钟")
            return
        if act == "set_break_min":
            app.apply_settings({"break_minutes": val}, silent=True)
            self.toast(f"默认休息时长已设为 {val} 分钟")
            return
        # Settings actions (instant apply)
        if act == "set_theme":
            app.set_theme(val)
            self.toast("已切换深色主题" if val == "dark" else "已切换浅色主题")
            return
        if act == "set_scale":
            app.apply_settings({"scale": val}, silent=True)
            self.toast(f"人物大小：{int(val * 100)}%")
            return
        if act == "set_opacity":
            app.apply_settings({"opacity": val}, silent=True)
            self.toast(f"透明度：{int(val * 100)}%")
            return
        if act == "set_scene":
            app.set_scene_mode(val, silent=True)
            self.toast("陪伴节奏已更新")
            return
        if act == "set_chat":
            on, secs = val
            app.apply_settings({"idle_chat": on, "chat_interval": secs}, silent=True)
            self.toast("闲聊频率已更新")
            return
        if act == "set_wellness":
            app.apply_settings({"wellness_minutes": val}, silent=True)
            self.toast("健康提醒已关闭" if val == 0 else f"已设为每 {val} 分钟提醒")
            return
        if act == "toggle_cfg":
            cur = bool(getattr(app, val))
            ok = app.apply_settings({val: not cur}, silent=True)
            self.toast("设置已生效" if ok else "无法应用该项（请检查托盘状态）")
            return
        if act == "recover_all":
            app.recover_interaction(temporary=False)
            self.toast("已恢复拖动与点击交互")
            return
        if act == "recover_temp":
            app.recover_interaction(temporary=True)
            self.toast("已开启 15 秒临时交互")
            return
        if act == "find_pet":
            app.find_pet()
            self.toast("已将人物找回到主屏幕")
            return
        if act == "reset_defaults":
            keep_pos = {"x": app.x, "y": app.y}
            app.apply_settings({**DEFAULTS, **keep_pos}, silent=True)
            self.toast("已恢复默认设置")
            return
        # Data actions
        if act == "data_open_dir":
            paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
            os.startfile(str(paths.DATA_DIR))
            self.toast("已打开数据目录")
            return
        if act == "data_backup":
            target, count = backup_private_data(paths.DATA_DIR)
            self.toast(f"已备份 {count} 个文件到 {target.name}")
            return
        if act == "data_check_update":
            self._start_update_check()
            return
        if act == "data_open_releases":
            os.startfile(self.release_url)
            self.toast("已在浏览器打开发布页")

    def _start_update_check(self, opener=None):
        if self.update_checking:
            return
        self.update_checking = True
        self.update_status = "正在连接 GitHub Releases…"
        self.invalidate()
        hwnd = self.hwnd

        def worker():
            try:
                res = fetch_latest() if opener is None else fetch_latest(opener=opener)
            except Exception as err:
                res = err
            self._pending_update = res
            if hwnd and w.user.IsWindow(hwnd):
                w.user.PostMessageW(hwnd, UPDATE_MSG, 0, 0)

        threading.Thread(target=worker, daemon=True).start()

    def _advance_focus(self, delta: int):
        items = [h for h in self.hits if h.focusable]
        if not items:
            return
        ids = [h.id for h in items]
        if self.focus_id in ids:
            idx = (ids.index(self.focus_id) + delta) % len(ids)
        else:
            idx = 0 if delta > 0 else len(ids) - 1
        self.focus_id = ids[idx]
        self.invalidate()

    def _hit_at(self, px: int, py: int) -> Hit | None:
        lx, ly = px / max(1.0, self.scale), py / max(1.0, self.scale)
        for hit in reversed(self.hits):
            if _in_rect(lx, ly, hit.rect):
                return hit
        return None

    # ------------------------------------------------------------------
    # Win32 Window Procedure
    # ------------------------------------------------------------------
    def _dispatch(self, hwnd, message, wp, lp):
        try:
            if message == 0x0014:  # WM_ERASEBKGND (double-buffered paint handles everything)
                return 1
            if message == 0x000F:  # WM_PAINT
                ps = w.PAINTSTRUCT()
                hdc = w.user.BeginPaint(hwnd, C.byref(ps))
                try:
                    surf = self.render_surface()
                    if self._surface:
                        self._surface.close()
                    self._surface = surf
                    surf.blit(hdc, 0, 0)
                finally:
                    w.user.EndPaint(hwnd, C.byref(ps))
                return 0
            if message == 0x0133:  # WM_CTLCOLOREDIT
                hdc = w.W.HDC(wp)
                t = self.theme
                w.gdi.SetTextColor(hdc, colorref(t.text))
                w.gdi.SetBkColor(hdc, colorref(t.surface))
                return self.edit_brush or 0
            if message == 0x0020 and (lp & 0xFFFF) == 1:  # WM_SETCURSOR in client area
                hit = next((h for h in self.hits if h.id == self.hover_id), None)
                w.user.SetCursor(self._cursor_hand if (hit and hit.cursor == "hand") else self._cursor_arrow)
                return 1
            if message == 0x0200:  # WM_MOUSEMOVE
                if not self.tracking:
                    tme = w.TRACKMOUSEEVENT(cbSize=C.sizeof(w.TRACKMOUSEEVENT), dwFlags=2, hwndTrack=hwnd, dwHoverTime=0)
                    w.user.TrackMouseEvent(C.byref(tme))
                    self.tracking = True
                hit = self._hit_at(C.c_short(lp & 0xFFFF).value, C.c_short((lp >> 16) & 0xFFFF).value)
                new_id = hit.id if hit else None
                w.user.SetCursor(self._cursor_hand if (hit and hit.cursor == "hand") else self._cursor_arrow)
                if new_id != self.hover_id:
                    self.hover_id = new_id
                    self.invalidate()
                return 0
            if message == 0x02A3:  # WM_MOUSELEAVE
                self.tracking = False
                if self.hover_id is not None or self.pressed_id is not None:
                    self.hover_id = self.pressed_id = None
                    self.invalidate()
                return 0
            if message == 0x0201:  # WM_LBUTTONDOWN
                px, py = C.c_short(lp & 0xFFFF).value, C.c_short((lp >> 16) & 0xFFFF).value
                hit = self._hit_at(px, py)
                if hit:
                    self.pressed_id = hit.id
                    self.focus_id = hit.id if hit.focusable else None
                    w.user.SetFocus(hwnd)
                    self.invalidate()
                elif py / max(1.0, self.scale) <= self.HEADER_H:
                    # Smooth native drag of borderless header bar
                    w.user.ReleaseCapture()
                    w.user.SendMessageW(hwnd, 0x00A1, 2, 0)  # WM_NCLBUTTONDOWN, HTCAPTION
                return 0
            if message == 0x0202:  # WM_LBUTTONUP
                px, py = C.c_short(lp & 0xFFFF).value, C.c_short((lp >> 16) & 0xFFFF).value
                hit = self._hit_at(px, py)
                was = self.pressed_id
                self.pressed_id = None
                if hit and hit.id == was:
                    self._activate(hit)
                else:
                    self.invalidate()
                return 0
            if message == 0x0203:  # WM_LBUTTONDBLCLK -> double-click todo row toggles done
                px, py = C.c_short(lp & 0xFFFF).value, C.c_short((lp >> 16) & 0xFFFF).value
                hit = self._hit_at(px, py)
                if hit and hit.action == "todo_select":
                    self._activate(Hit(hit.id, hit.rect, "todo_toggle", hit.payload))
                return 0
            if message == 0x020A:  # WM_MOUSEWHEEL
                delta = C.c_short((wp >> 16) & 0xFFFF).value
                if self.max_scroll > 0:
                    step = -delta / 120.0 * 44.0
                    self.scroll[self.tab] = max(0.0, min(self.max_scroll, self.scroll[self.tab] + step))
                    self.invalidate()
                return 0
            if message == 0x0100:  # WM_KEYDOWN
                if wp == 0x1B:  # Esc
                    self.hide()
                    return 0
                if wp == 0x09:  # Tab
                    shift = bool(w.user.GetAsyncKeyState(0x10) & 0x8000)
                    self._advance_focus(-1 if shift else 1)
                    return 0
                if wp in (0x0D, 0x20) and self.focus_id:  # Enter / Space
                    hit = next((h for h in self.hits if h.id == self.focus_id), None)
                    if hit:
                        self._activate(hit)
                    return 0
                if 0x31 <= wp <= 0x34 and (w.user.GetAsyncKeyState(0x11) & 0x8000):  # Ctrl+1..4 tabs
                    self._activate(Hit("kbd", (0, 0, 0, 0), "switch_tab", TABS[wp - 0x31][0]))
                    return 0
            if message == 0x0113:  # WM_TIMER
                if wp == TOAST_TIMER:
                    w.user.KillTimer(hwnd, TOAST_TIMER)
                    self.invalidate()
                elif wp == TICK_TIMER and self.visible and self.tab == "focus" and self.app.session.active:
                    self.invalidate()
                return 0
            if message == UPDATE_MSG:
                self.update_checking = False
                res = getattr(self, "_pending_update", None)
                if isinstance(res, dict) and res.get("url"):
                    self.release_url = res["url"]
                self.update_status = describe_short(VERSION, res)
                self.toast("版本检查完成")
                return 0
            if message == 0x02E0 and lp:  # WM_DPICHANGED
                rect = C.cast(lp, C.POINTER(w.W.RECT)).contents
                self.scale = self._compute_scale(w.work_area(rect.left, rect.top), wp & 0xFFFF)
                self._sync_edit_style()
                self._relayout_window(x=rect.left, y=rect.top)
                self._position_edit()
                self.invalidate()
                return 0
            if message == 0x0010:  # WM_CLOSE -> hide instead of destroy
                self.hide()
                return 0
            if message == 0x0002:  # WM_DESTROY
                w.user.KillTimer(hwnd, TOAST_TIMER)
                w.user.KillTimer(hwnd, TICK_TIMER)
                self.hwnd = self.edit_hwnd = None
        except Exception:
            log.exception("Hub event failed")
        return w.user.DefWindowProcW(hwnd, message, wp, lp)

    def close(self):
        if self.hwnd and w.user.IsWindow(self.hwnd):
            w.user.DestroyWindow(self.hwnd)
        self.hwnd = self.edit_hwnd = None
        if self._surface:
            self._surface.close()
            self._surface = None
        if self.edit_font:
            w.gdi.DeleteObject(self.edit_font)
            self.edit_font = None
        if self.edit_brush:
            w.gdi.DeleteObject(self.edit_brush)
            self.edit_brush = None
        self.fonts.close()
        w.user.UnregisterClassW(self.CLASS, self.app.class_instance)
