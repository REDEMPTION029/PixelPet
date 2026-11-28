"""Additional native Win32 dialogs: notes, focus review, action packs and updates."""
import ctypes as C
import logging
import os
import threading
import time
from . import native_api as n
from .action_pack import PackError, ROLES, export_template
from .native_model import DATA_DIR, ROOT
from .settings_panel import SettingsPanel
from .updater import RELEASES_PAGE, backup_private_data, describe, fetch_latest
from .version import VERSION

UPDATE_RESULT = 0x8010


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


class NotesPanel(SettingsPanel):
    """Compact on-demand notes popup anchored beside the character."""
    CLASS = 'PixelPetNotesV1'
    DESIGN_W, DESIGN_H = 340, 390

    def show(self):
        if self.create('PixelPet · 小便签'):
            self.control('STATIC', '今日小任务 · 本地保存', 0, 18, 14, 304, 26, 1)
            self.control('EDIT', '', 0x10000 | 0x800000 | 0x80, 18, 48, 224, 28, 41)
            n.user.SendMessageW(self.controls[41], 0xC5, 60, 0)  # EM_LIMITTEXT
            self.control('BUTTON', '添加', 0x10001, 250, 47, 72, 30, 104)
            self.control('LISTBOX', '', 0x10000 | 0x200000 | 0x800000 | 0x1 | 0x100, 18, 88, 304, 184, 42)
            self.control('BUTTON', '完成', 0x10000, 18, 282, 70, 30, 105)
            self.control('BUTTON', '重开', 0x10000, 96, 282, 70, 30, 106)
            self.control('BUTTON', '删除', 0x10000, 174, 282, 70, 30, 107)
            self.control('BUTTON', '收起', 0x10000, 252, 282, 70, 30, 101)
            self.control('STATIC', '勾选完成后她会小小庆祝；最多 8 条，仅保存你输入的内容。', 0, 18, 322, 304, 54, 3, role='muted')
        self.refresh()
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

    def refresh(self, select=0):
        lines = self.app.notes.lines()
        _fill_listbox(self.controls[42], lines, select)

    def selected(self):
        index = n.user.SendMessageW(self.controls[42], 0x188, 0, 0)  # LB_GETCURSEL
        return index if 0 <= index < len(self.app.notes.notes) else -1

    def dispatch(self, hwnd, message, wp, lp):
        try:
            if message == 0x400:
                return 0x534B0000 | 104
            if message == 0x111:
                command, notify = wp & 0xffff, wp >> 16
                if command == 104:
                    ok, msg = self.app.notes.add(_read_text(self.controls[41], 128))
                    if ok:
                        n.user.SetWindowTextW(self.controls[41], '')
                        self.refresh(len(self.app.notes.notes) - 1)
                    n.user.SetWindowTextW(self.controls[3], msg)
                    return 0
                if command == 105 or (command == 42 and notify == 2):
                    idx = self.selected()
                    if idx < 0:
                        n.user.SetWindowTextW(self.controls[3], '请先选中一条便签。')
                    elif self.app.complete_note(idx):
                        self.refresh(idx)
                        n.user.SetWindowTextW(self.controls[3], '已完成！继续保持自己的节奏。')
                    else:
                        n.user.SetWindowTextW(self.controls[3], '这一条已经完成啦。')
                    return 0
                if command == 106:
                    idx = self.selected()
                    if idx >= 0 and self.app.notes.reopen(idx):
                        self.refresh(idx)
                        n.user.SetWindowTextW(self.controls[3], '已重新打开这条便签。')
                    return 0
                if command == 107:
                    idx = self.selected()
                    if idx >= 0 and self.app.notes.remove(idx):
                        self.refresh(max(0, idx - 1))
                        n.user.SetWindowTextW(self.controls[3], '已删除。')
                    return 0
        except Exception:
            logging.exception('Notes panel event failed')
            if 3 in self.controls:
                n.user.SetWindowTextW(self.controls[3], '操作失败，请稍后重试。')
        return super().dispatch(hwnd, message, wp, lp)


