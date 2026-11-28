"""P1 acceptance: scene hysteresis, rolling quota, one-shot transitions and native UI."""
import ctypes as C
import base64
import hashlib
import math
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.scene import SceneState, covers_monitor, PRESETS
from src.action_scheduler import ActionScheduler, COSTS
from src.native_model import validate_config, save_config, load_config, Player
from src.behavior import Director
import test_native as native_regression


class P1Tests(unittest.TestCase):
    def test_fullscreen_enter_exit_have_separate_continuous_dwell(self):
        s = SceneState()
        s.observe(True, 0);s.observe(True, 1.9)
        self.assertFalse(s.fullscreen)
        self.assertTrue(s.observe(True, 2))
        s.observe(False, 3);s.observe(True, 4);s.observe(False, 5)
        s.observe(False, 7.9)
        self.assertTrue(s.fullscreen)
        self.assertTrue(s.observe(False, 8))
        self.assertFalse(s.fullscreen)

    def test_unknown_samples_do_not_false_exit_or_accumulate_dwell(self):
        s = SceneState()
        s.observe(True, 0);s.observe(None, 5);s.observe(True, 6)
        self.assertFalse(s.fullscreen)
        s.observe(True, 8);self.assertTrue(s.fullscreen)
        s.observe(False, 9);s.observe(None, 12);s.observe(False, 13)
        self.assertTrue(s.fullscreen)
        s.observe(False, 16);self.assertFalse(s.fullscreen)

    def test_disable_detection_preserves_manual_scene(self):
        s = SceneState();s.observe(True, 0);s.observe(True, 2)
        s.presentation = True
        s.observe(False, 3, enabled=False)
        self.assertFalse(s.fullscreen)
        self.assertEqual(s.reason, '演示勿扰')
        s.presentation = False
        self.assertFalse(s.quiet)

    def test_fullscreen_uses_monitor_bounds_including_negative_displays(self):
        self.assertTrue(covers_monitor((-1920,0,0,1080),(-1920,0,0,1080)))
        self.assertTrue(covers_monitor((-1921,-1,1920,1081),(-1920,0,0,1080)))
        self.assertFalse(covers_monitor((0,0,1920,1040),(0,0,1920,1080)))
        self.assertFalse(covers_monitor((0,0,0,0),(0,0,1920,1080)))

    def test_rolling_budget_over_one_hour_and_resume_cannot_bypass_cap(self):
        s = ActionScheduler({'walk':1,'random':2,'speech':3,'sleep':5},0,budget=6)
        started=[]
        for second in range(1,3601):
            scene='专注' if 100<=second<150 or 350<=second<400 else ''
            event=s.poll(second,scene)
            if event:
                s.record_started(event,second);started.append((second,COSTS[event]))
                self.assertLessEqual(sum(c for t,c in started if second-60<t<=second),6)
        self.assertGreater(len(started),100)
        self.assertTrue(all(b[0]-a[0]>=4 for a,b in zip(started,started[1:])))

    def test_budget_failure_drops_event_and_light_event_can_fit(self):
        s = ActionScheduler({'walk':1,'speech':1},0,budget=2)
        s.record_started('speech',0)
        self.assertIsNone(s.poll(1))  # four second spacing
        self.assertEqual(s.poll(4),'speech')
        s.record_started('speech',4)
        self.assertIsNone(s.poll(59))
        self.assertEqual(s.poll(60),'speech')
        self.assertTrue(any('预算不足' in e['reason'] for e in s.history))

    def test_rejected_start_does_not_charge_budget(self):
        s = ActionScheduler({'walk':1},0,budget=2)
        self.assertEqual(s.poll(1),'walk')
        self.assertEqual(s.budget_used(1),0)
        self.assertEqual(s.poll(2),'walk')
        s.record_started('walk',2)
        self.assertEqual(s.budget_used(2),2)
        self.assertIsNone(s.poll(3))

    def test_scene_settings_migrate_strictly_and_transients_are_not_saved(self):
        self.assertEqual(validate_config({'auto_budget':True})['auto_budget'],6)
        self.assertEqual(validate_config({'scene_mode':{}})['scene_mode'],'daily')
        self.assertTrue(validate_config({'fullscreen_dnd':1})['fullscreen_dnd'])
        self.assertEqual(validate_config({'animation_frequency':.25,'peek_interval':30})['scene_mode'],'custom')
        cfg=validate_config({'scene_mode':'quiet','auto_budget':2,'fullscreen_dnd':False,'dnd_hide_panel':False,'dnd_mute_sound':False})
        with tempfile.TemporaryDirectory(dir=ROOT/'runtime') as folder:
            path=Path(folder)/'config.json'
            save_config({**cfg,'presentation':True,'fullscreen':True},path)
            self.assertEqual(load_config(path),cfg)
            self.assertNotIn('presentation',load_config(path))

    def test_walk_and_sleep_single_play_include_exit_and_return_idle(self):
        for action in ('walk','sleep'):
            d=native_regression.BehaviorTests().make_director()
            self.assertTrue(d.request(action,once=True,now=0))
            self.assertEqual(d.player.action,action+'Enter')
            d.advance(.1);self.assertEqual(d.player.action,action);self.assertTrue(d.player.once)
            d.advance(.1);self.assertEqual(d.player.action,action+'Exit')
            d.advance(.1);self.assertEqual(d.player.action,'idle');self.assertFalse(d.player.once)
            self.assertIsNone(d.pending)

    def test_manual_interrupt_of_single_loop_still_exits(self):
        d=native_regression.BehaviorTests().make_director()
        d.request('sleep',once=True,now=0);d.advance(.1)
        self.assertTrue(d.request('happy',now=1))
        d.advance(.1);self.assertEqual(d.player.action,'sleepExit')
        d.advance(.1);self.assertEqual(d.player.action,'happy')
        d.advance(.1);self.assertEqual(d.player.action,'idle')

    def test_workbench_embeds_real_frames_and_provenance(self):
        from make_workbench import build_data
        data=build_data()
        self.assertEqual(len(data['clips']),19)
        self.assertEqual(sum(len(c['frames']) for c in data['clips']),99)
        self.assertEqual(data['reference'],'../reference_original.png')
        for clip in data['clips']:
            for frame in clip['frames']:
                self.assertEqual(frame['url'],f"../assets/{frame['name']}")
                content=(ROOT/'assets'/frame['name']).read_bytes()
                self.assertEqual(hashlib.sha256(content).hexdigest(),frame['sha256'])
                self.assertEqual(int.from_bytes(content[16:20],'big'),512)
                self.assertEqual(int.from_bytes(content[20:24],'big'),512)
        html_path=ROOT/'docs/动画验收工作台.html'
        html_text=html_path.read_text(encoding='utf-8')
        self.assertIn(data['revision'],html_text)
        self.assertLess(html_path.stat().st_size,100*1024)
        embedded=build_data(embed=True)
        first=embedded['clips'][0]['frames'][0]
        content=base64.b64decode(first['url'].split(',',1)[1])
        self.assertEqual(content,(ROOT/'assets'/first['name']).read_bytes())


