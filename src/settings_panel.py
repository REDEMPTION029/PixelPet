"""Native settings, draft previews and action explanations; no GUI dependencies."""
import ctypes as C
import logging
import time
from . import native_api as n
from .animation_timing import AnimationTiming, INTERVAL_CHOICES, FREQUENCIES, DEFAULT_INTERVALS
from .native_model import validate_config, Player, SurfaceCache
from .scene import PRESETS, MODE_LABELS
from .action_catalog import catalog_entries

CHAT_MODES = (
    ('关闭', False, 75),
    ('偶尔（150 秒）', True, 150),
    ('适中（75 秒）', True, 75),
    ('频繁（45 秒）', True, 45),
)


class DialogBase:
    """Shared Win32 native dialog plumbing with DPI-aware scaling and keyboard routing."""
    CLASS = 'PixelPetDialogV1'
    FONT_FACE = 'Microsoft YaHei UI'
    DESIGN_W, DESIGN_H = 396, 448

    def __init__(self, app):
        self.app, self.hwnd = app, None
        self.controls, self.rects, self.roles, self.groups = {}, {}, {}, {}
        self.factor = 1
        self.font = self.heading_font = self.section_font = self.preview_font = None
        self.preview_brush = n.checked(n.gdi.CreateSolidBrush(0x00ECF1EA))
        self.callback = n.WNDPROC(self.dispatch)
        self.definition = n.WNDCLASS(
            style=3,
            lpfnWndProc=self.callback,
            hInstance=app.class_instance,
            hIcon=app.icon_big,
            hCursor=n.user.LoadCursorW(None, C.c_void_p(32512)),
            hbrBackground=n.W.HBRUSH(16),
            lpszClassName=self.CLASS,
        )
        n.checked(n.user.RegisterClassW(C.byref(self.definition)))

    @property
    def visible(self):
        return any(p.hwnd and n.user.IsWindowVisible(p.hwnd) for p in self.dialogs())

    def dialogs(self):
        preview = getattr(self, 'preview_panel', None)
        return ([preview] if preview else []) + [self]

    def handle_dialog_message(self, message):
        for panel in self.dialogs():
            if panel.hwnd and n.user.IsWindowVisible(panel.hwnd) and (
                message.hWnd == panel.hwnd or n.user.IsChild(panel.hwnd, message.hWnd)
            ):
                # Multiline read-only EDITs return DLGC_WANTALLKEYS and trap Tab; advance focus cleanly.
                if message.message == 0x100 and message.wParam == 9 and n.user.GetWindowLongPtrW(message.hWnd, -16) & 0x800:
                    cls = C.create_unicode_buffer(32)
                    n.user.GetClassNameW(message.hWnd, cls, len(cls))
                    if cls.value.lower() == 'edit':
                        nxt = n.user.GetNextDlgTabItem(panel.hwnd, message.hWnd, bool(n.user.GetAsyncKeyState(0x10) & 0x8000))
                        if nxt:
                            n.user.SetFocus(nxt)
                            return True
                return bool(n.user.IsDialogMessageW(panel.hwnd, C.byref(message)))
        return False

    def control(self, cls, text, style, x, y, w, h, identifier, page=None, role=None):
        self.rects[identifier] = (x, y, w, h)
        if page:
            self.groups[identifier] = page
        if role:
            self.roles[identifier] = role
        handle = n.checked(n.user.CreateWindowExW(
            0, cls, text, 0x50000000 | style,
            *[round(v * self.factor) for v in (x, y, w, h)],
            self.hwnd, n.W.HMENU(identifier), self.app.class_instance, None,
        ))
        n.user.SendMessageW(handle, 0x30, self.font_for(identifier) or self.app.ui_font, 1)
        self.controls[identifier] = handle
        return handle

    def font_for(self, identifier):
        role = self.roles.get(identifier)
        if identifier == 1 or role == 'heading':
            return self.heading_font
        if role == 'section':
            return self.section_font
        if role == 'preview':
            return self.preview_font
        return self.font

    def layout(self, area, dpi, x=None, y=None):
        left, top, right, bottom = area
        dw, dh = self.DESIGN_W, self.DESIGN_H
        frame = n.W.RECT(0, 0, dw, dh)
        frame_dpi = (n.user.GetDpiForWindow(self.hwnd) if self.hwnd else dpi) or dpi
        n.checked(n.user.AdjustWindowRectExForDpi(C.byref(frame), 0x80C80000, False, 0, frame_dpi))
        fw, fh = frame.right - frame.left - dw, frame.bottom - frame.top - dh
        factor = min(2, max(1, dpi / 96), (right - left - 16 - fw) / dw, (bottom - top - 16 - fh) / dh)
        if not self.font or abs(factor - self.factor) > .001:
            previous = (self.font, self.heading_font, self.section_font, self.preview_font)
            self.factor = factor
            self.font = n.checked(n.gdi.CreateFontW(-round(16 * factor), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, self.FONT_FACE))
            self.heading_font = n.checked(n.gdi.CreateFontW(-round(18 * factor), 0, 0, 0, 600, 0, 0, 0, 1, 0, 0, 5, 0, self.FONT_FACE))
            self.section_font = n.checked(n.gdi.CreateFontW(-round(13 * factor), 0, 0, 0, 600, 0, 0, 0, 1, 0, 0, 5, 0, self.FONT_FACE))
            self.preview_font = n.checked(n.gdi.CreateFontW(-round(14 * factor), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, self.FONT_FACE))
            for i, handle in self.controls.items():
                n.user.SendMessageW(handle, 0x30, self.font_for(i), 1)
                n.user.SetWindowPos(handle, None, *[round(v * factor) for v in self.rects[i]], 0x14)
            for font in previous:
                if font:
                    n.gdi.DeleteObject(font)
        if self.hwnd:
            w, h = round(dw * factor) + fw, round(dh * factor) + fh
            x = (left + right - w) // 2 if x is None else max(left, min(x, right - w))
            y = (top + bottom - h) // 2 if y is None else max(top, min(y, bottom - h))
            n.user.SetWindowPos(self.hwnd, None, x, y, w, h, 0x14)

    def create(self, title):
        area = n.work_area(self.app.x, self.app.y)
        self.layout(area, self.app.dpi)
        if self.hwnd:
            return False
        self.hwnd = n.checked(n.user.CreateWindowExW(
            0, self.CLASS, title, 0x86C80000,
            area[0] + 20, area[1] + 20, 410, 540,
            self.app.hwnd, None, self.app.class_instance, None,
        ))
        return True

    def repaint(self):
        if self.hwnd and n.user.IsWindow(self.hwnd):
            n.user.RedrawWindow(self.hwnd, None, None, 0x0185)

    def reveal(self, focus=201):
        self.layout(n.work_area(self.app.x, self.app.y), self.app.dpi)
        n.user.ShowWindow(self.hwnd, 5)
        n.user.SetForegroundWindow(self.hwnd)
        if focus in self.controls:
            n.user.SetFocus(self.controls[focus])
        n.user.SendMessageW(self.hwnd, 0x127, (3 << 16) | 2, 0)
        self.repaint()

    def fill_combo(self, identifier, values, x, y, w=225, page=None):
        box = self.control('COMBOBOX', '', 0x00210003, x, y, w, 230, identifier, page)
        for value in values:
            text = C.c_wchar_p(value)
            n.user.SendMessageW(box, 0x143, 0, C.cast(text, C.c_void_p).value)

    def hide(self):
        for panel in self.dialogs():
            if hasattr(panel, 'stop_preview'):
                panel.stop_preview()
            if panel.hwnd:
                n.user.ShowWindow(panel.hwnd, 0)

    def dispatch(self, hwnd, message, wp, lp):
        try:
            if message in (0x138, 0x135):
                hdc = n.W.HDC(wp)
                n.gdi.SetBkMode(hdc, 2)
                if message == 0x138 and lp:
                    cid = n.user.GetDlgCtrlID(n.W.HWND(lp))
                    role = self.roles.get(cid, 'heading' if cid == 1 else ('preview' if cid == 3 else None))
                    if role == 'preview' and self.preview_brush:
                        n.gdi.SetTextColor(hdc, 0x0045542B)
                        n.gdi.SetBkColor(hdc, 0x00ECF1EA)
                        return self.preview_brush
                    if role == 'section':
                        n.gdi.SetTextColor(hdc, 0x00576B39)
                    elif role == 'heading':
                        n.gdi.SetTextColor(hdc, 0x00333B1F)
                    elif role == 'muted':
                        n.gdi.SetTextColor(hdc, 0x00666C5C)
                n.gdi.SetBkColor(hdc, n.user.GetSysColor(15))
                return n.user.GetSysColorBrush(15) or 0
            if message == 0x400:
                return 0x534B0000 | 100
            if message == 0x401:
                return 0
            if message == 0x2E0 and lp:
                rect = C.cast(lp, C.POINTER(n.W.RECT)).contents
                self.layout(n.work_area(rect.left, rect.top), wp & 0xffff, rect.left, rect.top)
                return 0
            if message == 0x10:
                self.hide()
                return 0
            if message == 0x111 and (wp & 0xffff) in (101, 2):
                self.hide()
                return 0
            if message == 2:
                self.hwnd = None
        except Exception:
            logging.exception('Dialog event failed')
            if 3 in self.controls:
                n.user.SetWindowTextW(self.controls[3], '操作未完成，请检查输入或查看日志。')
        return n.user.DefWindowProcW(hwnd, message, wp, lp)

    def close(self):
        if self.hwnd and n.user.IsWindow(self.hwnd):
            n.user.DestroyWindow(self.hwnd)
        n.user.UnregisterClassW(self.CLASS, self.app.class_instance)
        for font in (self.font, self.heading_font, self.section_font, self.preview_font):
            if font:
                n.gdi.DeleteObject(font)
        self.font = self.heading_font = self.section_font = self.preview_font = None
        if self.preview_brush:
            n.gdi.DeleteObject(self.preview_brush)
            self.preview_brush = None


