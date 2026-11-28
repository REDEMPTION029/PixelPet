"""v0.11 acceptance: action packs, notes/celebration, focus stats, proximity, variants, edge spots, updates."""
import ctypes as C
import io
import json
import math
import random
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.action_catalog import catalog_entries
from src.action_pack import CHARACTER_ID, MAX_FRAMES, PackError, PackStore, read_manifest, validate_manifest
from src.behavior import Director, FocusSession
from src.companion import Proximity, VariantPicker, cursor_ratio
from src.desktop_state import EdgeDock
from src.focus_stats import FocusStats, local_day
from src.native_model import Library, load_config, save_config, spot_key, validate_config
from src.notes import Celebration, MAX_NOTES, NoteStore
from src.updater import RELEASES_PAGE, backup_private_data, compare, describe, fetch_latest, parse_version

SAMPLE_PNG = ROOT / 'assets/idle/idle_01.png'
SAMPLE_PNG2 = ROOT / 'assets/adjustGlasses/adjustGlasses_04.png'
SAMPLE_SIT = ROOT / 'assets/sitTransition/sitTransition_04.png'


def make_pack_dir(folder, pack_id='companion-extra', version='1.0.0', actions=None, extra_files=()):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    frames = folder / 'frames'
    frames.mkdir(exist_ok=True)
    shutil.copy2(SAMPLE_PNG, frames / 'f1.png')
    shutil.copy2(SAMPLE_PNG2, frames / 'f2.png')
    shutil.copy2(SAMPLE_SIT, frames / 'sit.png')
    for name, data in extra_files:
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    if actions is None:
        actions = {
            'noticeLook': {'frames': ['frames/f1.png', 'frames/f2.png'], 'duration_ms': 180,
                           'loop': True, 'role': 'notice', 'label': '轻注视', 'note': '测试注视动作'},
            'studyEnter': {'frames': ['frames/f1.png', 'frames/sit.png'], 'duration_ms': 120,
                           'loop': False, 'next': 'studySit', 'label': '坐下准备'},
            'studySit': {'frames': ['frames/sit.png', 'frames/sit.png'], 'duration_ms': 300,
                         'loop': True, 'enter': 'studyEnter', 'exit': 'studyExit',
                         'role': 'focus_sit', 'label': '安静陪坐', 'note': '专注陪坐测试'},
            'studyExit': {'frames': ['frames/sit.png', 'frames/f1.png'], 'duration_ms': 120,
                          'loop': False, 'next': 'idle', 'label': '轻起立'},
            'winkVariant': {'frames': ['frames/f1.png', 'frames/f2.png'], 'duration_ms': 140,
                            'loop': False, 'next': 'idle', 'role': 'random', 'weight': 1,
                            'label': '稀有眨眼', 'note': '低频变体'},
        }
    manifest = {'format': 1, 'id': pack_id, 'name': '测试陪伴包', 'version': version,
                'character': CHARACTER_ID, 'description': '同人物数据扩展测试包', 'actions': actions}
    (folder / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return folder


def make_pack_zip(zip_path, folder, prefix=''):
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(Path(folder).rglob('*')):
            if path.is_file():
                arc = (prefix + path.relative_to(folder).as_posix()).lstrip('/')
                archive.write(path, arc)
    return zip_path


class FakeImaging:
    def decode(self, path):
        raw = Path(path).read_bytes()
        if not raw.startswith(b'\x89PNG\r\n\x1a\n'):
            raise RuntimeError('not png')
        return 512, 512, b'\x00' * (512 * 512 * 4)


class V11Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT / 'runtime')
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_action_pack_zip_validation_no_scripts_rollback_and_isolation(self):
        builtin = ('idle', 'walk', 'happy', 'adjustGlasses', 'sleep', 'peek')
        store = PackStore(self.dir / 'packs', builtin)
        src_v1 = make_pack_dir(self.dir / 'src_v1', version='1.0.0',
                               extra_files=[('evil.py', b'raise RuntimeError("never run")')])
        z1 = make_pack_zip(self.dir / 'pack_v1.zip', src_v1, prefix='bundle/')
        m1 = store.install(z1)
        self.assertEqual(m1['version'], '1.0.0')
        # Scripts inside ZIP are never extracted.
        self.assertFalse((store.root / 'companion-extra' / 'evil.py').exists())

        # Bad packs fail without modifying the installed v1 pack.
        bad_zip = self.dir / 'bad.zip'
        with zipfile.ZipFile(bad_zip, 'w') as zf:
            zf.writestr('manifest.json', json.dumps({'format': 1, 'id': 'companion-extra', 'name': '坏包',
                                                     'version': '9.9.9', 'character': 'other-girl', 'actions': {}}))
        with self.assertRaises(PackError):
            store.install(bad_zip)
        self.assertEqual(read_manifest(store.root / 'companion-extra', builtin)['version'], '1.0.0')

        # Path traversal, replacing built-in without opt-in, unknown transition target, budget limit.
        bad_dir = self.dir / 'bad_dir'
        bad_dir.mkdir()
        (bad_dir / 'manifest.json').write_text(json.dumps({
            'format': 1, 'id': 'bad-path', 'name': '越界', 'version': '1.0', 'character': CHARACTER_ID,
            'actions': {'a': {'frames': ['../outside.png'], 'duration_ms': 100}}
        }), encoding='utf-8')
        with self.assertRaises(PackError):
            read_manifest(bad_dir, builtin)

        dup_dir = make_pack_dir(self.dir / 'dup_dir', pack_id='dup-builtin',
                                actions={'idle': {'frames': ['frames/f1.png'], 'duration_ms': 100}})
        with self.assertRaises(PackError):
            read_manifest(dup_dir, builtin)

        bad_ref = make_pack_dir(self.dir / 'bad_ref', pack_id='bad-ref',
                                actions={'demo': {'frames': ['frames/f1.png'], 'duration_ms': 100, 'next': 'ghost'}})
        with self.assertRaises(PackError):
            read_manifest(bad_ref, builtin)

        # Upgrade to v2.0.0 then roll back to v1.0.0.
        src_v2 = make_pack_dir(self.dir / 'src_v2', version='2.0.0')
        self.assertEqual(store.install(src_v2)['version'], '2.0.0')
        self.assertTrue(store.restore_previous('companion-extra'))
        self.assertEqual(read_manifest(store.root / 'companion-extra', builtin)['version'], '1.0.0')

        # Library merges valid pack and isolates a corrupt enabled pack without losing built-ins.
        manifests, errs = store.load_enabled(['companion-extra'])
        self.assertFalse(errs)
        lib = Library(FakeImaging(), packs=manifests)
        self.assertIn('studySit', lib.frames)
        self.assertEqual(lib.role('focus_sit'), ['studySit'])
        self.assertEqual(lib.role('notice'), ['noticeLook'])
        self.assertEqual(lib.role('random'), ['winkVariant'])
        self.assertIn('测试陪伴包 v1.0.0', catalog_entries(lib)['studySit']['source'])

        # Corrupt a frame after install -> Library keeps built-ins, records pack_errors.
        (store.root / 'companion-extra/frames/sit.png').write_bytes(b'corrupted')
        broken_lib = Library(FakeImaging(), packs=manifests)
        self.assertIn('companion-extra', broken_lib.pack_errors)
        self.assertIn('idle', broken_lib.frames)
        self.assertNotIn('studySit', broken_lib.frames)

    def test_notes_persistence_and_celebration_cooldown_and_degradation(self):
        path = self.dir / 'notes.json'
        store = NoteStore(path)
        self.assertFalse(store.add('   ')[0])
        self.assertFalse(store.add('x' * 61)[0])
        for i in range(MAX_NOTES):
            self.assertTrue(store.add(f'任务 {i}')[0])
        self.assertFalse(store.add('超出限制')[0])
        self.assertTrue(store.complete(0))
        self.assertFalse(store.complete(0))  # No duplicate completion event.
        self.assertEqual(store.open_count, MAX_NOTES - 1)
        self.assertTrue(store.reopen(0))
        self.assertTrue(store.remove(MAX_NOTES - 1))

        reloaded = NoteStore(path)
        self.assertEqual(len(reloaded.notes), MAX_NOTES - 1)
        self.assertEqual(reloaded.notes[0]['text'], '任务 0')

        now = [100.0]
        c = Celebration(cooldown=20, clock=lambda: now[0])
        self.assertEqual(c.decide(scene_quiet=True), 'silent')
        self.assertEqual(c.decide(), 'happy')
        now[0] = 105.0
        self.assertEqual(c.decide(), 'bubble')  # Within cooldown -> no animation spam.
        now[0] = 125.0
        self.assertEqual(c.decide(focusing=True), 'bubble')
        now[0] = 150.0
        self.assertEqual(c.decide(reduced=True), 'bubble')
        now[0] = 175.0
        self.assertEqual(c.decide(), 'happy')

    def test_focus_stats_excludes_pauses_is_idempotent_and_splits_days(self):
        now = [1000.0]
        session = FocusSession(clock=lambda: now[0])
        session.start(25, 5)
        now[0] += 300  # 5 min focused
        session.pause_resume()
        now[0] += 600  # 10 min paused -> must NOT count
        self.assertEqual(session.focused_seconds(), 300)

        stats = FocusStats(self.dir / 'focus_stats.json')
        day1 = time.mktime((2026, 11, 22, 23, 55, 0, 0, 0, -1))
        day2 = time.mktime((2026, 11, 23, 0, 10, 0, 0, -1, -1))
        self.assertTrue(stats.credit('s1', 'focus', 1500, wall=day1))
        self.assertFalse(stats.credit('s1', 'focus', 1500, wall=day1))  # Crash/restore idempotent.
        self.assertFalse(stats.credit('s1', 'partial', 300, wall=day1))  # Cannot double-credit focus+partial.
        self.assertFalse(stats.credit('s2', 'partial', 45, wall=day2))  # < 60s ignored.
        self.assertTrue(stats.credit('s2', 'partial', 300, wall=day2))
        self.assertTrue(stats.credit('s1', 'break', wall=day2))
        self.assertEqual(stats.days[local_day(day1)]['focus_seconds'], 1500)
        self.assertEqual(stats.days[local_day(day1)]['completed'], 1)
        self.assertEqual(stats.days[local_day(day2)]['focus_seconds'], 300)
        self.assertEqual(stats.days[local_day(day2)]['stopped'], 1)
        self.assertEqual(stats.days[local_day(day2)]['breaks'], 1)
        self.assertIn('专注 5 分钟', stats.summary(wall=day2))

        # Offline expiration across restart produces offline_events once.
        snap = session.snapshot(wall_time=day1)
        snap['paused'] = False
        restored = FocusSession(clock=lambda: now[0])
        self.assertTrue(restored.restore(snap, wall_time=day1 + 2000))
        self.assertEqual(restored.offline_events, ['focus_done', 'break_done'])

        # Clear persists cleanly.
        stats.clear()
        self.assertEqual(FocusStats(self.dir / 'focus_stats.json').days, {})

    def test_proximity_hysteresis_cooldown_and_suppression(self):
        p = Proximity(enter_ratio=.75, exit_ratio=1.1, enter_seconds=2, exit_seconds=3, cooldown=8)
        # Oscillating across the boundary never triggers.
        self.assertIsNone(p.update(.6, 0.0, side='right'))
        self.assertIsNone(p.update(.9, 1.5, side='right'))
        self.assertIsNone(p.update(.6, 2.5, side='right'))
        self.assertFalse(p.active)
        # Continuous 2s near -> enter.
        self.assertEqual(p.update(.6, 4.5, side='right'), 'enter')
        self.assertTrue(p.active)
        # Brief far excursion < 3s does not exit.
        self.assertIsNone(p.update(1.3, 5.0))
        self.assertIsNone(p.update(.9, 7.0))
        self.assertTrue(p.active)
        # Continuous 3s far -> exit + 8s cooldown.
        self.assertIsNone(p.update(1.3, 8.0))
        self.assertEqual(p.update(1.3, 11.0), 'exit')
        self.assertFalse(p.active)
        # Inside 8s cooldown -> cannot re-enter.
        self.assertIsNone(p.update(.5, 14.0))
        self.assertIsNone(p.update(.5, 18.0))
        # After cooldown (11 + 8 = 19) + 2s dwell -> enters again.
        self.assertIsNone(p.update(.5, 19.0))
        self.assertEqual(p.update(.5, 21.0), 'enter')
        # Suppression (focus/fullscreen/docked) exits immediately.
        self.assertEqual(p.update(.5, 22.0, allowed=False), 'exit')
        ratio, side = cursor_ratio((300, 100), 100, 100, 200, 200)
        self.assertGreater(ratio, 0)
        self.assertEqual(side, 'right')

    def test_variant_picker_seeded_and_never_three_in_a_row(self):
        picker1 = VariantPicker(random.Random(42))
        picker2 = VariantPicker(random.Random(42))
        weights = {'adjustGlasses': 3, 'happy': 3, 'rareWink': 1}
        seq1 = [picker1.pick(weights) for _ in range(400)]
        seq2 = [picker2.pick(weights) for _ in range(400)]
        self.assertEqual(seq1, seq2)
        for a, b, c in zip(seq1, seq1[1:], seq1[2:]):
            self.assertFalse(a == b == c, f'Repeated 3x: {a}')
        self.assertLess(seq1.count('rareWink'), seq1.count('adjustGlasses'))

    def test_edge_spots_and_config_roundtrip(self):
        k = spot_key((0, 0, 1920, 1040))
        raw = {'mouse_react': False, 'dock_click_notes': False, 'action_packs': ['pack_a', 'BAD!'],
               'edge_spots': {k: {'side': 'left', 'y': 220}, 'bad': {'side': 'top', 'y': 10}},
               'docked_on': k}
        cfg = validate_config(raw)
        self.assertFalse(cfg['mouse_react'])
        self.assertFalse(cfg['dock_click_notes'])
        self.assertEqual(cfg['action_packs'], ['pack_a'])
        self.assertEqual(cfg['edge_spots'], {k: {'side': 'left', 'y': 220}})
        self.assertEqual(cfg['docked_on'], k)
        path = self.dir / 'config.json'
        save_config(cfg, path)
        self.assertEqual(load_config(path), cfg)
        dock = EdgeDock()
        dock.begin('left', (0, 0, 1920, 1040), 10, 200, 256, .5, grip_x=180)
        self.assertEqual(dock.goal, -90)

    def test_updater_version_compare_offline_and_private_backup(self):
        self.assertEqual(parse_version('v0.11.0'), (0, 11, 0))
        self.assertEqual(compare('0.10.0', 'v0.11.0'), -1)
        self.assertEqual(compare('0.11.0', 'v0.11.0'), 0)
        self.assertEqual(compare('0.12.0', 'v0.11.0'), 1)
        self.assertIsNone(compare('0.11.0', 'draft'))

        payload = json.dumps({'tag_name': 'v0.12.0', 'name': 'v0.12.0', 'body': '更新说明',
                              'html_url': 'https://evil.example/x',
                              'assets': [{'name': 'PixelPet-v0.12.0.exe', 'size': 100}]}).encode('utf-8')
        result = fetch_latest(opener=lambda req, timeout=8: io.BytesIO(payload))
        self.assertEqual(result['url'], RELEASES_PAGE)
        self.assertIn('发现新版本 v0.12.0', describe('0.11.0', result))
        self.assertIn('SHA256SUMS.txt', describe('0.11.0', result))
        self.assertIn('离线时一切功能照常使用', describe('0.11.0', OSError('offline')))

        data = self.dir / 'private_data'
        data.mkdir()
        (data / 'config.json').write_text('{}', encoding='utf-8')
        (data / 'notes.json').write_text('{"version":1,"notes":[]}', encoding='utf-8')
        (data / 'packs/demo').mkdir(parents=True)
        (data / 'packs/demo/manifest.json').write_text('{}', encoding='utf-8')
        (data / 'packs/.staging-1').mkdir(parents=True)
        (data / 'packs/.staging-1/skip.txt').write_text('x', encoding='utf-8')
        archive, count = backup_private_data(data)
        self.assertEqual(count, 3)
        with zipfile.ZipFile(archive) as zf:
            names = set(zf.namelist())
            self.assertEqual(names, {'config.json', 'notes.json', 'packs/demo/manifest.json'})


