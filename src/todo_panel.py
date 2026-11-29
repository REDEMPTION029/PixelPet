"""Upgraded on-demand todo panel anchored beside the character."""
import ctypes as C
import logging
from . import native_api as n
from .settings_panel import DialogBase


def _read_text(hwnd, limit=256):
    buf = C.create_unicode_buffer(limit)
    n.user.SendMessageW(hwnd, 0x0D, limit, C.cast(buf, C.c_void_p).value)
    return buf.value


def _fill_listbox(hwnd, items, select=0):
    n.user.SendMessageW(hwnd, 0x184, 0, 0)  # LB_RESETCONTENT
    for item in items:
        text = C.c_wchar_p(item)
        n.user.SendMessageW(hwnd, 0x180, 0, C.cast(text, C.c_void_p).value)  # LB_ADDSTRING
    if items:
        n.user.SendMessageW(hwnd, 0x186, max(0, min(select, len(items) - 1)), 0)  # LB_SETCURSEL


class TodoPanel(DialogBase):
    """Compact on-demand todo popup with pin, edit, filter, clear-done and focus linking."""
    CLASS = 'PixelPetNotesV1'
    DESIGN_W, DESIGN_H = 380, 444
    VIEWS = (('open', '待办'), ('all', '全部'), ('done', '已完成'))

    def __init__(self, app):
        super().__init__(app)
        self.view = 'all'
        self.view_ids = []
        self.editing_id = None

    def show(self):
        if self.create('PixelPet · 待办清单'):
            self.control('STATIC', '待办清单', 0, 18, 14, 344, 26, 1, role='heading')
            for idx, (_, label) in enumerate(self.VIEWS):
                self.control('BUTTON', label, 0x10000 | 0x1000 | 3, 18 + idx * 116, 48, 112, 28, 201 + idx)
            self.control('EDIT', '', 0x10000 | 0x800000 | 0x80, 18, 84, 254, 28, 41)
            n.user.SendMessageW(self.controls[41], 0xC5, 60, 0)  # EM_LIMITTEXT
            self.control('BUTTON', '添加', 0x10001, 280, 83, 82, 30, 104)
            self.control('LISTBOX', '', 0x10000 | 0x200000 | 0x800000 | 0x1 | 0x100, 18, 120, 344, 176, 42)
            self.control('BUTTON', '完成 / 重开', 0x10000, 18, 304, 94, 30, 105)
            self.control('BUTTON', '置顶', 0x10000, 118, 304, 76, 30, 108)
            self.control('BUTTON', '编辑', 0x10000, 200, 304, 76, 30, 109)
            self.control('BUTTON', '删除', 0x10000, 282, 304, 80, 30, 107)
            self.control('BUTTON', '专注此项', 0x10000, 18, 342, 110, 30, 110)
            self.control('BUTTON', '清理已完成', 0x10000, 136, 342, 114, 30, 111)
            self.control('BUTTON', '收起', 0x10000, 258, 342, 104, 30, 101)
            self.control('STATIC', '双击列表可切换完成；勾选后她会小小庆祝，本地最多 20 条。', 0, 18, 382, 344, 44, 3, role='preview')
        self.cancel_edit(clear_text=False)
        self.set_view(self.view)
        self.place_beside_pet()
        n.user.ShowWindow(self.hwnd, 5)
        n.user.SetForegroundWindow(self.hwnd)
        n.user.SetFocus(self.controls[41])
        n.user.SendMessageW(self.hwnd, 0x127, (3 << 16) | 2, 0)
        self.repaint()

    def place_beside_pet(self):
        app = self.app
        area = app.edge.area if app.edge.side else n.work_area(app.x + app.width / 2, app.y + app.height / 2)
        left, top, right, bottom = area
        self.layout(area, app.dpi)
        rect = n.W.RECT()
        n.user.GetWindowRect(self.hwnd, C.byref(rect))
        w, h = rect.right - rect.left, rect.bottom - rect.top
        if app.edge.side == 'left':
            x = left + round(app.width * .62) + 8
        elif app.edge.side == 'right':
            x = right - round(app.width * .62) - w - 8
        elif app.x - left > right - (app.x + app.width):
            x = round(app.x - w - 10)
        else:
            x = round(app.x + app.width + 10)
        y = round(app.y + (app.height - h) / 2)
        self.layout(area, app.dpi, max(left + 4, min(x, right - w - 4)), max(top + 4, min(y, bottom - h - 4)))

    def set_view(self, view):
        self.view = view
        for idx, (key, _) in enumerate(self.VIEWS):
            n.user.SendMessageW(self.controls[201 + idx], 0xF1, int(key == view), 0)
        self.refresh()

    def refresh(self, select=0, select_id=None):
        store = self.app.notes
        focus_note = store.active_focus_note()
        focusing_id = focus_note['id'] if (focus_note and self.app.session.phase in ('focus', 'break')) else store.focus_id
        ordered = store.ordered_notes(self.view)
        self.view_ids = [item['id'] for item in ordered]
        lines = [store.format_line(item, focusing_id) for item in ordered]
        if select_id is not None and select_id in self.view_ids:
            select = self.view_ids.index(select_id)
        _fill_listbox(self.controls[42], lines, select)
        n.user.SetWindowTextW(self.controls[1], f'待办清单 · {store.open_count} 待办 / {store.done_count} 已完成')

    def selected_id(self):
        idx = n.user.SendMessageW(self.controls[42], 0x188, 0, 0)  # LB_GETCURSEL
        return self.view_ids[idx] if 0 <= idx < len(self.view_ids) else None

    def cancel_edit(self, clear_text=True):
        self.editing_id = None
        if 104 in self.controls:
            n.user.SetWindowTextW(self.controls[104], '添加')
        if clear_text and 41 in self.controls:
            n.user.SetWindowTextW(self.controls[41], '')

    def hide(self):
        self.cancel_edit(clear_text=True)
        super().hide()

    def dispatch(self, hwnd, message, wp, lp):
        try:
            if message == 0x400:
                return 0x534B0000 | 104
            if message == 0x111:
                command, notify = wp & 0xffff, wp >> 16
                if command == 2 and self.editing_id is not None:
                    self.cancel_edit(clear_text=True)
                    n.user.SetWindowTextW(self.controls[3], '已取消编辑。')
                    return 0
                if 201 <= command < 201 + len(self.VIEWS):
                    self.set_view(self.VIEWS[command - 201][0])
                    return 0
                if command == 104:
                    text = _read_text(self.controls[41], 128)
                    if self.editing_id is not None:
                        target_id = self.editing_id
                        ok, msg = self.app.notes.edit_by_id(target_id, text)
                        if ok:
                            self.cancel_edit(clear_text=True)
                            self.refresh(select_id=target_id)
                        n.user.SetWindowTextW(self.controls[3], msg)
                    else:
                        ok, msg = self.app.notes.add(text)
                        if ok:
                            n.user.SetWindowTextW(self.controls[41], '')
                            new_id = self.app.notes.notes[-1]['id']
                            if self.view == 'done':
                                self.set_view('all')
                            self.refresh(select_id=new_id)
                        n.user.SetWindowTextW(self.controls[3], msg)
                    return 0
                if command == 105 or (command == 42 and notify == 2):
                    nid = self.selected_id()
                    if nid is None:
                        n.user.SetWindowTextW(self.controls[3], '请先选中一条待办。')
                        return 0
                    note = self.app.notes.get(nid)
                    if not note:
                        return 0
                    if not note['done']:
                        if self.app.complete_note_by_id(nid):
                            self.refresh(select_id=nid)
                            n.user.SetWindowTextW(self.controls[3], '已完成！继续保持自己的节奏。')
                    elif self.app.notes.reopen_by_id(nid):
                        self.refresh(select_id=nid)
                        n.user.SetWindowTextW(self.controls[3], '已重新打开这条待办。')
                    return 0
                if command == 108:
                    nid = self.selected_id()
                    if nid is None:
                        n.user.SetWindowTextW(self.controls[3], '请先选中一条待办。')
                        return 0
                    ok, pinned = self.app.notes.toggle_pin_by_id(nid)
                    if ok:
                        self.refresh(select_id=nid)
                        n.user.SetWindowTextW(self.controls[3], '已置顶这条待办。' if pinned else '已取消置顶。')
                    return 0
                if command == 109:
                    nid = self.selected_id()
                    note = self.app.notes.get(nid) if nid is not None else None
                    if not note:
                        n.user.SetWindowTextW(self.controls[3], '请先选中一条待办。')
                        return 0
                    self.editing_id = nid
                    n.user.SetWindowTextW(self.controls[41], note['text'])
                    n.user.SetWindowTextW(self.controls[104], '保存')
                    n.user.SetFocus(self.controls[41])
                    n.user.SetWindowTextW(self.controls[3], '编辑模式：修改后点“保存”，按 Esc 取消编辑。')
                    return 0
                if command == 107:
                    nid = self.selected_id()
                    if nid is None:
                        n.user.SetWindowTextW(self.controls[3], '请先选中一条待办。')
                        return 0
                    idx = self.view_ids.index(nid)
                    if self.editing_id == nid:
                        self.cancel_edit(clear_text=True)
                    if self.app.notes.remove_by_id(nid):
                        if self.app.overlay:
                            self.app.overlay.update()
                        self.refresh(select=max(0, idx - 1))
                        n.user.SetWindowTextW(self.controls[3], '已删除。')
                    return 0
                if command == 110:
                    nid = self.selected_id()
                    note = self.app.notes.get(nid) if nid is not None else None
                    if not note:
                        n.user.SetWindowTextW(self.controls[3], '请先选中一条待办。')
                        return 0
                    if note['done']:
                        n.user.SetWindowTextW(self.controls[3], '已完成的待办不能直接专注，可先重开。')
                        return 0
                    self.app.focus_note(nid)
                    self.refresh(select_id=nid)
                    n.user.SetWindowTextW(self.controls[3], f'已开始专注：{note["text"]}')
                    return 0
                if command == 111:
                    removed = self.app.notes.clear_done()
                    self.refresh(select=0)
                    n.user.SetWindowTextW(self.controls[3], f'已清理 {removed} 条已完成待办。' if removed else '当前没有可清理的已完成待办。')
                    return 0
        except Exception:
            logging.exception('Todo panel event failed')
            if 3 in self.controls:
                n.user.SetWindowTextW(self.controls[3], '操作失败，请稍后重试。')
            return 0
        return super().dispatch(hwnd, message, wp, lp)