class SettingsPanel(DialogBase):
    CLASS = 'PixelPetSettingsV1'
    DESIGN_W, DESIGN_H = 420, 488
    CHECKS = {
        13: 'topmost', 19: 'reduce_motion', 34: 'window_perch', 33: 'auto_start', 35: 'boss_hotkey',
        17: 'position_locked', 18: 'mouse_passthrough',
        10: 'auto_move', 14: 'auto_random', 12: 'auto_sleep', 15: 'edge_peek', 29: 'mouse_react',
        16: 'clock_sound', 24: 'fullscreen_dnd',
    }
    COMBOS = {
        20: ('scale', (.5, .75, 1, 1.25, 1.5, 1.75, 2)),
        31: ('opacity', (1.0, .8, .6, .4)),
        27: ('scene_mode', ('quiet', 'daily', 'lively', 'custom')),
        22: ('focus_minutes', (15, 25, 45, 60)),
        23: ('break_minutes', (5, 10, 15)),
        32: ('wellness_minutes', (0, 30, 45, 60)),
    }
    PAGES = {
        '常规': (20, 31, 13, 19, 34, 33, 35, 17, 18),
        '陪伴': (27, 21, 10, 14, 12, 15, 29),
        '专注': (22, 23, 16, 32, 24, 25),
    }

    def __init__(self, app):
        super().__init__(app)
        self.timing = self.status = self.catalog = None
        self.notes = self.stats = self.packs = self.updater = self.care = None
        self.page = '常规'

    def dialogs(self):
        result = []
        for child in (
            self.timing, self.status, self.catalog, self.notes,
            self.stats, self.packs, self.updater, self.care,
            getattr(self, 'preview_panel', None),
        ):
            if child:
                result.extend(child.dialogs())
        return result + [self]

    @staticmethod
    def _chat_index(draft):
        if not draft.get('idle_chat', True):
            return 0
        interval = draft.get('chat_interval', 75)
        for idx, (_, on, secs) in enumerate(CHAT_MODES):
            if on and secs == interval:
                return idx
        return 2

    def fill(self):
        for i, key in self.CHECKS.items():
            n.user.SendMessageW(self.controls[i], 0xF1, int(self.draft[key]), 0)
        for i, (key, choices) in self.COMBOS.items():
            n.user.SendMessageW(self.controls[i], 0x14E, choices.index(self.draft[key]), 0)
        n.user.SendMessageW(self.controls[21], 0x14E, self._chat_index(self.draft), 0)
        dnd_quiet = bool(self.draft.get('dnd_hide_panel', True) and self.draft.get('dnd_mute_sound', True))
        n.user.SendMessageW(self.controls[25], 0xF1, int(dnd_quiet), 0)

    def read(self):
        for i, key in self.CHECKS.items():
            self.draft[key] = n.user.SendMessageW(self.controls[i], 0xF0, 0, 0) == 1
        for i, (key, choices) in self.COMBOS.items():
            index = n.user.SendMessageW(self.controls[i], 0x147, 0, 0)
            if index not in range(len(choices)):
                raise ValueError('请选择有效的设置值')
            self.draft[key] = choices[index]
        chat_idx = n.user.SendMessageW(self.controls[21], 0x147, 0, 0)
        if chat_idx not in range(len(CHAT_MODES)):
            raise ValueError('请选择有效的闲聊频率')
        _, chat_on, chat_secs = CHAT_MODES[chat_idx]
        self.draft['idle_chat'] = chat_on
        self.draft['chat_interval'] = chat_secs
        dnd_both = n.user.SendMessageW(self.controls[25], 0xF0, 0, 0) == 1
        self.draft['dnd_hide_panel'] = dnd_both
        self.draft['dnd_mute_sound'] = dnd_both
        return self.draft

    def show_page(self, page):
        self.page = page
        for i, group in self.groups.items():
            n.user.ShowWindow(self.controls[i], 5 if group == page else 0)
        for i, label in enumerate(self.PAGES, 201):
            n.user.SendMessageW(self.controls[i], 0xF1, int(label == page), 0)
        n.user.SetWindowTextW(self.controls[3], '安全模式正在临时覆盖大小与动态偏好。' if self.app.safe_mode else '')
        self.repaint()

    def show(self):
        if self.create('PixelPet · 陪伴设置'):
            self.control('STATIC', '陪伴设置', 0, 24, 14, 372, 28, 1, role='heading')
            for i, page in enumerate(self.PAGES, 201):
                self.control('BUTTON', page, 0x10000 | 0x1000 | 3, 24 + (i - 201) * 127, 50, 118, 30, i)

            # 常规：外观、系统与防误触
            self.control('STATIC', '外观与显示', 0, 24, 92, 372, 20, 501, '常规', role='section')
            self.control('STATIC', '人物大小', 0, 24, 122, 72, 24, 50, '常规')
            self.fill_combo(20, [f'{v * 100:g}%' for v in self.COMBOS[20][1]], 100, 118, 96, '常规')
            self.control('STATIC', '透明度', 0, 212, 122, 56, 24, 61, '常规')
            self.fill_combo(31, [f'{int(v * 100)}%' for v in self.COMBOS[31][1]], 276, 118, 120, '常规')
            self.control('BUTTON', '始终置顶', 3 | 0x10000, 24, 152, 176, 26, 13, '常规')
            self.control('BUTTON', '减少动态', 3 | 0x10000, 212, 152, 184, 26, 19, '常规')

            self.control('STATIC', '窗口与系统', 0, 24, 188, 372, 20, 502, '常规', role='section')
            self.control('BUTTON', '窗口顶部栖息', 3 | 0x10000, 24, 214, 176, 26, 34, '常规')
            self.control('BUTTON', '开机自动启动', 3 | 0x10000, 212, 214, 184, 26, 33, '常规')
            self.control('BUTTON', '老板键 Ctrl+Alt+P', 3 | 0x10000, 24, 246, 372, 26, 35, '常规')

            self.control('STATIC', '防误触与找回', 0, 24, 282, 372, 20, 507, '常规', role='section')
            self.control('BUTTON', '锁定位置（仍可互动）', 3 | 0x10000, 24, 308, 176, 26, 17, '常规')
            self.control('BUTTON', '鼠标穿透（托盘可恢复）', 3 | 0x10000, 212, 308, 184, 26, 18, '常规')
            self.control('BUTTON', '恢复交互', 0x10000, 24, 344, 116, 30, 105, '常规')
            self.control('BUTTON', '临时交互 15 秒', 0x10000, 148, 344, 128, 30, 106, '常规')
            self.control('BUTTON', '找回人物', 0x10000, 284, 344, 112, 30, 107, '常规')

            # 陪伴：节奏与互动
            self.control('STATIC', '陪伴节奏', 0, 24, 92, 372, 20, 503, '陪伴', role='section')
            self.control('STATIC', '陪伴节奏', 0, 24, 122, 96, 24, 57, '陪伴')
            self.fill_combo(27, [MODE_LABELS[v] for v in self.COMBOS[27][1]], 128, 118, 268, '陪伴')
            self.control('STATIC', '闲聊频率', 0, 24, 158, 96, 24, 51, '陪伴')
            self.fill_combo(21, [item[0] for item in CHAT_MODES], 128, 154, 268, '陪伴')

            self.control('STATIC', '日常行为与互动', 0, 24, 194, 372, 20, 504, '陪伴', role='section')
            self.control('BUTTON', '自动散步', 3 | 0x10000, 24, 220, 176, 26, 10, '陪伴')
            self.control('BUTTON', '随机小动作', 3 | 0x10000, 212, 220, 184, 26, 14, '陪伴')
            self.control('BUTTON', '闲置打盹', 3 | 0x10000, 24, 252, 176, 26, 12, '陪伴')
            self.control('BUTTON', '边缘探头', 3 | 0x10000, 212, 252, 184, 26, 15, '陪伴')
            self.control('BUTTON', '鼠标靠近回应', 3 | 0x10000, 24, 284, 372, 26, 29, '陪伴')

            self.control('STATIC', '细节微调', 0, 24, 320, 372, 20, 508, '陪伴', role='section')
            self.control('BUTTON', '动画节奏微调…', 0x10000, 24, 346, 176, 30, 102, '陪伴')
            self.control('BUTTON', '动作图鉴…', 0x10000, 212, 346, 184, 30, 113, '陪伴')

            # 专注：计时、健康提醒与勿扰
            self.control('STATIC', '专注计时', 0, 24, 92, 372, 20, 505, '专注', role='section')
            self.control('STATIC', '专注时长', 0, 24, 122, 96, 24, 52, '专注')
            self.fill_combo(22, [f'{v} 分钟' for v in self.COMBOS[22][1]], 128, 118, 268, '专注')
            self.control('STATIC', '休息时长', 0, 24, 158, 96, 24, 53, '专注')
            self.fill_combo(23, [f'{v} 分钟' for v in self.COMBOS[23][1]], 128, 154, 268, '专注')
            self.control('BUTTON', '计时提示音', 3 | 0x10000, 24, 190, 372, 26, 16, '专注')

            self.control('STATIC', '健康与勿扰', 0, 24, 226, 372, 20, 506, '专注', role='section')
            self.control('STATIC', '喝水 / 活动', 0, 24, 256, 96, 24, 62, '专注')
            self.fill_combo(32, ['关闭', '每 30 分钟', '每 45 分钟', '每 60 分钟'], 128, 252, 268, '专注')
            self.control('BUTTON', '全屏自动勿扰', 3 | 0x10000, 24, 288, 372, 26, 24, '专注')
            self.control('BUTTON', '勿扰时隐藏面板并静音', 3 | 0x10000, 24, 318, 372, 26, 25, '专注')
            self.control('BUTTON', '专注回顾…', 0x10000, 24, 352, 176, 30, 108, '专注')

            # 底部统一栏
            self.control('STATIC', '', 0, 24, 394, 372, 32, 3, role='preview')
            self.control('BUTTON', '本页默认', 0x10000, 24, 440, 104, 30, 103)
            self.control('BUTTON', '保存', 0x10001, 224, 440, 80, 30, 100)
            self.control('BUTTON', '取消', 0x10000, 316, 440, 80, 30, 101)
        self.draft = self.app.settings_values()
        self.fill()
        self.show_page(self.page)
        self.reveal()

    def show_status(self):
        if not self.status:
            self.status = StatusPanel(self.app)
        self.status.show()

    def show_catalog(self):
        if not self.catalog:
            self.catalog = ActionCatalogPanel(self.app)
        self.catalog.show()

    def show_notes(self):
        if not self.notes:
            from .todo_panel import TodoPanel
            self.notes = TodoPanel(self.app)
        self.notes.show()

    def show_stats(self):
        if not self.stats:
            from .companion_panels import StatsPanel
            self.stats = StatsPanel(self.app)
        self.stats.show()

    def show_packs(self):
        if not self.packs:
            from .companion_panels import PacksPanel
            self.packs = PacksPanel(self.app)
        self.packs.show()

    def show_updater(self):
        if not self.updater:
            from .companion_panels import UpdatePanel
            self.updater = UpdatePanel(self.app)
        self.updater.show()

    def show_care(self):
        if not self.care:
            from .companion_panels import CarePanel
            self.care = CarePanel(self.app)
        self.care.show()

    def dispatch(self, hwnd, message, wp, lp):
        try:
            if message == 0x111:
                command = wp & 0xffff
                if 201 <= command < 201 + len(self.PAGES):
                    self.show_page(list(self.PAGES)[command - 201])
                    return 0
                if command == 102:
                    if not self.timing:
                        self.timing = TimingSettingsPanel(self.app)
                    self.timing.show()
                    return 0
                if command == 103:
                    self.read()
                    defaults = validate_config({})
                    for i in self.PAGES[self.page]:
                        if i == 21:
                            self.draft['idle_chat'] = defaults['idle_chat']
                            self.draft['chat_interval'] = defaults['chat_interval']
                        elif i == 25:
                            self.draft['dnd_hide_panel'] = defaults['dnd_hide_panel']
                            self.draft['dnd_mute_sound'] = defaults['dnd_mute_sound']
                        else:
                            key = self.CHECKS[i] if i in self.CHECKS else self.COMBOS[i][0]
                            self.draft[key] = defaults[key]
                    self.fill()
                    n.user.SetWindowTextW(self.controls[3], '已载入本页默认，按保存后生效。')
                    return 0
                if command in (105, 106, 107):
                    {
                        105: self.app.recover_interaction,
                        106: lambda: self.app.recover_interaction(True),
                        107: self.app.find_pet,
                    }[command]()
                    for i in (17, 18):
                        n.user.SendMessageW(self.controls[i], 0xF1, int(getattr(self.app, self.CHECKS[i])), 0)
                    msg = '已开启 15 秒临时交互。' if command == 106 else '恢复操作已执行。其余未保存内容仍保留。'
                    n.user.SetWindowTextW(self.controls[3], msg)
                    return 0
                if command == 108:
                    self.show_stats()
                    return 0
                if command == 113:
                    self.show_catalog()
                    return 0
                if command == 100:
                    if self.app.apply_settings(self.read()):
                        self.hide()
                    else:
                        n.user.SetWindowTextW(self.controls[3], '保存未完成，请检查托盘或日志后重试。')
                    return 0
        except Exception:
            logging.exception('Settings window event failed')
            if 3 in self.controls:
                n.user.SetWindowTextW(self.controls[3], '操作未完成，请检查输入或查看日志。')
            return 0
        return super().dispatch(hwnd, message, wp, lp)

    def close(self):
        for child in (
            self.timing, self.status, self.catalog, self.notes,
            self.stats, self.packs, self.updater, self.care,
            getattr(self, 'preview_panel', None),
        ):
            if child:
                child.close()
        super().close()