def window_checks():
    from src import native_api as n
    from src.native_app import PetApp

    n.bind(n.user, 'SetProcessDpiAwarenessContext', n.W.BOOL, C.c_void_p)(C.c_void_p(-4))
    tmp = tempfile.TemporaryDirectory(dir=ROOT / 'runtime')
    work = Path(tmp.name)
    app = PetApp(test_mode=True)
    app.clock_sound = False
    app.pack_store = PackStore(work / 'packs', app.pack_store.builtin)
    app.notes = NoteStore(work / 'notes.json')
    app.stats = FocusStats(work / 'focus_stats.json')

    def text(hwnd):
        buf = C.create_unicode_buffer(8192)
        n.user.SendMessageW(hwnd, 0x0D, len(buf), C.cast(buf, C.c_void_p).value)
        return buf.value

    def check_panel_layout_and_tab(host, panel):
        targets = {h for h in panel.controls.values()
                   if n.user.IsWindowVisible(h) and n.user.GetWindowLongPtrW(h, -16) & 0x10000}
        if targets:
            n.user.SetFocus(next(iter(targets)))
            seen = {n.user.GetFocus()}
            for _ in range(len(targets) + 3):
                msg = n.W.MSG(hWnd=n.user.GetFocus(), message=0x100, wParam=9, lParam=1)
                assert host.handle_dialog_message(msg), panel.CLASS
                seen.add(n.user.GetFocus())
            assert targets <= seen, (panel.CLASS, targets - seen)
        for dpi in (96, 120, 144, 192):
            panel.layout(n.work_area(app.x, app.y), dpi)
            client = n.W.RECT()
            n.user.GetClientRect(panel.hwnd, C.byref(client))
            origin = n.W.POINT()
            n.user.ClientToScreen(panel.hwnd, C.byref(origin))
            for i, h in panel.controls.items():
                rect = n.W.RECT()
                n.user.GetWindowRect(h, C.byref(rect))
                assert rect.right - origin.x <= client.right + 1, (panel.CLASS, dpi, i, rect.right - origin.x, client.right)
                assert rect.bottom - origin.y <= client.bottom + 1, (panel.CLASS, dpi, i, rect.bottom - origin.y, client.bottom)

    try:
        n.user.ShowWindow(app.hwnd, 4)
        # 1. Action pack import/enable/roles (focus_sit + notice + random) + bad pack safety.
        bad = work / 'broken.zip'
        bad.write_bytes(b'not a zip')
        ok, msg = app.import_action_pack(bad)
        assert not ok and '原人物未改动' in msg and len(app.library.frames) == 19

        src = make_pack_dir(work / 'pack_src', pack_id='extra-pack', version='1.0.0')
        pack_zip = make_pack_zip(work / 'extra-pack.zip', src)
        ok, _ = app.import_action_pack(pack_zip)
        assert ok
        ok, _ = app.toggle_action_pack('extra-pack')
        assert ok and 'studySit' in app.library.frames and 'noticeLook' in app.library.frames

        # Catalog shows pack actions with version source and plays them once.
        app.command(35)
        catalog = app.settings.catalog
        assert 'studySit' in catalog.actions and '测试陪伴包' in catalog.entries['studySit']['source']
        assert app.queue_gallery_action('winkVariant')
        for _ in range(100):
            app.director.advance(.1)
        assert app.player.action == 'idle'
        catalog.hide()

        # 2. Focus sit enters after adjustGlasses during focus, exits on stop, credits stats.
        app.begin_focus(25)
        assert app.player.action == 'adjustGlasses'
        for _ in range(30):
            app.director.advance(.1)
        assert app.player.action == 'idle'
        app.last_tick = time.monotonic()
        app.tick()
        assert app.player.action == 'studyEnter'
        for _ in range(20):
            app.director.advance(.1)
        assert app.player.action == 'studySit'
        app.session.deadline -= 180  # 3 minutes focused
        app.command(17)
        assert app.player.action == 'studyExit'
        for _ in range(20):
            app.director.advance(.1)
        assert app.player.action == 'idle'
        assert app.stats.today()['focus_seconds'] >= 175 and app.stats.today()['stopped'] == 1

        # 3. Mouse proximity uses notice pack when idle, returns to idle on exit, never alters edge gaze.
        now = time.monotonic() + 100
        cx, cy = round(app.x + app.width / 2), round(app.y + app.height * .45)
        app.update_proximity(now, (cx + 10, cy), sample=False)
        app.update_proximity(now + 2.1, (cx + 10, cy), sample=False)
        assert app.player.action == 'noticeLook'
        app.update_proximity(now + 3.0, (cx + 1000, cy), sample=False)
        app.update_proximity(now + 6.1, (cx + 1000, cy), sample=False)
        assert app.player.action == 'idle'

        # 4. Edge station: dock saves per-monitor spot, click expands notes without undocking, drag undocks, unplug recovers.
        app.x = n.work_area(app.x, app.y)[0]
        assert app.dock_if_near_edge() and app.edge.side == 'left' and app.docked_on in app.edge_spots
        # Proximity must NOT trigger or change flip while docked.
        flip_before = app.flip
        app.update_proximity(now + 30.0, (cx, cy), sample=False)
        app.update_proximity(now + 33.0, (cx, cy), sample=False)
        assert app.player.action == 'peek' and app.flip == flip_before
        # Click while docked keeps peek at edge and opens notes popup.
        app._message(app.hwnd, 0x201, 0, 0)
        app._message(app.hwnd, 0x202, 0, 0)
        assert app.edge.side == 'left' and app.player.action == 'peek'
        assert app.settings.notes and n.user.IsWindowVisible(app.settings.notes.hwnd)

        # 5. Notes add + complete triggers happy celebration; second quick complete downgrades (cooldown); hiding pet hides notes.
        notes_panel = app.settings.notes
        n.user.SetWindowTextW(notes_panel.controls[41], '提交代码')
        notes_panel.dispatch(notes_panel.hwnd, 0x111, 104, 0)
        n.user.SetWindowTextW(notes_panel.controls[41], '整理桌面')
        notes_panel.dispatch(notes_panel.hwnd, 0x111, 104, 0)
        assert len(app.notes.notes) == 2
        app.undock()
        n.user.SendMessageW(notes_panel.controls[42], 0x186, 0, 0)
        notes_panel.dispatch(notes_panel.hwnd, 0x111, 105, 0)
        assert app.player.action == 'happy'
        app.director.request('idle', Director.DRAG, force=True)
        n.user.SendMessageW(notes_panel.controls[42], 0x186, 1, 0)
        notes_panel.dispatch(notes_panel.hwnd, 0x111, 105, 0)
        assert app.player.action == 'idle'  # Cooldown downgraded second celebration to bubble.
        app.toggle_visible()
        assert not n.user.IsWindowVisible(notes_panel.hwnd)
        app.toggle_visible()

        # Monitor disconnect fallback for saved edge spot.
        app.docked_on = '99999,0,101000,1080'
        app.edge_spots[app.docked_on] = {'side': 'right', 'y': 200}
        assert not app.restore_edge_spot() and app.docked_on is None

        # Disabling pack while idle/active keeps app clean and restores 13 built-in actions.
        ok, _ = app.toggle_action_pack('extra-pack')
        assert ok and len(app.library.frames) == 19

        # 6. All native dialogs: Tab reachability + 96/120/144/192 DPI layout bounds.
        app.command(12)
        for page in app.settings.PAGES:
            app.settings.show_page(page)
            check_panel_layout_and_tab(app.settings, app.settings)
        app.settings.show_advanced()
        check_panel_layout_and_tab(app.settings, app.settings.advanced)
        n.user.SendMessageW(app.settings.advanced.controls[29], 0xF1, 0, 0)
        app.settings.advanced.dispatch(app.settings.advanced.hwnd, 0x111, 101, 0)
        assert app.mouse_react  # Cancel in advanced dialog discards draft.
        app.settings.show_advanced()
        n.user.SendMessageW(app.settings.advanced.controls[29], 0xF1, 0, 0)
        app.settings.advanced.dispatch(app.settings.advanced.hwnd, 0x111, 100, 0)
        assert not app.mouse_react
        app.apply_settings({'mouse_react': True})
        app.command(37)
        check_panel_layout_and_tab(app.settings, app.settings.notes)
        app.command(38)
        assert '专注' in text(app.settings.stats.controls[40])
        check_panel_layout_and_tab(app.settings, app.settings.stats)
        app.settings.stats.dispatch(app.settings.stats.hwnd, 0x111, 105, 0)
        assert app.settings.stats.confirm_clear
        app.settings.stats.dispatch(app.settings.stats.hwnd, 0x111, 105, 0)
        assert not app.stats.days
        app.command(39)
        check_panel_layout_and_tab(app.settings, app.settings.packs)
        app.command(41)
        app.settings.updater.apply_check_result(OSError('offline'))
        assert '离线时一切功能照常使用' in text(app.settings.updater.controls[40])
        check_panel_layout_and_tab(app.settings, app.settings.updater)
        app.command(35)
        check_panel_layout_and_tab(app.settings, app.settings.catalog)
        app.settings.hide()
        print('PASS v0.11 native: packs, focus_sit, proximity, edge station, notes/celebration, stats, updater, keyboard & multi-DPI layouts')
    finally:
        app.close()
        tmp.cleanup()


if __name__ == '__main__':
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(V11Tests))
    if not result.wasSuccessful():
        sys.exit(1)
    if '--window' in sys.argv:
        window_checks()
