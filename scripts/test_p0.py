"""P0 regression cases: deadlines, draft semantics and real Windows recovery."""
import ctypes as C
import math
from pathlib import Path
import sys
import tempfile
import time
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from src.action_scheduler import ActionScheduler
from src.animation_timing import AnimationTiming,FREQUENCIES,INTERVAL_CHOICES
from src.native_model import validate_config,save_config,load_config


class P0Tests(unittest.TestCase):
    def test_no_event_backlog_after_suppression_or_sleep(self):
        s=ActionScheduler({'walk':10,'random':45,'sleep':180,'speech':75},0)
        self.assertIsNone(s.poll(1,'正在专注'))
        self.assertIsNone(s.poll(200,'正在专注'))
        self.assertTrue(any('随机动作'==x['kind'] and '不补播' in x['reason'] for x in s.history))
        self.assertIsNone(s.poll(201))
        self.assertIsNone(s.poll(210))
        self.assertEqual(s.poll(211),'walk')
        self.assertIsNone(s.poll(211.1))

    def test_simultaneous_due_events_only_pick_one(self):
        s=ActionScheduler({'walk':10,'random':10,'sleep':10,'speech':10},0)
        self.assertEqual(s.poll(10),'walk')
        self.assertIsNone(s.poll(10.001))
        self.assertEqual(set(s.deadlines.values()),{20})

    def test_busy_and_disabled_events_are_consumed_without_queue(self):
        s=ActionScheduler({'walk':10,'random':45},0)
        self.assertIsNone(s.poll(60,blockers={'walk':'动作播放中','random':'用户已关闭'}))
        self.assertIsNone(s.poll(60.1))
        self.assertEqual(s.poll(70),'walk')
        for i in range(100):s.note('状态',str(i),i)
        self.assertEqual(len(s.history),30)

    def test_manual_reset_and_disabled_deadlines(self):
        s=ActionScheduler({'walk':10,'random':math.inf},0)
        s.reset(9)
        self.assertIsNone(s.poll(10))
        self.assertEqual(s.poll(19),'walk')
        self.assertTrue(math.isinf(s.deadlines['random']))

    def test_timing_ui_reports_cycle_minimum_and_pause_reason(self):
        cfg=validate_config({'peek_interval':10,'animation_frequency':.5})
        t=AnimationTiming(cfg)
        self.assertEqual(t.delay('peek'),20)
        self.assertIn('20 秒一轮',t.describe('peek',{'frame_durations_ms':[1800,110,1500]}))
        self.assertIn('18.39',t.describe('peek',{'frame_durations_ms':[1800,110,1500]}))
        cfg['peek_interval']=1;t=AnimationTiming(cfg)
        self.assertIn('3.41 秒一轮',t.describe('peek',{'frame_durations_ms':[1800,110,1500]}))
        cfg['animation_frequency']=0;t=AnimationTiming(cfg)
        self.assertIn('统一暂停',t.describe('peek'))
        cfg['peek_interval']=0;self.assertEqual(AnimationTiming(cfg).describe('peek'),'单项已关闭')

    def test_new_preferences_migrate_and_roundtrip_without_transient_state(self):
        for key in ('position_locked','mouse_passthrough','reduce_motion'):
            self.assertFalse(validate_config({})[key])
            self.assertFalse(validate_config({key:1})[key])
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'runtime') as folder:
            path=Path(folder)/'config.json'
            save_config({'position_locked':True,'mouse_passthrough':True,'reduce_motion':True,'safe_mode':True},path)
            cfg=load_config(path)
            self.assertTrue(all(cfg[k] for k in ('position_locked','mouse_passthrough','reduce_motion')))
            self.assertNotIn('safe_mode',cfg)