class TimingSettingsPanel(DialogBase):
    CLASS = 'PixelPetAnimationTimingV1'
    DESIGN_W, DESIGN_H = 408, 496
    FIELDS = {21: 'idle', 22: 'peek', 23: 'random', 24: 'walk', 25: 'sleep'}

    def show(self):
        if self.create('PixelPet · 动画节奏微调'):
            self.control('STATIC', '动画节奏微调 · 草稿预览', 0, 24, 14, 360, 28, 1, role='heading')
            labels = {20: '统一倍率', 21: '待机动作', 22: '贴边探头', 23: '随机动作', 24: '自动散步', 25: '闲置打盹'}
            rates = ['暂停自动动作', '0.25 倍', '0.5 倍', '1 倍', '1.5 倍', '2 倍']
            for i in range(20, 26):
                y = 56 + (i - 20) * 46
                self.control('STATIC', labels[i], 0, 24, y + 2, 100, 24, i + 40)
                self.fill_combo(i, rates if i == 20 else [('单项关闭' if s == 0 else f'基础 {s} 秒') for s in INTERVAL_CHOICES], 128, y, 256)
                if i in self.FIELDS:
                    self.control('STATIC', '', 0, 128, y + 25, 256, 20, i + 60, role='preview')
            self.control('STATIC', '循环延长首帧静止，单次动作不慢放。\n自动事件到点后还需满足当前状态。', 0, 24, 342, 360, 40, 2, role='muted')
            self.control('BUTTON', '预览…', 0x10000, 24, 392, 105, 28, 104)
            self.control('STATIC', '预设与预览仅修改草稿。', 0, 140, 394, 244, 24, 3, role='preview')
            self.control('BUTTON', '本页默认', 0x10000, 24, 440, 125, 30, 103)
            self.control('BUTTON', '保存', 0x10001, 204, 440, 85, 30, 100)
            self.control('BUTTON', '取消', 0x10000, 299, 440, 85, 30, 101)
        self.draft = self.app.settings_values()
        self.fill()
        self.reveal(20)

    def fill(self):
        n.user.SendMessageW(self.controls[20], 0x14E, FREQUENCIES.index(self.draft['animation_frequency']), 0)
        for i, kind in self.FIELDS.items():
            n.user.SendMessageW(self.controls[i], 0x14E, INTERVAL_CHOICES.index(self.draft[f'{kind}_interval']), 0)
        self.update_effective()

    def read(self):
        rate = n.user.SendMessageW(self.controls[20], 0x147, 0, 0)
        if rate not in range(len(FREQUENCIES)):
            raise ValueError('Invalid frequency')
        self.draft['animation_frequency'] = FREQUENCIES[rate]
        for i, kind in self.FIELDS.items():
            index = n.user.SendMessageW(self.controls[i], 0x147, 0, 0)
            if index not in range(len(INTERVAL_CHOICES)):
                raise ValueError('Invalid interval')
            self.draft[f'{kind}_interval'] = INTERVAL_CHOICES[index]
        self.draft['scene_mode'] = next(
            (k for k, v in PRESETS.items() if all(self.draft[key] == value for key, value in v.items())),
            'custom',
        )
        return self.draft

    def update_effective(self):
        cfg = self.read()
        timing = AnimationTiming(cfg)
        for i, kind in self.FIELDS.items():
            meta = self.app.library.meta.get(kind) if kind in ('idle', 'peek') else None
            text = timing.describe(kind, meta).split(' · ')[0]
            n.user.SetWindowTextW(self.controls[i + 60], f'有效周期：{text}')

    def dispatch(self, hwnd, message, wp, lp):
        if message == 0x111:
            command = wp & 0xffff
            try:
                if 20 <= command <= 25 and wp >> 16 == 1:
                    self.update_effective()
                    return 0
                if command == 103:
                    defaults = validate_config({})
                    for key in ('animation_frequency', *[f'{k}_interval' for k in DEFAULT_INTERVALS]):
                        self.draft[key] = defaults[key]
                    self.fill()
                    n.user.SetWindowTextW(self.controls[3], '已载入默认，尚未保存。')
                    return 0
                if command == 104:
                    if not getattr(self, 'preview_panel', None):
                        self.preview_panel = AnimationPreviewPanel(self.app)
                    self.preview_panel.show(self.read())
                    return 0
                if command == 100:
                    if self.app.apply_animation_settings(self.read()):
                        self.hide()
                    else:
                        n.user.SetWindowTextW(self.controls[3], '已应用但保存失败，请重试。')
                    return 0
            except Exception:
                logging.exception('Animation settings event failed')
                n.user.SetWindowTextW(self.controls[3], '操作失败，请检查输入或查看日志。')
                return 0
        return super().dispatch(hwnd, message, wp, lp)