class StatsPanel(SettingsPanel):
    """Offline focus review panel with two-step clear confirmation."""
    CLASS = 'PixelPetFocusStatsV1'
    DESIGN_W, DESIGN_H = 390, 520

    def show(self):
        self.confirm_clear = False
        if self.create('PixelPet · 专注回顾'):
            self.control('STATIC', '本地专注回顾', 0, 24, 16, 350, 28, 1)
            self.control('EDIT', '', 0x10000 | 0x200000 | 0x4 | 0x40 | 0x800 | 0x800000, 24, 56, 342, 344, 40)
            self.control('STATIC', '统计完全离线，保存在本机数据目录。', 0, 24, 412, 342, 36, 3)
            self.control('BUTTON', '清空记录', 0x10000, 24, 462, 105, 32, 105)
            self.control('BUTTON', '刷新', 0x10000, 186, 462, 85, 32, 104)
            self.control('BUTTON', '关闭', 0x10001, 281, 462, 85, 32, 101)
        self.refresh()
        self.reveal(40)

    def refresh(self):
        self.confirm_clear = False
        n.user.SetWindowTextW(self.controls[40], self.app.stats.summary())
        n.user.SetWindowTextW(self.controls[3], '统计完全离线，保存在本机数据目录。')

    def dispatch(self, hwnd, message, wp, lp):
        if message == 0x400:
            return 0x534B0000 | 101
        if message == 0x111:
            command = wp & 0xffff
            if command == 104:
                self.refresh()
                return 0
            if command == 105:
                if not self.confirm_clear:
                    self.confirm_clear = True
                    n.user.SetWindowTextW(self.controls[3], '再点一次“清空记录”确认清除全部本地专注统计。')
                else:
                    self.app.stats.clear()
                    self.refresh()
                    n.user.SetWindowTextW(self.controls[3], '已清空全部本地专注统计。')
                return 0
        return super().dispatch(hwnd, message, wp, lp)


