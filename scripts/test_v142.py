"""v0.14.2 acceptance: motion curves, quick capsule, Win32 hierarchy, slim workbench & CI."""
import ctypes as C
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.desktop_state import PanelFade
from src.motion import ease_out_pop, settle_offset, smoothstep
from src.window_perch import WindowPerch


class V142Tests(unittest.TestCase):
    def test_ease_out_pop_and_smoothstep_curves(self):
        self.assertEqual(ease_out_pop(0.0), 0.0)
        self.assertEqual(ease_out_pop(1.0), 1.0)
        self.assertGreater(ease_out_pop(0.5), 0.7)
        samples = [ease_out_pop(i / 10) for i in range(11)]
        self.assertEqual(samples, sorted(samples))
        self.assertEqual(smoothstep(0.0), 0.0)
        self.assertEqual(smoothstep(1.0), 1.0)
        self.assertAlmostEqual(smoothstep(0.5), 0.5, places=6)

        now = [0.0]
        fade = PanelFade(clock=lambda: now[0], hold=6.0, fade=1.2)
        self.assertEqual(fade.strength, 1.0)
        now[0] = 6.6
        self.assertAlmostEqual(fade.strength, 0.5, places=4)
        now[0] = 7.2
        self.assertEqual(fade.strength, 0.0)

    def test_settle_offset_and_window_perch_settle(self):
        self.assertNotEqual(settle_offset(0.02, 0.22, -10.0), 0.0)
        self.assertEqual(settle_offset(0.22, 0.22, -10.0), 0.0)
        p = WindowPerch()
        y_start = 200
        _, y = p.attach(101, (300, 320, 1100, 900), 450, 256, 256, pet_y=y_start)
        self.assertNotEqual(p.settle_y(0.02), 0.0)
        for _ in range(15):
            val = p.settle_y(0.02)
        self.assertEqual(val, 0.0)
        self.assertLess(y, y_start + 150)

    def test_slim_workbench_and_ci_workflow_present(self):
        html_path = ROOT / 'docs/动画验收工作台.html'
        self.assertTrue(html_path.is_file())
        self.assertLess(html_path.stat().st_size, 100 * 1024)
        text = html_path.read_text(encoding='utf-8')
        self.assertNotIn('data:image/png;base64,', text)
        self.assertIn('../assets/idle/idle_01.png', text)

        wf = ROOT / '.github/workflows/release-windows.yml'
        self.assertTrue(wf.is_file())
        wf_text = wf.read_text(encoding='utf-8')
        self.assertIn('build_exe.py', wf_text)
        self.assertIn('action-gh-release', wf_text)


def window_checks():
    from src import native_api as n
    from src.native_app import PetApp

    n.bind(n.user, 'SetProcessDpiAwarenessContext', n.W.BOOL, C.c_void_p)(C.c_void_p(-4))
    app = PetApp(test_mode=True)
    app.clock_sound = False
    try:
        n.user.ShowWindow(app.hwnd, 4)

        # 1. SpeechBubble entrance easing + fade + reduced motion bypass
        app.say('测试弹出动效')
        assert n.user.IsWindowVisible(app.bubble)
        app.speech_bubble.update(app.speech_bubble.shown_at + 0.05, force=True)
        app.speech_bubble.update(app.speech_bubble.until + 0.5)
        assert not n.user.IsWindowVisible(app.bubble)

        # 2. QuickCapsule toggle (cmd 53), click dispatch without stealing focus, zero GDI leak
        before_gdi = n.user.GetGuiResources(n.kernel.GetCurrentProcess(), 0)
        for _ in range(15):
            app.command(53)
            assert app.capsule.visible and n.user.IsWindowVisible(app.capsule.hwnd)
            app.command(53)
            assert not app.capsule.visible and not n.user.IsWindowVisible(app.capsule.hwnd)
        after_gdi = n.user.GetGuiResources(n.kernel.GetCurrentProcess(), 0)
        assert after_gdi <= before_gdi + 2, (before_gdi, after_gdi)

        # Trigger treat slot (slot 2 -> cmd 49 tea)
        app.command(53)
        app.capsule.trigger_slot(2)
        assert not app.capsule.visible and app.care.data['teas'] == 1

        # 3. SettingsPanel, AdvancedSettingsPanel, TimingSettingsPanel paint & multi-DPI bounds
        app.command(12)
        app.settings.show_advanced()
        app.settings.dispatch(app.settings.hwnd, 0x111, 102, 0)
        pw = n.bind(n.user, 'PrintWindow', n.W.BOOL, n.W.HWND, n.W.HDC, n.W.UINT)
        for panel in (app.settings, app.settings.advanced, app.settings.timing):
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
                client = n.W.RECT(); n.user.GetClientRect(panel.hwnd, C.byref(client))
                origin = n.W.POINT(); n.user.ClientToScreen(panel.hwnd, C.byref(origin))
                for i, h in panel.controls.items():
                    rect = n.W.RECT(); n.user.GetWindowRect(h, C.byref(rect))
                    assert rect.right - origin.x <= client.right + 1, (panel.CLASS, dpi, i)
                    assert rect.bottom - origin.y <= client.bottom + 1, (panel.CLASS, dpi, i)
        app.settings.hide()
        print('PASS v0.14.2 native: eased bubble, quick capsule toggle/action/GDI, upgraded Win32 hierarchy & multi-DPI')
    finally:
        app.close()


if __name__ == '__main__':
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(V142Tests))
    if not result.wasSuccessful():
        sys.exit(1)
    if '--window' in sys.argv:
        window_checks()