class StatusPanel(DialogBase):
    CLASS = 'PixelPetActionStatusV1'
    DESIGN_W, DESIGN_H = 390, 520

    def refresh(self):
        app = self.app
        today = app.stats.today()
        packs = len(app.library.packs)
        pack_note = f'已启用 {packs} 个动作包' + (f'（{len(app.library.pack_errors)} 个加载失败）' if app.library.pack_errors else '')
        notice_mode = '注视动作包' if app.library.role('notice') else ('内置注视姿态' if 'notice' in app.library.frames else '扶眼镜轻回应')
        focus_note = app.notes.active_focus_note()
        focus_task = f'（当前：{focus_note["text"]}）' if focus_note else ''
        lines = [
            f'当前动作：{app.player.action} · 第 {app.player.index + 1} 帧（来源：{app.library.sources.get(app.player.action, "builtin")}）',
            f'专注状态：{app.session.label}{focus_task} · 今日 {today["focus_seconds"] // 60} 分钟 / {today["completed"]} 轮',
            f'自动场景：{app.scheduler.suspended or "正常检查"}',
            f'行为预设：{MODE_LABELS[app.scene_mode]} / 勿扰：{app.scene.reason or "未启用"}',
            f'鼠标靠近：{"开启 · " + notice_mode if app.mouse_react else "关闭"} / {pack_note}',
            f'锁定：{app.movement_locked} / 穿透偏好：{app.mouse_passthrough} / 待办：{app.notes.open_count} 未完成 / {app.notes.done_count} 已完成',
            '最近记录最多 30 条；被抑制的事件不会积压。',
            '',
            app.scheduler.summary(time.monotonic()),
            '',
            '最近原因（新 → 旧）：',
        ]
        lines += [f'{e["time"]} · {e["kind"]} · {e["reason"]}' for e in reversed(app.scheduler.history)]
        n.user.SetWindowTextW(self.controls[40], '\r\n'.join(lines))

    def show(self):
        if self.create('PixelPet · 动作状态与原因'):
            self.control('STATIC', '动作状态与原因', 0, 24, 16, 350, 28, 1)
            self.control('EDIT', '', 0x10000 | 0x200000 | 0x4 | 0x40 | 0x800 | 0x800000, 24, 60, 350, 388, 40)
            self.control('BUTTON', '刷新', 0x10000, 190, 466, 85, 30, 104)
            self.control('BUTTON', '关闭', 0x10001, 285, 466, 85, 30, 101)
        self.refresh()
        self.reveal(40)

    def dispatch(self, hwnd, message, wp, lp):
        if message == 0x111 and wp & 0xffff == 104:
            self.refresh()
            return 0
        if message == 0x400:
            return 0x534B0000 | 101
        return super().dispatch(hwnd, message, wp, lp)


