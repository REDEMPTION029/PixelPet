"""v0.13 acceptance: new built-in focusSit, notice, drinkTea, wave sprites & transitions."""
import ctypes as C
import json
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.action_catalog import CATALOG
from src.behavior import Director


class V13Tests(unittest.TestCase):
    def test_new_builtin_actions_present_in_manifest_and_catalog(self):
        meta = json.loads((ROOT / 'assets/frame_meta.json').read_text(encoding='utf-8-sig'))
        for action in ('focusSit', 'focusSitEnter', 'focusSitExit', 'notice', 'drinkTea', 'wave'):
            self.assertIn(action, meta)
        for action in ('focusSit', 'notice', 'drinkTea', 'wave'):
            self.assertIn(action, CATALOG)
            files = sorted((ROOT / 'assets' / action).glob(f'{action}_[0-9][0-9].png'))
            self.assertEqual(len(files), 4)
            for path in files:
                head = path.read_bytes()[:24]
                self.assertTrue(head.startswith(b'\x89PNG\r\n\x1a\n'))
                self.assertEqual(int.from_bytes(head[16:20], 'big'), 512)
                self.assertEqual(int.from_bytes(head[20:24], 'big'), 512)


def window_checks():
    from src import native_api as n
    from src.native_app import PetApp

    n.bind(n.user, 'SetProcessDpiAwarenessContext', n.W.BOOL, C.c_void_p)(C.c_void_p(-4))
    app = PetApp(test_mode=True)
    app.clock_sound = False
    try:
        n.user.ShowWindow(app.hwnd, 4)
        # 1. Built-in focusSit enters smoothly after adjustGlasses during focus and exits on stop.
        app.begin_focus(25)
        assert app.player.action == 'adjustGlasses'
        for _ in range(30):
            app.director.advance(.1)
        assert app.player.action == 'idle'
        app.last_tick = time.monotonic()
        app.tick()
        assert app.player.action == 'focusSitEnter'
        for _ in range(25):
            app.director.advance(.1)
        assert app.player.action == 'focusSit'
        app.command(17)
        assert app.player.action == 'focusSitExit'
        for _ in range(25):
            app.director.advance(.1)
        assert app.player.action == 'idle'

        # 2. Built-in notice reacts to cursor dwell & direction without needing an external pack.
        now = time.monotonic() + 200
        cx, cy = round(app.x + app.width / 2), round(app.y + app.height * .45)
        app.update_proximity(now, (cx + 15, cy), sample=False)
        app.update_proximity(now + 2.1, (cx + 15, cy), sample=False)
        assert app.player.action == 'notice' and not app.flip
        app.update_proximity(now + 3.0, (cx + 900, cy), sample=False)
        app.update_proximity(now + 6.1, (cx + 900, cy), sample=False)
        assert app.player.action == 'idle'

        # 3. Built-in drinkTea & wave play cleanly via commands and return to idle.
        for cmd, name in ((46, 'drinkTea'), (47, 'wave')):
            app.director.last_user = -1e9
            app.command(cmd)
            assert app.player.action == name
            for _ in range(40):
                app.director.advance(.1)
            assert app.player.action == 'idle'

        # 4. Action catalog includes all 12 built-in groups and renders every new clip cleanly.
        app.command(35)
        assert len(app.settings.catalog.actions) == 12
        app.settings.hide()
        print('PASS v0.13 native: built-in focusSit enter/loop/exit, notice cursor gaze, drinkTea, wave, 12-action catalog')
    finally:
        app.close()


if __name__ == '__main__':
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(V13Tests))
    if not result.wasSuccessful():
        sys.exit(1)
    if '--window' in sys.argv:
        window_checks()
