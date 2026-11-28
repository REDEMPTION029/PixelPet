"""v0.14 acceptance: window perching, gentle care/treats, boss hotkey, debug overlay, pack template."""
import ctypes as C
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.action_pack import export_template, read_manifest
from src.care import CareState
from src.native_model import validate_config
from src.window_perch import WindowPerch


class V14Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT / 'runtime')
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_window_perch_snap_follow_and_detach(self):
        p = WindowPerch()
        wins = [(101, (300, 320, 1100, 900))]
        # Feet at y=315 (within 30px of top=320) -> snaps to window 101.
        hit = WindowPerch.find_candidate(450, 59, 256, 256, wins)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], 101)
        x, y = p.attach(101, wins[0][1], 450, 256, 256)
        self.assertTrue(p.active)
        # Window moves right by 100 and down by 40 -> pet follows cleanly.
        x2, y2 = p.follow((400, 360, 1200, 940), (0, 0, 1920, 1040), 256, 256)
        self.assertAlmostEqual(x2 - x, 100, delta=1)
        self.assertAlmostEqual(y2 - y, 40, delta=1)
        # Window disappears (None) -> detaches safely.
        self.assertIsNone(p.follow(None, (0, 0, 1920, 1040), 256, 256))
        self.assertFalse(p.active)

    def test_care_state_positive_levels_and_persistence(self):
        path = self.dir / 'care.json'
        c = CareState(path)
        self.assertEqual(c.level()[:2], (1, '初次见面'))
        for _ in range(6):
            c.record('tea')  # 6 * 5 = 30 XP -> Lv.2
        self.assertEqual(c.level()[:2], (2, '桌面熟人'))
        c.record('focus')
        c.record('snack')
        c.record('pet')
        reloaded = CareState(path)
        self.assertEqual(reloaded.data['xp'], 49)
        self.assertEqual(reloaded.data['teas'], 6)
        self.assertIn('永远不会掉级', reloaded.summary())

    def test_export_pack_template_produces_valid_pack(self):
        out = export_template(self.dir / 'starter-pack', ROOT / 'assets')
        manifest = read_manifest(out, builtin_actions=('idle',))
        self.assertEqual(manifest['id'], 'my-custom-pack')
        self.assertIn('customGreet', manifest['actions'])

    def test_v14_config_validation(self):
        cfg = validate_config({'window_perch': False, 'boss_hotkey': False})
        self.assertFalse(cfg['window_perch'])
        self.assertFalse(cfg['boss_hotkey'])
        self.assertTrue(validate_config({})['window_perch'])
        self.assertTrue(validate_config({})['boss_hotkey'])


def window_checks():
    from src import native_api as n
    from src.native_app import PetApp

    n.bind(n.user, 'SetProcessDpiAwarenessContext', n.W.BOOL, C.c_void_p)(C.c_void_p(-4))
    app = PetApp(test_mode=True)
    app.clock_sound = False
    target = None
    try:
        n.user.ShowWindow(app.hwnd, 4)
        # 1. Debug hitbox/anchor overlay renders cleanly without leaking GDI handles.
        app.render(force=True)
        # Warm up speech bubble lazy GDI allocation once before measuring steady-state handles.
        app.command(52)
        app.render(force=True)
        app.command(52)
        before_gdi = n.user.GetGuiResources(n.kernel.GetCurrentProcess(), 0)
        for _ in range(15):
            app.command(52)
            assert app.debug_overlay
            app.render(force=True)
            app.command(52)
            assert not app.debug_overlay
        after_gdi = n.user.GetGuiResources(n.kernel.GetCurrentProcess(), 0)
        assert after_gdi <= before_gdi + 1, (before_gdi, after_gdi)

        # 2. Window perching onto a real Win32 window + following move + detaching when destroyed.
        area = app.displays[0]['work']
        target = n.checked(n.user.CreateWindowExW(0, 'STATIC', 'PixelPet Perch Target', 0x90C80000,
            area[0] + 240, area[1] + 340, 700, 420, None, None, app.class_instance, None))
        bounds = n.window_bounds(target)
        assert bounds is not None
        app.x, app.y = app.perch.attach(target, bounds, bounds[0] + 100, app.width, app.height)
        x0, y0 = app.x, app.y
        n.user.SetWindowPos(target, None, area[0] + 320, area[1] + 380, 700, 420, 0x14)
        app.tick()
        assert app.perch.active and app.x > x0 + 40 and app.y > y0 + 20
        n.user.DestroyWindow(target)
        target = None
        app.tick()
        assert not app.perch.active

        # 3. Gentle treats & CarePanel UI.
        app.command(49)  # tea
        assert app.player.action == 'drinkTea' and app.care.data['teas'] == 1
        app.command(50)  # snack
        assert app.care.data['snacks'] == 1
        app.command(51)  # CarePanel
        assert app.settings.care and n.user.IsWindowVisible(app.settings.care.hwnd)

        # 4. Boss hotkey message (WM_HOTKEY) toggles visibility cleanly.
        app._message(app.hwnd, 0x0312, 1, 0)
        assert not n.user.IsWindowVisible(app.hwnd)
        app._message(app.hwnd, 0x0312, 1, 0)
        assert n.user.IsWindowVisible(app.hwnd)

        # 5. Multi-DPI bounds + WS_CLIPCHILDREN non-blank paint check with debug_overlay ON.
        app.command(52)
        assert app.debug_overlay
        app.command(12)
        app.settings.show_advanced()
        app.command(39)
        pw = n.bind(n.user, 'PrintWindow', n.W.BOOL, n.W.HWND, n.W.HDC, n.W.UINT)
        for panel in (app.settings, app.settings.care, app.settings.advanced, app.settings.packs):
            style = n.user.GetWindowLongPtrW(panel.hwnd, -16)
            assert (style & 0x02000000) and (style & 0x04000000), (panel.CLASS, hex(style))
            r = n.W.RECT(); n.user.GetClientRect(panel.hwnd, C.byref(r))
            shot = n.Surface(r.right, r.bottom, b'\x00' * (r.right * r.bottom * 4))
            pw(panel.hwnd, shot.dc, 3)
            raw = C.string_at(shot.bits, r.right * r.bottom * 4)
            shot.close()
            dark = sum(1 for i in range(0, len(raw), 16) if raw[i] < 120 and raw[i + 1] < 120 and raw[i + 2] < 120)
            assert dark > 50, (panel.CLASS, 'panel rendered blank/white', dark)
            for dpi in (96, 120, 144, 192):
                panel.layout(n.work_area(app.x, app.y), dpi)
                client = n.W.RECT()
                n.user.GetClientRect(panel.hwnd, C.byref(client))
                origin = n.W.POINT()
                n.user.ClientToScreen(panel.hwnd, C.byref(origin))
                for i, h in panel.controls.items():
                    rect = n.W.RECT()
                    n.user.GetWindowRect(h, C.byref(rect))
                    assert rect.right - origin.x <= client.right + 1, (panel.CLASS, dpi, i)
                    assert rect.bottom - origin.y <= client.bottom + 1, (panel.CLASS, dpi, i)
        app.command(52)
        app.settings.hide()
        print('PASS v0.14 native: real window perching & tracking, care/treats, boss hotkey, debug overlay, multi-DPI panels')
    finally:
        if target and n.user.IsWindow(target):
            n.user.DestroyWindow(target)
        app.close()


if __name__ == '__main__':
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(V14Tests))
    if not result.wasSuccessful():
        sys.exit(1)
    if '--window' in sys.argv:
        window_checks()