class AnimationPreviewPanel(DialogBase):
    CLASS = 'PixelPetTimingPreviewV1'
    DESIGN_W, DESIGN_H = 390, 520

    def __init__(self, app):
        super().__init__(app)
        self.sprite = None
        self.player = Player(app.library)
        self.cache = SurfaceCache(n.Surface, byte_budget=4 * 1024 * 1024)
        self.action = 'peek'

    def show(self, cfg):
        self.player = Player(self.app.library)
        self.cache.clear()
        self.timing_config = AnimationTiming(cfg)
        if self.create('PixelPet · 未保存的动画预览'):
            self.control('STATIC', '草稿预览 · 不改变桌宠', 0, 24, 16, 350, 28, 1)
            self.control('STATIC', '原速预览：较长间隔需要等待。', 0, 24, 54, 350, 28, 2)
            self.fill_combo(20, ['贴边探头', '普通待机'], 24, 92, 350)
            self.control('STATIC', '', 0, 24, 389, 350, 62, 3)
            self.control('BUTTON', '从头播放', 0x10000, 24, 466, 125, 30, 104)
            self.control('BUTTON', '关闭', 0x10001, 285, 466, 85, 30, 101)
            self.sprite = n.checked(n.user.CreateWindowExW(
                0x80000 | 0x80 | 0x08000000 | 0x20, 'STATIC', '', 0x80000000,
                0, 0, 256, 256, self.hwnd, None, self.app.class_instance, None,
            ))
        n.user.SendMessageW(self.controls[20], 0x14E, 0, 0)
        self.reveal(20)
        self.restart()
        n.user.SetTimer(self.hwnd, 2, 33, None)

    def restart(self):
        self.action = 'idle' if n.user.SendMessageW(self.controls[20], 0x147, 0, 0) == 1 else 'peek'
        self.player.set_cycle_interval(self.action, self.timing_config.delay(self.action))
        self.player.play(self.action)
        self.previous = time.monotonic()
        n.user.SetWindowTextW(
            self.controls[3],
            self.timing_config.describe(self.action, self.app.library.meta[self.action]) + '\n不模拟窗口移动，只看动作与等待。',
        )
        self.paint()

    def paint(self):
        if not self.sprite:
            return
        point = n.W.POINT(round(66 * self.factor), round(131 * self.factor))
        n.user.ClientToScreen(self.hwnd, C.byref(point))
        scale = min(.5 * self.factor, .8)
        self.cache.get(self.player, scale, False).display(self.sprite, point.x, point.y)
        n.user.ShowWindow(self.sprite, 4)

    def stop_preview(self):
        if self.hwnd:
            n.user.KillTimer(self.hwnd, 2)
        if self.sprite:
            n.user.ShowWindow(self.sprite, 0)
        self.cache.clear()

    def dispatch(self, hwnd, message, wp, lp):
        try:
            if message == 0x113 and wp == 2:
                now = time.monotonic()
                self.player.advance(min(.25, now - self.previous))
                self.previous = now
                self.paint()
                return 0
            if message == 3 and self.sprite:
                self.paint()
            if message == 0x111:
                command = wp & 0xffff
                if command == 104 or (command == 20 and wp >> 16 == 1):
                    self.restart()
                    return 0
            if message == 0x400:
                return 0x534B0000 | 101
        except Exception:
            logging.exception('Animation preview failed')
            self.stop_preview()
        return super().dispatch(hwnd, message, wp, lp)

    def close(self):
        self.stop_preview()
        if self.sprite and n.user.IsWindow(self.sprite):
            n.user.DestroyWindow(self.sprite)
        self.sprite = None
        super().close()


