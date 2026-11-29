"""v0.12 acceptance: cartoon GDI+ speech bubble, calibrated anchors, opacity, wellness, autostart."""
import ctypes as C
import json
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.autostart import launch_command
from src.native_model import validate_config
from src.wellness import WellnessReminder


class V12Tests(unittest.TestCase):
    def test_opacity_and_wellness_config_validation(self):
        self.assertEqual(validate_config({})['opacity'], 1.0)
        self.assertEqual(validate_config({'opacity': 0.6})['opacity'], 0.6)
        self.assertEqual(validate_config({'opacity': 0.13})['opacity'], 1.0)
        self.assertEqual(validate_config({'opacity': True})['opacity'], 1.0)
        self.assertEqual(validate_config({'wellness_minutes': 45})['wellness_minutes'], 45)
        self.assertEqual(validate_config({'wellness_minutes': 17})['wellness_minutes'], 0)
        self.assertTrue(validate_config({'auto_start': True})['auto_start'])
        self.assertFalse(validate_config({'auto_start': 'yes'})['auto_start'])

    def test_wellness_reminder_alternates_and_drops_when_suppressed(self):
        w = WellnessReminder(30, now=0)
        self.assertIsNone(w.poll(1799))
        r1 = w.poll(1800)
        self.assertEqual(r1[0], 'water')
        # Suppressed at 3600 -> dropped, does NOT backlog at 3601.
        self.assertIsNone(w.poll(3600, suppressed=True))
        self.assertIsNone(w.poll(3601, suppressed=False))
        r2 = w.poll(5400)
        self.assertEqual(r2[0], 'stretch')
        w.configure(0, now=5400)
        self.assertIsNone(w.poll(99999))

    def test_calibrated_anchors_eliminate_transition_drift(self):
        meta = json.loads((ROOT / 'assets/frame_meta.json').read_text(encoding='utf-8-sig'))
        # walk and sleepEnter have per-frame calibrated anchors (not flat [256, 496]).
        walk_anchors = meta['walk']['anchors']
        self.assertTrue(any(ax > 280 for ax, _ in walk_anchors))
        sleep_enter = meta['sleepEnter']['anchors']
        self.assertTrue(any(ax > 290 for ax, _ in sleep_enter))
        # happy keeps fixed anchor [256, 496] to preserve jump arc.
        self.assertEqual(set(tuple(a) for a in meta['happy']['anchors']), {(256, 496)})

    def test_autostart_command_and_dynamic_asset_dirs(self):
        cmd = launch_command()
        self.assertIn('pet.py', cmd)
        sys.path.insert(0, str(ROOT / 'scripts'))
        from build_exe import asset_dirs
        dirs = asset_dirs()
        self.assertTrue({'idle', 'walk', 'peek', 'sitTransition'} <= set(dirs))


def window_checks():
    from src import native_api as n
    from src.native_app import PetApp

    n.bind(n.user, 'SetProcessDpiAwarenessContext', n.W.BOOL, C.c_void_p)(C.c_void_p(-4))
    app = PetApp(test_mode=True)
    try:
        n.user.ShowWindow(app.hwnd, 4)
        # 1. Cartoon layered speech bubble renders per-pixel alpha, is click-through, and fades out.
        app.say('这是一段用于验收卡通气泡自动换行的柔和提醒文字。')
        assert n.user.IsWindowVisible(app.bubble)
        style_ex = n.user.GetWindowLongPtrW(app.bubble, -20)
        assert (style_ex & 0x80000) and (style_ex & 0x20), 'bubble must be layered + click-through'
        surf = app.speech_bubble.painter.surface('测试', 1.0, False)
        pixels = C.string_at(surf.bits, surf.width * surf.height * 4)
        assert sum(a > 0 for a in pixels[3::4]) > 200
        assert pixels[3] == 0  # Transparent rounded corner.
        app.speech_bubble.update(app.speech_bubble.until + 1)
        assert not n.user.IsWindowVisible(app.bubble)

        # 2. Opacity commands update alpha render key cleanly.
        app.command(44)
        assert abs(app.opacity - 0.6) < 0.01 and app.last_render[6] == round(255 * 0.6)
        app.command(42)
        assert abs(app.opacity - 1.0) < 0.01 and app.last_render[6] == 255

        # 3. Unified Settings panel with opacity/wellness/autostart fits all DPIs.
        app.command(12)
        for page in app.settings.PAGES:
            app.settings.show_page(page)
            for dpi in (96, 120, 144, 192):
                app.settings.layout(n.work_area(app.x, app.y), dpi)
                client = n.W.RECT()
                n.user.GetClientRect(app.settings.hwnd, C.byref(client))
                origin = n.W.POINT()
                n.user.ClientToScreen(app.settings.hwnd, C.byref(origin))
                for i, h in app.settings.controls.items():
                    rect = n.W.RECT()
                    n.user.GetWindowRect(h, C.byref(rect))
                    assert rect.right - origin.x <= client.right + 1, (app.settings.CLASS, page, dpi, i)
                    assert rect.bottom - origin.y <= client.bottom + 1, (app.settings.CLASS, page, dpi, i)
        app.settings.hide()
        print('PASS v0.12 native: cartoon GDI+ speech bubble, opacity alpha, calibrated anchors, wellness, multi-DPI panels')
    finally:
        app.close()


if __name__ == '__main__':
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(V12Tests))
    if not result.wasSuccessful():
        sys.exit(1)
    if '--window' in sys.argv:
        window_checks()