def window_checks():
    from src import native_api as n
    from src.native_app import PetApp
    n.bind(n.user,'SetProcessDpiAwarenessContext',n.W.BOOL,C.c_void_p)(C.c_void_p(-4))
    app=PetApp(test_mode=True)
    behind=None
    def text(hwnd):
        data=C.create_unicode_buffer(2048)
        n.user.SendMessageW(hwnd,0xD,len(data),C.cast(data,C.c_void_p).value)
        return data.value
    def key(panel,vk):
        msg=n.W.MSG(hWnd=n.user.GetFocus(),message=0x100,wParam=vk,lParam=1)
        assert panel.handle_dialog_message(msg)
    try:
        app.clock_sound=False
        app.add_tray();assert app.tray
        n.user.ShowWindow(app.hwnd,4)
        app.command(12);panel=app.settings
        baseline=app.settings_values()
        def tab_reaches_all(p):
            targets={h for h in p.controls.values() if n.user.IsWindowVisible(h) and n.user.GetWindowLongPtrW(h,-16)&0x10000}
            n.user.SetFocus(next(iter(targets)))
            seen={n.user.GetFocus()}
            for _ in range(len(targets)+2):key(panel,9);seen.add(n.user.GetFocus())
            assert targets<=seen,(p.CLASS,targets-seen)
        for page in panel.PAGES:
            panel.show_page(page);tab_reaches_all(panel)
        panel.show_page('常规');n.user.SetFocus(panel.controls[201])
        # Native Tab navigation and Esc cancellation, not direct WM_COMMAND shortcuts.
        first=n.user.GetFocus();key(panel,9)
        assert n.user.GetFocus()!=first
        panel.show_page('常规')
        n.user.SendMessageW(panel.controls[17],0xF1,1,0)
        key(panel,0x1b)
        assert not n.user.IsWindowVisible(panel.hwnd) and not app.position_locked
        panel.show();panel.show_page('专注')
        n.user.SendMessageW(panel.controls[22],0x14E,2,0)
        panel.show_page('常规')
        panel.dispatch(panel.hwnd,0x111,103,0)
        assert n.user.SendMessageW(panel.controls[22],0x147,0,0)==2,'page default overwrote other page'
        n.user.SetFocus(panel.controls[100]);key(panel,0x0d)
        assert app.focus_minutes==45 and not n.user.IsWindowVisible(panel.hwnd)
        panel.show();panel.dispatch(panel.hwnd,0x111,102,0);timing=panel.timing
        tab_reaches_all(timing)
        n.user.SendMessageW(timing.controls[20],0x14E,FREQUENCIES.index(.5),0)
        timing.dispatch(timing.hwnd,0x111,(1<<16)|20,0)
        assert '20 秒一轮' in text(timing.controls[82]),text(timing.controls[82])
        before_intervals=dict(app.animation_timing.intervals)
        # Extreme valid delays must fit, and preset/cancel must not alter live values.
        n.user.SendMessageW(timing.controls[20],0x14E,FREQUENCIES.index(.25),0)
        n.user.SendMessageW(timing.controls[22],0x14E,INTERVAL_CHOICES.index(600),0)
        timing.update_effective()
        dc=n.checked(n.gdi.CreateCompatibleDC(None))
        old=n.gdi.SelectObject(dc,timing.font)
        try:
            for i in range(81,86):
                label=text(timing.controls[i]);size=n.W.SIZE()
                n.checked(n.gdi.GetTextExtentPoint32W(dc,label,len(label),C.byref(size)))
                assert size.cx<=round(timing.rects[i][2]*timing.factor)-8,(label,size.cx)
        finally:n.gdi.SelectObject(dc,old);n.gdi.DeleteDC(dc)
        timing.dispatch(timing.hwnd,0x111,103,0)
        assert app.animation_timing.frequency==1 and app.animation_timing.intervals==before_intervals
        n.user.SendMessageW(timing.controls[20],0x14E,FREQUENCIES.index(.5),0)
        n.user.SendMessageW(timing.controls[22],0x14E,INTERVAL_CHOICES.index(10),0)
        timing.dispatch(timing.hwnd,0x111,104,0)
        preview=timing.preview_panel
        assert n.user.IsWindowVisible(preview.hwnd) and n.user.IsWindowVisible(preview.sprite)
        assert preview.player.cycle_intervals['peek']==20
        preview.player.advance(10);assert preview.player.index==0
        preview.dispatch(preview.hwnd,0x10,0,0)
        assert not n.user.IsWindowVisible(preview.sprite)
        n.user.SetFocus(timing.controls[20]);key(panel,0x1b)
        assert app.animation_timing.frequency==1 and app.animation_timing.intervals==before_intervals
        panel.hide()
        for dpi in (96,120,144,192):
            for p in (panel,timing,preview):
                p.layout(n.work_area(app.x,app.y),dpi)
                client=n.W.RECT();n.user.GetClientRect(p.hwnd,C.byref(client))
                origin=n.W.POINT(0,0);n.user.ClientToScreen(p.hwnd,C.byref(origin))
                for i,handle in p.controls.items():
                    rect=n.W.RECT();n.user.GetWindowRect(handle,C.byref(rect))
                    assert rect.right-origin.x<=client.right and rect.bottom-origin.y<=client.bottom,(p.CLASS,dpi,i,client.bottom,rect.bottom-origin.y)
        # Actual opaque-pixel hit test against a real window under the pet.
        app.find_pet();app.play('idle',force=True);app.render(force=True)
        data=app.player.frame[2]
        sx,sy=next((x,y) for y in range(60,400) for x in range(60,400) if data[(y*512+x)*4+3]>240)
        point=n.W.POINT(round(app.x+sx*app.pixel_scale),round(app.y+sy*app.pixel_scale))
        behind=n.checked(n.user.CreateWindowExW(0,'BUTTON','PixelPet regression target',0x90000000,
            round(app.x),round(app.y),app.width,app.height,None,None,app.class_instance,None))
        n.user.SetWindowPos(behind,n.W.HWND(-1),0,0,0,0,0x13)
        n.user.SetWindowPos(app.hwnd,n.W.HWND(-1),0,0,0,0,0x13)
        assert n.user.WindowFromPoint(point)==app.hwnd
        assert app.set_passthrough(True)
        hit=n.user.WindowFromPoint(point)
        assert hit==behind,('opaque pet did not pass through',hit,behind,app.hwnd,text(hit))
        app.session.start(5);app.overlay.update()
        assert n.user.GetWindowLongPtrW(app.overlay.hwnd,-20)&0x20
        app.command(22)
        assert not app.mouse_passthrough and n.user.WindowFromPoint(point)==app.hwnd
        # Tray failure must never leave a non-recoverable pass-through window.
        from unittest.mock import patch
        n.shell.Shell_NotifyIconW(2,C.byref(app.tray));app.tray=None
        with patch.object(n.shell,'Shell_NotifyIconW',return_value=False):
            assert not app.set_passthrough(True)
            assert not app.mouse_passthrough and not n.user.GetWindowLongPtrW(app.hwnd,-20)&0x20
        app.add_tray();assert app.tray
        app.apply_settings({'position_locked':True})
        position=(app.x,app.y)
        app._message(app.hwnd,0x201,0,0)
        px,py,*_=app.pressed
        app.drag_to(px+100,py+50)
        assert (app.x,app.y)==position and not app.dragging
        app.director.last_user=-math.inf
        app._message(app.hwnd,0x202,0,round(app.height*.2)<<16)
        assert app.player.action=='headClick','locking also disabled click expression'
        app.director.advance(5)
        app.x=n.work_area(app.x,app.y)[0]
        assert app.dock_if_near_edge()
        app.x=app.edge.advance(1)
        edge_position=(app.x,app.y)
        app._message(app.hwnd,0x201,0,0)
        app._message(app.hwnd,0x202,0,round(app.height*.2)<<16)
        assert app.player.action=='peek' and app.player.index==1
        assert (app.x,app.y)==edge_position and app.edge.side
        app.undock()
        # Temporary interaction does not overwrite saved preference and expires safely.
        app.set_passthrough(True);app.command(23)
        assert app.position_locked and app.mouse_passthrough and not app.movement_locked
        assert not n.user.GetWindowLongPtrW(app.hwnd,-20)&0x20
        app.temporary_interaction_until=time.monotonic()-1;app.tick()
        assert app.movement_locked and n.user.GetWindowLongPtrW(app.hwnd,-20)&0x20
        # Safe mode preserves preference values and the live/paused focus session.
        app.set_scale(1.25)
        preferred=app.settings_values();app.session.pause_resume();remaining=app.session.remaining
        app.x,app.y=100000,100000
        app.command(25)
        assert app.safe_mode and app.scale==1.25 and app.motion_reduced
        assert not app.movement_locked and not n.user.GetWindowLongPtrW(app.hwnd,-20)&0x20
        assert app.session.paused and app.session.remaining==remaining
        for k in preferred:
            if k not in ('x','y'):assert app.settings_values()[k]==preferred[k],k
        area=n.work_area(app.x,app.y)
        assert area[0]<=app.x and app.x+app.width<=area[2]
        assert abs(app.pixel_scale-(.5*app.dpi/96))<.01
        app.command(25)
        assert not app.safe_mode and app.scale==1.25 and app.movement_locked
        assert app.session.remaining==remaining
        app.command(22)
        # Reduced motion freezes character while focus and reminder state continue.
        app.apply_settings({'reduce_motion':True})
        app.session.paused=False;app.session.phase='focus';app.session.deadline=time.monotonic()+50
        start=app.session.remaining;frame=(app.player.action,app.player.index)
        app.last_tick-=.2;app.tick()
        assert (app.player.action,app.player.index)==frame
        app.session.deadline-=2;app.tick();assert app.session.remaining<=start-2
        assert n.user.IsWindowVisible(app.overlay.hwnd)
        app.session.deadline=time.monotonic()-1;app.tick()
        assert app.session.phase=='break' and app.pending_notice is None
        app.session.stop();app.x=n.work_area(app.x,app.y)[0]
        assert app.dock_if_near_edge() and app.x==app.edge.goal
        app.undock()
        app.command(29);assert n.user.IsWindowVisible(panel.status.hwnd)
        assert '最近原因' in text(panel.status.controls[40])
        panel.hide()
        # Hit testing uses actual scaled surfaces after DPI changes.
        app.apply_settings({'reduce_motion':False})
        for dpi in (96,144,192):
            app.recover_display(dpi);app.play('idle',force=True);app.render(force=True)
            point=n.W.POINT(round(app.x+sx*app.pixel_scale),round(app.y+sy*app.pixel_scale))
            assert n.user.WindowFromPoint(point)==app.hwnd
            assert app.set_passthrough(True)
            assert n.user.WindowFromPoint(point)!=app.hwnd
            app.command(22)
        print('PASS P0 native: draft/cancel/default, native Tab/Enter/Esc, preview, real passthrough, lock clicks, temporary recovery, safe restore, focus under reduced motion, scaled hit testing')
    finally:
        if behind:n.user.DestroyWindow(behind)
        app.close()


if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(P0Tests))
    if not result.wasSuccessful():sys.exit(1)
    if '--window' in sys.argv:window_checks()