class PacksPanel(SettingsPanel):
    """Import, enable, disable, roll back and remove data-only action packs."""
    CLASS = 'PixelPetActionPacksV1'
    DESIGN_W, DESIGN_H = 390, 520

    def show(self):
        self.entries = []
        if self.create('PixelPet · 动作扩展包'):
            self.control('STATIC', '动作扩展包（纯数据）', 0, 24, 16, 350, 28, 1)
            self.control('LISTBOX', '', 0x10000 | 0x200000 | 0x800000 | 0x1 | 0x100, 24, 52, 342, 168, 42)
            self.control('STATIC', '', 0, 24, 228, 342, 114, 2)
            self.control('BUTTON', '导入动作包…', 0x10000, 24, 352, 110, 30, 104)
            self.control('BUTTON', '启用 / 停用', 0x10000, 142, 352, 110, 30, 105)
            self.control('BUTTON', '回退上版', 0x10000, 260, 352, 106, 30, 106)
            self.control('STATIC', '动作包只读 manifest.json 与 512×512 PNG，不执行脚本；导入失败保留原人物。', 0, 24, 394, 342, 54, 3, role='muted')
            self.control('BUTTON', '移除', 0x10000, 24, 462, 66, 32, 107)
            self.control('BUTTON', '导出模板', 0x10000, 96, 462, 84, 32, 109)
            self.control('BUTTON', '动作图鉴…', 0x10000, 186, 462, 92, 32, 108)
            self.control('BUTTON', '关闭', 0x10001, 284, 462, 82, 32, 101)
        self.refresh()
        self.reveal(42)

    def refresh(self, select=0):
        self.entries = self.app.pack_store.installed()
        enabled = set(self.app.action_packs)
        labels = []
        for entry in self.entries:
            tag = '[已启用] ' if entry['id'] in enabled else '[未启用] '
            if entry['manifest']:
                m = entry['manifest']
                labels.append(f'{tag}{m["name"]} v{m["version"]} ({len(m["actions"])} 动作)')
            else:
                labels.append(f'[损坏] {entry["id"]}')
        _fill_listbox(self.controls[42], labels, select)
        self.describe_selected()

    def selected(self):
        idx = n.user.SendMessageW(self.controls[42], 0x188, 0, 0)
        return self.entries[idx] if 0 <= idx < len(self.entries) else None

    def describe_selected(self):
        entry = self.selected()
        if not entry:
            n.user.SetWindowTextW(self.controls[2],
                '尚未安装动作包。\n可导入同一人物的动作包（.zip 或 manifest.json），\n支持陪坐（focus_sit）、注视（notice）和随机变体（random）。')
            return
        if entry['error']:
            text = f'动作包 {entry["id"]} 校验未通过：\n{entry["error"]}'
            if entry['previous']:
                text += '\n检测到上一版本备份，可点击“回退上版”。'
            n.user.SetWindowTextW(self.controls[2], text)
            return
        m = entry['manifest']
        runtime_err = self.app.library.pack_errors.get(entry['id'])
        roles = sorted({ROLES[s['role']].split('（')[0] for s in m['actions'].values() if s.get('role')})
        lines = [f'标识：{m["id"]} · 版本 v{m["version"]} · {len(m["files"])} 帧',
                 '动作：' + '、'.join(m['actions'])[:70],
                 '用途：' + ('、'.join(roles) if roles else '手动播放 / 替换内置')]
        if m['description']:
            lines.append(m['description'][:70])
        if runtime_err:
            lines.append('加载错误：' + runtime_err)
        elif entry['previous']:
            lines.append('存在上一版本，可随时回退。')
        n.user.SetWindowTextW(self.controls[2], '\n'.join(lines))

    def dispatch(self, hwnd, message, wp, lp):
        try:
            if message == 0x400:
                return 0x534B0000 | 101
            if message == 0x111:
                command, notify = wp & 0xffff, wp >> 16
                if command == 42 and notify == 1:
                    self.describe_selected()
                    return 0
                if command == 104:
                    picked = n.open_file_dialog(self.hwnd, '选择动作包（.zip 或 manifest.json）',
                                                [('PixelPet 动作包', '*.zip;manifest.json')])
                    if not picked:
                        return 0
                    ok, msg = self.app.import_action_pack(picked)
                    self.refresh()
                    n.user.SetWindowTextW(self.controls[3], msg)
                    return 0
                if command == 105:
                    entry = self.selected()
                    if not entry:
                        return 0
                    ok, msg = self.app.toggle_action_pack(entry['id'])
                    self.refresh(self.entries.index(entry))
                    n.user.SetWindowTextW(self.controls[3], msg)
                    return 0
                if command == 106:
                    entry = self.selected()
                    if not entry:
                        return 0
                    ok, msg = self.app.rollback_action_pack(entry['id'])
                    self.refresh()
                    n.user.SetWindowTextW(self.controls[3], msg)
                    return 0
                if command == 107:
                    entry = self.selected()
                    if not entry:
                        return 0
                    ok, msg = self.app.remove_action_pack(entry['id'])
                    self.refresh()
                    n.user.SetWindowTextW(self.controls[3], msg)
                    return 0
                if command == 108:
                    self.app.command(35)
                    return 0
                if command == 109:
                    target = export_template(DATA_DIR / 'pack-template', ROOT / 'assets')
                    n.user.SetWindowTextW(self.controls[3], f'已导出动作包模板：{target}')
                    return 0
        except (PackError, OSError) as error:
            n.user.SetWindowTextW(self.controls[3], str(error))
            return 0
        except Exception:
            logging.exception('Packs panel event failed')
            n.user.SetWindowTextW(self.controls[3], '操作失败，原人物与配置未改动。')
            return 0
        return super().dispatch(hwnd, message, wp, lp)