class ActionCatalogPanel(AnimationPreviewPanel):
    CLASS = 'PixelPetActionCatalogV1'

    def show(self):
        self.player = Player(self.app.library)
        self.cache.clear()
        self.entries = catalog_entries(self.app.library)
        self.actions = list(self.entries)
        if self.create('PixelPet · 动作图鉴'):
            self.control('STATIC', '动作图鉴', 0, 24, 16, 350, 28, 1)
            self.fill_combo(20, [self.entries[a]['label'] for a in self.actions], 24, 54, 350)
            self.control('STATIC', '', 0, 24, 94, 350, 72, 2)
            self.control('STATIC', '选择动作查看缩略预览；可在桌面播放一次。', 0, 24, 375, 350, 24, 4)
            self.control('STATIC', '', 0, 24, 405, 350, 48, 3)
            self.control('BUTTON', '桌面播放一次', 0x10001, 24, 466, 150, 30, 104)
            self.control('BUTTON', '关闭', 0x10000, 285, 466, 85, 30, 101)
            self.sprite = n.checked(n.user.CreateWindowExW(
                0x80000 | 0x80 | 0x08000000 | 0x20, 'STATIC', '', 0x80000000,
                0, 0, 200, 200, self.hwnd, None, self.app.class_instance, None,
            ))
        else:
            box = self.controls[20]
            n.user.SendMessageW(box, 0x14B, 0, 0)
            for a in self.actions:
                text = C.c_wchar_p(self.entries[a]['label'])
                n.user.SendMessageW(box, 0x143, 0, C.cast(text, C.c_void_p).value)
        n.user.SendMessageW(self.controls[20], 0x14E, 0, 0)
        self.reveal(20)
        self.restart()
        n.user.SetTimer(self.hwnd, 2, 33, None)

    def restart(self):
        index = n.user.SendMessageW(self.controls[20], 0x147, 0, 0)
        self.action = self.actions[max(0, min(index, len(self.actions) - 1))]
        self.player.play(self.action, once=True)
        self.finished_preview = False
        self.previous = time.monotonic()
        spec = self.entries[self.action]
        n.user.SetWindowTextW(
            self.controls[2],
            f'自动触发：{spec["automatic"]}\n{spec["source"]}\n{len(self.app.library.frames[self.action])} 帧 · 关键帧动画',
        )
        n.user.SetWindowTextW(self.controls[3], spec['limit'])
        self.paint()

    def paint(self):
        if not self.sprite:
            return
        point = n.W.POINT(round(95 * self.factor), round(169 * self.factor))
        n.user.ClientToScreen(self.hwnd, C.byref(point))
        self.cache.get(self.player, min(.38 * self.factor, .76), False).display(self.sprite, point.x, point.y)
        n.user.ShowWindow(self.sprite, 4)

    def dispatch(self, hwnd, message, wp, lp):
        try:
            if message == 0x113 and wp == 2:
                now = time.monotonic()
                if not self.finished_preview:
                    if self.player.advance(min(.25, now - self.previous)):
                        self.player.play(self.action, once=True)
                        self.player.index = len(self.app.library.frames[self.action]) - 1
                        self.finished_preview = True
                    self.paint()
                self.previous = now
                return 0
            if message == 0x111 and wp & 0xffff == 104:
                accepted = self.app.queue_gallery_action(self.action)
                text = (
                    '已请求播放一次；不改变默认动作。' if accepted
                    else ('拖动结束后播放（最多等待 10 秒）。' if self.app.gallery_request else '当前锁定、姿态或减少动态不允许播放。')
                )
                n.user.SetWindowTextW(self.controls[3], text)
                return 0
            if message == 0x400:
                return 0x534B0000 | 104
        except Exception:
            logging.exception('Catalog event failed')
            self.stop_preview()
        return super().dispatch(hwnd, message, wp, lp)
