"""v0.15 acceptance: streamlined 3-tab SettingsPanel, upgraded TodoPanel & focus linking."""
import ctypes as C
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import settings_panel
from src.notes import MAX_NOTES, NoteStore
from src.scene import SCENE_BUDGETS


class V15Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT / 'runtime')
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_advanced_panel_removed_and_scene_budgets_defined(self):
        self.assertFalse(hasattr(settings_panel, 'AdvancedSettingsPanel'))
        self.assertEqual(list(settings_panel.SettingsPanel.PAGES), ['常规', '陪伴', '专注'])
        self.assertEqual(SCENE_BUDGETS, {'quiet': 2, 'daily': 6, 'lively': 10})

    def test_note_store_v1_migration_pin_edit_sort_clear_and_focus(self):
        path = self.dir / 'notes.json'
        path.write_text(json.dumps({
            'version': 1,
            'notes': [
                {'id': 1, 'text': '旧任务一', 'done': False, 'done_at': None},
                {'id': 2, 'text': '旧任务二', 'done': True, 'done_at': '2026-11-28 20:00'},
            ],
        }, ensure_ascii=False), encoding='utf-8')
        store = NoteStore(path)
        self.assertEqual(len(store.notes), 2)
        self.assertFalse(store.notes[0]['pinned'])
        self.assertEqual(store.open_count, 1)
        self.assertEqual(store.done_count, 1)

        ok, _ = store.add('新置顶任务')
        self.assertTrue(ok)
        ok, pinned = store.toggle_pin_by_id(3)
        self.assertTrue(ok and pinned)
        ok, _ = store.edit_by_id(3, '新置顶任务（已编辑）')
        self.assertTrue(ok)

        ordered = store.ordered_notes('all')
        self.assertEqual([n['id'] for n in ordered], [3, 1, 2])
        self.assertEqual([n['id'] for n in store.ordered_notes('open')], [3, 1])
        self.assertEqual([n['id'] for n in store.ordered_notes('done')], [2])

        self.assertTrue(store.set_focus_task(3))
        self.assertEqual(store.active_focus_note()['id'], 3)
        self.assertTrue(store.lines('open')[0].startswith('▶ ☐ '))
        self.assertEqual(store.toggle_by_id(3), 'completed')
        self.assertIsNone(store.active_focus_note())
        self.assertEqual(store.toggle_by_id(3), 'reopened')

        removed = store.clear_done()
        self.assertEqual(removed, 1)
        self.assertEqual(store.done_count, 0)

        reloaded = NoteStore(path)
        self.assertEqual(reloaded.notes[1]['text'], '新置顶任务（已编辑）')
        self.assertTrue(reloaded.notes[1]['pinned'])
        self.assertEqual(MAX_NOTES, 20)