class UpdatePanel(SettingsPanel):
    """Explicit update check + private data backup + manual browser download."""
    CLASS = 'PixelPetUpdatePanelV1'
    DESIGN_W, DESIGN_H = 390, 520

    def show(self):
        self.checking = False
        self.latest_result = None
        self.release_url = RELEASES_PAGE
        if self.create('PixelPet · 更新与备份'):
            self.control('STATIC', f'当前版本 v{VERSION}', 0, 24, 16, 350, 28, 1)
            self.control('EDIT', '', 0x10000 | 0x200000 | 0x4 | 0x40 | 0x800 | 0x800000, 24, 54, 342, 344, 40)
            self.control('STATIC', '不会自动下载或覆盖文件；离线时所有本地功能照常使用。', 0, 24, 408, 342, 42, 3, role='muted')
            self.control('BUTTON', '检查更新', 0x10001, 24, 462, 84, 32, 104)
            self.control('BUTTON', '备份数据', 0x10000, 114, 462, 84, 32, 105)
            self.control('BUTTON', '发布页', 0x10000, 204, 462, 74, 32, 106)
            self.control('BUTTON', '关闭', 0x10000, 284, 462, 82, 32, 101)
        intro = (f'本地版本：v{VERSION}\r\n数据目录：{DATA_DIR}\r\n\r\n'
                 '点击“检查更新”后会读取 GitHub Releases 最新版本信息，'
                 '不会上传任何个人配置、便签或专注记录。\r\n\r\n'
                 '更新与回退方式：\r\n'
                 '1. 先点击“备份数据”保存配置、便签、统计与动作包；\r\n'
                 '2. 点击“发布页”在浏览器中下载新版本与 SHA256SUMS.txt；\r\n'
                 '3. 保留旧版 exe，如新版本不合预期，直接运行旧版即可回退。')
        n.user.SetWindowTextW(self.controls[40], intro)
        self.reveal(104)

    def start_check(self, opener=None):
        if self.checking:
            return
        self.checking = True
        n.user.SetWindowTextW(self.controls[3], '正在读取发布页信息…')
        hwnd = self.hwnd

        def worker():
            try:
                result = fetch_latest() if opener is None else fetch_latest(opener=opener)
            except Exception as error:
                result = error
            self.latest_result = result
            if hwnd and n.user.IsWindow(hwnd):
                n.user.PostMessageW(hwnd, UPDATE_RESULT, 0, 0)

        threading.Thread(target=worker, daemon=True).start()

    def apply_check_result(self, result):
        self.checking = False
        if isinstance(result, dict) and result.get('url'):
            self.release_url = result['url']
        n.user.SetWindowTextW(self.controls[40], describe(VERSION, result))
        n.user.SetWindowTextW(self.controls[3], '检查完成（不会自动下载或替换本地程序）。')

    def dispatch(self, hwnd, message, wp, lp):
        try:
            if message == UPDATE_RESULT:
                self.apply_check_result(self.latest_result)
                return 0
            if message == 0x400:
                return 0x534B0000 | 104
            if message == 0x111:
                command = wp & 0xffff
                if command == 104:
                    self.start_check()
                    return 0
                if command == 105:
                    target, count = backup_private_data(DATA_DIR)
                    n.user.SetWindowTextW(self.controls[3], f'已备份 {count} 个文件到：{target.name}')
                    n.user.SetWindowTextW(self.controls[40],
                                          f'私人数据备份完成（{count} 个文件）：\r\n{target}\r\n\r\n'
                                          '此备份只保存在本机数据目录，不会随公开素材包导出。')
                    return 0
                if command == 106:
                    os.startfile(self.release_url)
                    n.user.SetWindowTextW(self.controls[3], '已在浏览器打开发布页。')
                    return 0
        except Exception:
            logging.exception('Update panel event failed')
            n.user.SetWindowTextW(self.controls[3], '操作未完成；离线时仍可正常使用桌宠。')
            return 0
        return super().dispatch(hwnd, message, wp, lp)


class CarePanel(SettingsPanel):
    """Gentle zero-punishment companion affection & treat panel."""
    CLASS = 'PixelPetCareV1'
    DESIGN_W, DESIGN_H = 380, 420

    def show(self):
        if self.create('PixelPet · 陪伴档案'):
            self.control('STATIC', '陪伴档案', 0, 24, 16, 332, 28, 1)
            self.control('EDIT', '', 0x10000 | 0x200000 | 0x4 | 0x40 | 0x800 | 0x800000, 24, 54, 332, 250, 40)
            self.control('BUTTON', '送一杯热茶', 0x10000, 24, 316, 106, 30, 104)
            self.control('BUTTON', '喂小点心', 0x10000, 138, 316, 106, 30, 105)
            self.control('BUTTON', '刷新', 0x10000, 252, 316, 104, 30, 106)
            self.control('STATIC', '', 0, 24, 354, 332, 22, 3)
            self.control('BUTTON', '关闭', 0x10001, 274, 380, 82, 30, 101)
        self.refresh()
        self.reveal(104)

    def refresh(self):
        n.user.SetWindowTextW(self.controls[40], self.app.care.summary())

    def dispatch(self, hwnd, message, wp, lp):
        if message == 0x400:
            return 0x534B0000 | 101
        if message == 0x111:
            command = wp & 0xffff
            if command == 104:
                self.app.give_treat('tea')
                self.refresh()
                n.user.SetWindowTextW(self.controls[3], '她接过了热茶～（陪伴值 +5）')
                return 0
            if command == 105:
                self.app.give_treat('snack')
                self.refresh()
                n.user.SetWindowTextW(self.controls[3], '她收下了小点心～（陪伴值 +5）')
                return 0
            if command == 106:
                self.refresh()
                return 0
        return super().dispatch(hwnd, message, wp, lp)