def window_checks(hold=False):
    from src import native_api as n
    from src.native_app import PetApp
    n.bind(n.user,'SetProcessDpiAwarenessContext',n.W.BOOL,C.c_void_p)(C.c_void_p(-4))
    app=PetApp(test_mode=True)
    fullscreen=None
    def text(hwnd):
        buf=C.create_unicode_buffer(8192)
        n.user.SendMessageW(hwnd,0xD,len(buf),C.cast(buf,C.c_void_p).value)
        return buf.value
    try:
        app.clock_sound=False
        app.add_tray();assert app.tray
        with patch.object(n,'foreground_fullscreen',side_effect=OSError('display changed')):
            app.next_scene_check=0;app.update_scene(time.monotonic())
            assert not app.scene.quiet
        n.user.ShowWindow(app.hwnd,4)
        # Actual geometry, DWM bounds and ignored shell/own windows.
        area=app.displays[0]['bounds']
        fullscreen=n.checked(n.user.CreateWindowExW(0,'STATIC','PixelPet P1 test window',0x90000000,
            area[0],area[1],area[2]-area[0],area[3]-area[1],None,None,app.class_instance,None))
        with patch.object(n.user,'GetForegroundWindow',return_value=fullscreen), patch.object(n.kernel,'GetCurrentProcessId',return_value=0):
            assert n.foreground_fullscreen() is True
            work=app.displays[0]['work']
            n.user.SetWindowPos(fullscreen,None,work[0]+20,work[1]+20,600,400,0x14)
            assert n.foreground_fullscreen() is False
            n.user.ShowWindow(fullscreen,6)
            assert n.foreground_fullscreen() is False
            n.user.ShowWindow(fullscreen,4)
            n.user.SetWindowLongPtrW(fullscreen,-16,0x90C00000)
            n.user.SetWindowPos(fullscreen,None,area[0],area[1],area[2]-area[0],area[3]-area[1],0x34)
            assert n.foreground_fullscreen() is False, 'decorated maximized windows are not fullscreen'
        with patch.object(n.user,'GetForegroundWindow',return_value=app.hwnd):
            assert n.foreground_fullscreen() is None
        n.user.DestroyWindow(fullscreen);fullscreen=None
        app.command(12);panel=app.settings;panel.show_page('专注')
        initial=app.settings_values()
        n.user.SendMessageW(panel.controls[24],0xF1,0,0)
        panel.dispatch(panel.hwnd,0x111,101,0)
        assert app.fullscreen_dnd and app.settings_values()==initial
        app.set_scene_mode('quiet')
        assert app.scene_mode=='quiet' and app.animation_timing.frequency==.5
        app.set_scene_mode('daily')
        app.session.start(25);app.session.pause_resume()
        before=app.settings_values();remaining=app.session.remaining
        app.command(30)
        assert app.scene.quiet and app.session.remaining==remaining and app.session.paused
        assert math.isinf(app.player.cycle_intervals['idle']) and app.panel_suppressed
        assert not n.user.IsWindowVisible(app.overlay.hwnd)
        app.interact();app.overlay.update()
        assert n.user.IsWindowVisible(app.overlay.hwnd)
        app.manual_panel_until=0;app.overlay.update()
        assert not n.user.IsWindowVisible(app.overlay.hwnd)
        app.apply_settings({'dnd_hide_panel':False,'dnd_mute_sound':False})
        app.overlay.update();assert n.user.IsWindowVisible(app.overlay.hwnd)
        app.command(30)
        assert not app.scene.quiet and app.session.remaining==remaining and app.session.paused
        for key,value in before.items():
            if key not in ('dnd_hide_panel','dnd_mute_sound'):assert app.settings_values()[key]==value,key
        assert app.player.cycle_intervals['idle']==10
        # Fast window switching does not toggle; stable samples activate and recover.
        now=time.monotonic()
        app.update_scene(now,True,False);app.update_scene(now+1,False,False)
        assert not app.scene.quiet
        app.update_scene(now+2,True,False);app.update_scene(now+4,True,False)
        assert app.scene.fullscreen
        app.update_scene(now+5,False,False);app.update_scene(now+8,False,False)
        assert not app.scene.quiet and app.session.remaining==remaining
        # Timer progresses, no queued celebratory animation or bubble, independent mute switch.
        app.command(30);app.session.paused=False;app.session.phase='focus';app.session.deadline=time.monotonic()-1
        app.dnd_mute_sound=True;app.clock_sound=True
        with patch.object(n.user,'MessageBeep') as beep:
            app.tick();beep.assert_not_called()
        assert app.session.phase=='break' and app.pending_notice is None and app.bubble_until==0
        app.session.phase='focus';app.session.deadline=time.monotonic()-1;app.dnd_mute_sound=False
        with patch.object(n.user,'MessageBeep') as beep:
            app.tick();beep.assert_called_once()
        app.clock_sound=False;app.command(30);app.session.stop()
        # Manual gallery bypasses an exhausted automatic budget, never the Director.
        app.command(35);catalog=panel.catalog
        assert n.user.IsWindowVisible(catalog.hwnd) and n.user.IsWindowVisible(catalog.sprite)
        assert '内置动作' in text(catalog.controls[2])
        for action in catalog.actions:
            app.director.request('idle',Director.DRAG,force=True)
            app.scheduler.starts.clear();app.scheduler.record_started('walk',time.monotonic())
            app.scheduler.budget=2
            cfg=app.settings_values()
            assert app.queue_gallery_action(action),action
            for _ in range(250):app.director.advance(.1)
            assert app.player.action=='idle' and not app.director.pending,action
            assert app.settings_values()==cfg,action
        app.pressed=(0,0,app.x,app.y)
        assert not app.queue_gallery_action('happy') and app.gallery_request
        app.pressed=None
        assert app.run_gallery_action(time.monotonic())
        app.director.request('idle',Director.DRAG,force=True)
        app.pressed=(0,0,app.x,app.y);app.queue_gallery_action('happy');app.pressed=None
        assert not app.run_gallery_action(time.monotonic()+11) and not app.gallery_request
        # Native focus/Tab/Esc and layout at multiple logical DPIs.
        for p in (panel,catalog):
            if p is panel:p.show();p.show_page('专注')
            targets={h for h in p.controls.values() if n.user.IsWindowVisible(h) and n.user.GetWindowLongPtrW(h,-16)&0x10000}
            n.user.SetFocus(next(iter(targets)));seen={n.user.GetFocus()}
            for _ in range(len(targets)+2):
                msg=n.W.MSG(hWnd=n.user.GetFocus(),message=0x100,wParam=9,lParam=1)
                assert panel.handle_dialog_message(msg);seen.add(n.user.GetFocus())
            assert targets<=seen
            for dpi in (96,120,144,192):
                p.layout(n.work_area(app.x,app.y),dpi)
                client=n.W.RECT();n.user.GetClientRect(p.hwnd,C.byref(client))
                origin=n.W.POINT();n.user.ClientToScreen(p.hwnd,C.byref(origin))
                for i,h in p.controls.items():
                    rect=n.W.RECT();n.user.GetWindowRect(h,C.byref(rect))
                    assert rect.right-origin.x<=client.right and rect.bottom-origin.y<=client.bottom,(p.CLASS,i)
        app.command(29);assert '滚动 60 秒预算' in text(panel.status.controls[40])
        panel.hide()
        print('PASS P1 native: DWM fullscreen/work-area/own exclusion, draft/cancel, scene restoration, focus/mute/panel independence, all 8 one-shot actions, drag expiry, keyboard and DPI layouts')
        if hold:
            app.command(12);panel.show_page('专注');app.command(35)
            deadline=time.monotonic()+180
            message=n.W.MSG()
            while time.monotonic()<deadline and n.user.IsWindow(app.hwnd):
                while n.user.PeekMessageW(C.byref(message),None,0,0,1):
                    if panel.handle_dialog_message(message):continue
                    n.user.TranslateMessage(C.byref(message));n.user.DispatchMessageW(C.byref(message))
                time.sleep(.01)
    finally:
        if fullscreen:n.user.DestroyWindow(fullscreen)
        app.close()


if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(P1Tests))
    if not result.wasSuccessful():sys.exit(1)
    if '--window' in sys.argv:window_checks('--hold' in sys.argv)