def window_checks():
    from src import native_api as n
    from src.native_app import PetApp

    n.bind(n.user, 'SetProcessDpiAwarenessContext', n.W.BOOL, C.c_void_p)(C.c_void_p(-4))
    tmp = tempfile.TemporaryDirectory(dir=ROOT / 'runtime')
    app = PetApp(test_mode=True)
    app.clock_sound = False
    app.notes = NoteStore(Path(tmp.name) / 'notes.json')

    def text(hwnd):
        buf = C.create_unicode_buffer(512)
        n.user.SendMessageW(hwnd, 0x0D, len(buf), C.cast(buf, C.c_void_p).value)
        return buf.value

    try:
        n.user.ShowWindow(app.hwnd, 4)

        # 1. Unified 3-tab SettingsPanel: merged virtual controls + scene_mode->auto_budget + Tab/DPI/PrintWindow
        app.command(12)
        panel = app.settings
        assert not hasattr(panel, 'advanced')

        # Virtual merged chat control (21) on '陪伴'
        panel.show_page('陪伴')
        n.user.SendMessageW(panel.controls[27], 0x14E, 0, 0)  # 'quiet'
        n.user.SendMessageW(panel.controls[21], 0x14E, 0, 0)  # '关闭'
        n.user.SendMessageW(panel.controls[14], 0xF1, 0, 0)   # auto_random False
        panel.dispatch(panel.hwnd, 0x111, 100, 0)
        assert not app.idle_chat and not app.auto_random
        assert app.scene_mode == 'quiet' and app.auto_budget == 2

        # Virtual merged DND control (25) on '专注' + per-page default isolation
        panel.show()
        panel.show_page('陪伴')
        n.user.SendMessageW(panel.controls[21], 0x14E, 3, 0)  # '频繁（45 秒）'
        panel.show_page('专注')
        n.user.SendMessageW(panel.controls[25], 0xF1, 0, 0)
        panel.dispatch(panel.hwnd, 0x111, 100, 0)
        assert app.idle_chat and app.chat_interval == 45
        assert not app.dnd_hide_panel and not app.dnd_mute_sound

        # Tab reachability, multi-DPI bounds, and PrintWindow across all 3 pages + TimingSettingsPanel
        pw = n.bind(n.user, 'PrintWindow', n.W.BOOL, n.W.HWND, n.W.HDC, n.W.UINT)
        panel.show()
        for page in panel.PAGES:
            panel.show_page(page)
            targets = {
                h for h in panel.controls.values()
                if n.user.IsWindowVisible(h) and n.user.GetWindowLongPtrW(h, -16) & 0x10000
            }
            n.user.SetFocus(next(iter(targets)))
            seen = {n.user.GetFocus()}
            for _ in range(len(targets) + 3):
                msg = n.W.MSG(hWnd=n.user.GetFocus(), message=0x100, wParam=9, lParam=1)
                assert panel.handle_dialog_message(msg), page
                seen.add(n.user.GetFocus())
            assert targets <= seen, (page, targets - seen)
            for dpi in (96, 120, 144, 192):
                panel.layout(n.work_area(app.x, app.y), dpi)
                client = n.W.RECT()
                n.user.GetClientRect(panel.hwnd, C.byref(client))
                origin = n.W.POINT()
                n.user.ClientToScreen(panel.hwnd, C.byref(origin))
                for i, h in panel.controls.items():
                    rect = n.W.RECT()
                    n.user.GetWindowRect(h, C.byref(rect))
                    assert rect.right - origin.x <= client.right + 1, (page, dpi, i)
                    assert rect.bottom - origin.y <= client.bottom + 1, (page, dpi, i)
            r = n.W.RECT()
            n.user.GetClientRect(panel.hwnd, C.byref(r))
            shot = n.Surface(r.right, r.bottom, b'\x00' * (r.right * r.bottom * 4))
            pw(panel.hwnd, shot.dc, 3)
            raw = C.string_at(shot.bits, r.right * r.bottom * 4)
            shot.close()
            assert sum(1 for i in range(0, len(raw), 16) if raw[i] < 120 and raw[i + 1] < 120 and raw[i + 2] < 120) > 50

        # 2. Upgraded TodoPanel: add, edit, pin, filter, double-click toggle, focus-this, clear-done + FocusOverlay title
        panel.hide()
        app.command(37)
        todo = panel.notes
        assert n.user.IsWindowVisible(todo.hwnd)
        n.user.SetWindowTextW(todo.controls[41], '完成接口联调')
        todo.dispatch(todo.hwnd, 0x111, 104, 0)
        n.user.SetWindowTextW(todo.controls[41], '写单元测试')
        todo.dispatch(todo.hwnd, 0x111, 104, 0)
        assert len(app.notes.notes) == 2

        # Pin second item -> moves to top
        n.user.SendMessageW(todo.controls[42], 0x186, 1, 0)
        todo.dispatch(todo.hwnd, 0x111, 108, 0)
        assert todo.view_ids[0] == 2

        # Edit top item -> save -> cancel-edit on Esc
        n.user.SendMessageW(todo.controls[42], 0x186, 0, 0)
        todo.dispatch(todo.hwnd, 0x111, 109, 0)
        assert todo.editing_id == 2 and text(todo.controls[104]) == '保存'
        n.user.SetWindowTextW(todo.controls[41], '写完整单元测试')
        todo.dispatch(todo.hwnd, 0x111, 104, 0)
        assert todo.editing_id is None and app.notes.get(2)['text'] == '写完整单元测试'

        # Focus this task -> starts focus session and renders task title on FocusOverlay
        n.user.SendMessageW(todo.controls[42], 0x186, 0, 0)
        todo.dispatch(todo.hwnd, 0x111, 110, 0)
        assert app.session.phase == 'focus' and app.notes.active_focus_note()['id'] == 2
        assert n.user.IsWindowVisible(app.overlay.hwnd)
        assert app.overlay.last[-1] == '写完整单元测试'

        # Double-click item toggles complete & clears focus binding; filter 'done' & clear-done
        n.user.SendMessageW(todo.controls[42], 0x186, 0, 0)
        todo.dispatch(todo.hwnd, 0x111, (2 << 16) | 42, 0)
        assert app.notes.get(2)['done'] and app.notes.active_focus_note() is None
        todo.dispatch(todo.hwnd, 0x111, 203, 0)  # filter 'done'
        assert len(todo.view_ids) == 1
        todo.dispatch(todo.hwnd, 0x111, 111, 0)  # clear done
        assert app.notes.done_count == 0
        todo.dispatch(todo.hwnd, 0x111, 202, 0)  # back to 'all'

        # Multi-DPI bounds for TodoPanel
        for dpi in (96, 120, 144, 192):
            todo.layout(n.work_area(app.x, app.y), dpi)
            client = n.W.RECT()
            n.user.GetClientRect(todo.hwnd, C.byref(client))
            origin = n.W.POINT()
            n.user.ClientToScreen(todo.hwnd, C.byref(origin))
            for i, h in todo.controls.items():
                rect = n.W.RECT()
                n.user.GetWindowRect(h, C.byref(rect))
                assert rect.right - origin.x <= client.right + 1, ('TodoPanel', dpi, i)
                assert rect.bottom - origin.y <= client.bottom + 1, ('TodoPanel', dpi, i)

        todo.hide()
        app.command(17)
        print('PASS v0.15 native: 3-tab settings, merged controls, todo pin/edit/filter/focus-link, multi-DPI & PrintWindow')
    finally:
        app.close()
        tmp.cleanup()


if __name__ == '__main__':
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(V15Tests))
    if not result.wasSuccessful():
        sys.exit(1)
    if '--window' in sys.argv:
        window_checks()
