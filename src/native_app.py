"""Windows desktop pet: layered window, native menus and tray, no Qt."""
import ctypes as C
from ctypes import wintypes as W
import json
import logging
import math
import os
import random
import time

from . import native_api as n
from .native_model import ROOT, DATA_DIR, Library, Player, SurfaceCache, load_config, save_config, validate_config, load_session, save_session, spot_key
from . import speech
from .behavior import Director, FocusSession
from .animation_timing import AnimationTiming
from .action_scheduler import ActionScheduler, LABELS
from .action_pack import PackStore, PackError, read_manifest
from .action_catalog import catalog_entries
from .notes import NoteStore, Celebration
from .focus_stats import FocusStats
from .companion import Proximity, VariantPicker, cursor_ratio
from .wellness import WellnessReminder
from .window_perch import WindowPerch
from .care import CareState, TEA_LINES, SNACK_LINES
from . import autostart
from .scene import SceneState, PRESETS, MODE_LABELS, SCENE_BUDGETS
from .desktop_state import DragInertia, EdgeDock, horizontal_clip, mirrored_for, inward_direction, fitted_scale, clamped_position, dragged_position

TITLE = "PixelPet · 原生桌宠"
CLASS_NAME = "PixelPetNativeWindowV1"
TRAY_MESSAGE = 0x8001
DISPLAY_UPDATE = 0x8002
log = logging.getLogger(__name__)


class PetApp:
    def __init__(self, test_mode=False, preview=False):
        self.test_mode = test_mode
        self.imaging = n.Imaging()
        self.cache = SurfaceCache(n.Surface)
        self.hwnd = self.bubble = self.speech_bubble = self.capsule = self.tray = None
        self.icon_big = self.icon_small = None
        self.registered = False
        self.closing = False
        self.running = False
        self.menu_open = False
        self.settings = None
        self.overlay = None
        self.ui_font = None
        self.edge = EdgeDock()
        self.perch = WindowPerch()
        self.perch_offset_y = 0.0
        self.inertia = DragInertia()
        self.debug_overlay = False
        self.debug_surface = None
        self.bbox_cache = {}
        self.hotkey_active = False
        self.clip_key = None
        self.lift = 0.0
        self.dpi=96
        self.pixel_scale=.5
        self.displays=n.monitor_layout()
        self.drag_area=None
        self.pending_display=None
        self.drag_last_x = 0
        self.safe_mode = False
        self.scene = SceneState()
        self.scene_mode = 'daily'
        self.manual_panel_until = 0
        self.next_scene_check = 0
        self.next_proximity_check = 0
        self.proximity_action = None
        self.gallery_request = None
        self.temporary_interaction_until = 0
        self.position_locked = self.mouse_passthrough = self.reduce_motion = False
        self.class_instance = n.kernel.GetModuleHandleW(None)
        self.callback = n.WNDPROC(self._dispatch)
        self.class_definition = n.WNDCLASS(style=8, lpfnWndProc=self.callback,
            hInstance=self.class_instance, hCursor=n.user.LoadCursorW(None, C.c_void_p(32512)),
            lpszClassName=CLASS_NAME)
        try:
            icon = str(ROOT / "assets/app.ico")
            self.icon_big = n.checked(n.user.LoadImageW(None, icon, 1, 48, 48, 0x10))
            self.icon_small = n.checked(n.user.LoadImageW(None, icon, 1, 16, 16, 0x10))
            self.class_definition.hIcon = self.icon_big
            self.config = load_config() if not test_mode else validate_config({})
            self.action_packs = list(self.config['action_packs'])
            self.edge_spots = {k: dict(v) for k, v in self.config['edge_spots'].items()}
            self.docked_on = self.config['docked_on']
            self.mouse_react = self.config['mouse_react']
            self.dock_click_notes = self.config['dock_click_notes']
            builtin_names = tuple(json.loads((ROOT / "assets/frame_meta.json").read_text(encoding="utf-8-sig")))
            self.pack_store = PackStore(DATA_DIR / "packs", builtin_names)
            manifests, manifest_errors = self.pack_store.load_enabled(self.action_packs)
            self.library = Library(self.imaging, packs=manifests)
            self.library.pack_errors.update(manifest_errors)
            self.player = Player(self.library)
            self.director = Director(self.player)
            self.notes = NoteStore(None if test_mode else DATA_DIR / "notes.json")
            self.celebration = Celebration()
            self.stats = FocusStats(None if test_mode else DATA_DIR / "focus_stats.json")
            self.care = CareState(None if test_mode else DATA_DIR / "care.json")
            self.proximity = Proximity()
            self.variants = VariantPicker()
            self.session = FocusSession()
            self.restored_session=load_session(self.session) if not test_mode else False
            if self.restored_session and self.session.offline_events:
                if 'focus_done' in self.session.offline_events:
                    self.stats.credit(self.session.session_id, 'focus', self.session.planned)
                if 'break_done' in self.session.offline_events:
                    self.stats.credit(self.session.session_id, 'break')
                self.session.offline_events.clear()
            self.last_session_save=time.monotonic()
            self.scale = self.config["scale"]
            self.auto_move, self.topmost = self.config["auto_move"], self.config["topmost"]
            self.idle_chat, self.auto_sleep = self.config["idle_chat"], self.config["auto_sleep"]
            self.chat_interval = self.config["chat_interval"]
            self.edge_peek,self.clock_sound = self.config["edge_peek"],self.config["clock_sound"]
            self.drag_inertia=self.config["drag_inertia"]
            self.focus_minutes,self.break_minutes=self.config["focus_minutes"],self.config["break_minutes"]
            self.auto_random=self.config['auto_random']
            self.position_locked=self.config['position_locked']
            self.mouse_passthrough=self.config['mouse_passthrough']
            self.reduce_motion=self.config['reduce_motion']
            self.scene_mode=self.config['scene_mode']
            self.fullscreen_dnd=self.config['fullscreen_dnd']
            self.dnd_hide_panel=self.config['dnd_hide_panel']
            self.dnd_mute_sound=self.config['dnd_mute_sound']
            self.auto_budget=self.config['auto_budget']
            self.opacity=self.config['opacity']
            self.wellness_minutes=self.config['wellness_minutes']
            self.window_perch=self.config['window_perch']
            self.boss_hotkey=self.config['boss_hotkey']
            self.auto_start=self.config['auto_start'] if test_mode else autostart.is_enabled()
            self.wellness=WellnessReminder(self.wellness_minutes)
            self.animation_timing=AnimationTiming(self.config)
            self.configure_animation_cycles()
            self.wake_click = False
            self.pending_notice = None
            self.tray_label = ""
            self.flip = False
            self.canvas_w, self.canvas_h = self.library.canvas
            self.width, self.height = round(self.canvas_w * self.scale), round(self.canvas_h * self.scale)
            self.x = self.config["x"]
            self.y = self.config["y"]
            if self.x is None or self.y is None:
                left, top, right, bottom = n.work_area(0, 0)
                self.x, self.y = right - self.width - 100, bottom - self.height - 30
            self.pressed = None
            self.dragging = False
            self.suppress_click = False
            self.target = None
            now = time.monotonic()
            self.last_tick = self.last_interact = now
            self.scheduler=ActionScheduler(self.automatic_delays(),now,budget=self.auto_budget)
            self.bubble_until = 0
            self.last_render = None
            self.taskbar_message = n.user.RegisterWindowMessageW("TaskbarCreated")
            n.checked(n.user.RegisterClassW(C.byref(self.class_definition)))
            self.registered = True
            extended = 0x80000 | 0x40000 | 0x08000000  # layered + taskbar + no focus stealing
            if self.topmost:
                extended |= 8
            self.hwnd = n.checked(n.user.CreateWindowExW(extended, CLASS_NAME, TITLE + (" · Preview" if preview else ""), 0x80000000,
                round(self.x), round(self.y), self.width, self.height, None, None, self.class_instance, None))
            n.user.SendMessageW(self.hwnd, 0x80, 1, self.icon_big)
            n.user.SendMessageW(self.hwnd, 0x80, 0, self.icon_small)
            self.ui_font=n.checked(n.gdi.CreateFontW(-17,0,0,0,400,0,0,0,1,0,0,4,0,"YouYuan"))
            from .focus_overlay import FocusOverlay
            from .speech_bubble import SpeechBubble
            from .quick_capsule import QuickCapsule
            self.overlay=FocusOverlay(self)
            self.speech_bubble=SpeechBubble(self)
            self.capsule=QuickCapsule(self)
            self.bubble=self.speech_bubble.hwnd
            self.dpi=n.user.GetDpiForWindow(self.hwnd) or 96
            self.clamp()
            if not test_mode and self.edge_peek and self.docked_on:
                self.restore_edge_spot()
            self.sync_hotkey()
            self.render(force=True)
            n.checked(n.user.SetTimer(self.hwnd, 1, 33, None))
        except Exception:
            self.close()
            raise

    def clamp(self,area=None):
        if self.edge.side:
            left,top,right,bottom=self.edge.area
            self.y=max(top,min(self.y,max(top,bottom-self.height)))
            return
        left, top, right, bottom = area or self.drag_area or n.work_area(self.x + self.width / 2, self.y + self.height / 2)
        area=(left,top,right,bottom)
        self.pixel_scale=round(fitted_scale(.5 if self.safe_mode else self.scale,area,self.dpi),6)
        self.width,self.height=round(self.canvas_w*self.pixel_scale),round(self.canvas_h*self.pixel_scale)
        if self.dragging:
            self.x,self.y=dragged_position(self.x,self.y,self.width,self.height,area,[m['work'] for m in self.displays])
        else:self.x,self.y=clamped_position(self.x,self.y,self.width,self.height,area)

    def render(self, force=False):
        ax, ay = self.player.anchor
        if self.flip:
            ax = self.canvas_w - ax
        rx = self.x + (256 - ax) * self.pixel_scale
        ry = self.y + (496 - ay) * self.pixel_scale - self.lift + self.perch_offset_y
        alpha = 255 if self.safe_mode else round(255 * self.opacity)
        key = (self.player.action, self.player.index, self.pixel_scale, self.flip, round(rx), round(ry), alpha, self.debug_overlay)
        if force or key != self.last_render:
            if self.debug_overlay:
                dkey = (self.player.action, self.player.index, self.pixel_scale, self.flip)
                if not self.debug_surface or self.debug_surface[0] != dkey:
                    if self.debug_surface:
                        self.debug_surface[1].close()
                    self.debug_surface = (dkey, self._build_debug_surface(ax, ay))
                self.debug_surface[1].display(self.hwnd, rx, ry, alpha=alpha)
            else:
                if self.debug_surface:
                    self.debug_surface[1].close()
                    self.debug_surface = None
                self.cache.get(self.player, self.pixel_scale, self.flip).display(self.hwnd, rx, ry, alpha=alpha)
            self.last_render = key
        if self.edge.side:
            l,r=horizontal_clip(rx,self.width,self.edge.area)
            clip=(l,r,self.height)
            if clip!=self.clip_key:
                region=n.checked(n.gdi.CreateRectRgn(l,0,max(l+1,r),self.height))
                if not n.user.SetWindowRgn(self.hwnd,region,True):
                    n.gdi.DeleteObject(region)
                    raise C.WinError(C.get_last_error())
                self.clip_key=clip
        elif self.clip_key is not None:
            n.user.SetWindowRgn(self.hwnd,None,True);self.clip_key=None
        if self.overlay:
            self.overlay.update()
        if self.speech_bubble and self.bubble_until:
            self.speech_bubble.update()
            self.bubble_until = self.speech_bubble.until
        if self.capsule and self.capsule.visible:
            self.capsule.update()

    def position_bubble(self):
        if self.speech_bubble:
            self.speech_bubble.update()
            self.bubble_until = self.speech_bubble.until

    def say(self, text):
        if not self.speech_bubble:
            return
        self.speech_bubble.show(text, 4.2)
        self.bubble_until = self.speech_bubble.until

    def configure_animation_cycles(self):
        for action in ('idle','peek'):
            self.player.set_cycle_interval(action,math.inf if self.motion_reduced or self.scene.quiet else self.animation_timing.delay(action))

    @property
    def panel_suppressed(self):
        return self.scene.quiet and self.dnd_hide_panel and time.monotonic() >= self.manual_panel_until

    def update_scene(self, now, detected=None, sample=True):
        if sample:
            if now < self.next_scene_check:return
            self.next_scene_check = now + .5
            try:
                detected = n.foreground_fullscreen() if self.fullscreen_dnd else False
            except (OSError, RuntimeError):
                detected = None  # A disappearing monitor/window must not stop the pet.
        previous = self.scene.reason
        self.scene.observe(detected, now, self.fullscreen_dnd)
        if self.scene.reason != previous:
            self.scene_changed()

    def scene_changed(self):
        self.configure_animation_cycles()
        if self.scene.quiet:
            self.bubble_until = 0
            self.pending_notice = None
            if self.speech_bubble:self.speech_bubble.hide()
            if self.capsule:self.capsule.hide()
            if self.director.priority == Director.AUTO:
                self.target = None
                self.director.request('peek' if self.edge.side else 'idle', Director.SESSION, force=True)
        self.reset_automatic()
        self.scheduler.note('场景', self.scene.reason + '：临时抑制自动动作，保留原偏好' if self.scene.quiet else '退出勿扰，恢复原偏好并重新等待')
        self.overlay.update()
        self.render(force=True)

    def toggle_presentation(self):
        self.scene.presentation = not self.scene.presentation
        self.manual_panel_until = 0
        self.scene_changed()

    def set_scene_mode(self, mode):
        if mode not in PRESETS:return False
        if mode in SCENE_BUDGETS:
            self.auto_budget = SCENE_BUDGETS[mode]
            self.scheduler.budget = self.auto_budget
        return self.apply_animation_settings({**PRESETS[mode], 'scene_mode': mode})

    def queue_gallery_action(self, action):
        entries = catalog_entries(self.library)
        if action not in entries or action not in self.library.frames:return False
        now = time.monotonic()
        self.gallery_request = (action, now + 10)
        self.scheduler.note('动作图鉴', '手动请求：' + entries[action]['label'], now)
        return self.run_gallery_action(now)

    def run_gallery_action(self, now):
        if not self.gallery_request:return False
        action, expires = self.gallery_request
        if now >= expires:
            self.gallery_request = None
            self.scheduler.note('动作图鉴', '等待超过 10 秒，已取消；请重新播放', now)
            return False
        if self.pressed or self.dragging or self.inertia.active:return False
        self.gallery_request = None
        self.last_interact = now
        self.manual_panel_until = now + 8
        self.reset_automatic(now)
        self.overlay.touch()
        # Keep the Director's priority/transition handling; never bypass a drag.
        self.director.last_user = -math.inf
        accepted = self.play(action, once=True)
        if not accepted:self.scheduler.note('动作图鉴', '当前姿态、锁定或减少动态不允许；未排队', now)
        return accepted

    def open_workbench(self):
        path = ROOT / 'docs/动画验收工作台.html'
        if path.is_file():os.startfile(str(path))
        else:self.say('工作台文件缺失，请使用完整发行包或源码包。')

    def ensure_settings(self):
        if not self.settings:
            from .settings_panel import SettingsPanel
            self.settings = SettingsPanel(self)
        return self.settings

    def reload_library(self):
        manifests, manifest_errors = self.pack_store.load_enabled(self.action_packs)
        library = Library(self.imaging, packs=manifests)
        library.pack_errors.update(manifest_errors)
        self.library = library
        self.player.library = library
        if self.debug_surface:
            self.debug_surface[1].close()
            self.debug_surface = None
        self.cache.clear()
        self.bbox_cache.clear()
        if self.overlay:
            self.overlay.top_cache.clear()
        if self.player.action not in self.library.frames or self.director.intent not in self.library.frames:
            self.proximity_action = None
            self.director.request('peek' if self.edge.side else 'idle', Director.DRAG, force=True)
        self.configure_animation_cycles()
        if self.settings:
            if self.settings.catalog and self.settings.catalog.hwnd and n.user.IsWindowVisible(self.settings.catalog.hwnd):
                self.settings.catalog.show()
            if self.settings.timing and getattr(self.settings.timing, 'preview_panel', None):
                self.settings.timing.preview_panel.stop_preview()
        self.render(force=True)

    def import_action_pack(self, source):
        try:
            manifest = self.pack_store.install(source)
        except PackError as error:
            self.scheduler.note('动作包', f'导入失败，已保留原人物：{error}')
            return False, f'导入失败（原人物未改动）：{error}'
        if manifest['id'] in self.action_packs:
            self.reload_library()
        self.scheduler.note('动作包', f'已导入 {manifest["name"]} v{manifest["version"]}')
        return True, f'已导入“{manifest["name"]}” v{manifest["version"]}，点“启用 / 停用”生效。'

    def toggle_action_pack(self, pack_id):
        if pack_id in self.action_packs:
            self.action_packs.remove(pack_id)
            self.reload_library()
            self.persist()
            self.scheduler.note('动作包', f'已停用 {pack_id}')
            return True, '已停用动作包并恢复原动作。'
        try:
            read_manifest(self.pack_store.root / pack_id, self.pack_store.builtin)
        except PackError as error:
            return False, f'无法启用：{error}'
        self.action_packs.append(pack_id)
        self.reload_library()
        if pack_id in self.library.pack_errors:
            err = self.library.pack_errors[pack_id]
            self.action_packs.remove(pack_id)
            self.reload_library()
            self.scheduler.note('动作包', f'启用失败并回退：{err}')
            return False, f'启用失败，已回退原人物：{err}'
        self.persist()
        self.scheduler.note('动作包', f'已启用 {pack_id}')
        return True, '已启用动作包，可在动作图鉴查看与播放。'

    def rollback_action_pack(self, pack_id):
        try:
            ok = self.pack_store.restore_previous(pack_id)
        except PackError as error:
            return False, f'回退失败：{error}'
        if not ok:
            return False, '没有可回退的上一版本。'
        self.reload_library()
        self.persist()
        self.scheduler.note('动作包', f'已回退 {pack_id} 到上一版本')
        return True, '已回退到上一版本。'

    def remove_action_pack(self, pack_id):
        if pack_id in self.action_packs:
            self.action_packs.remove(pack_id)
        if not self.pack_store.remove(pack_id):
            return False, '未找到该动作包。'
        self.reload_library()
        self.persist()
        self.scheduler.note('动作包', f'已移除 {pack_id}')
        return True, '已移除动作包（原人物不受影响）。'

    def _celebrate_note_done(self):
        self.care.record('task')
        if self.overlay:
            self.overlay.update()
        mode = self.celebration.decide(scene_quiet=self.scene.quiet, focusing=self.session.quiet, reduced=self.motion_reduced)
        if mode == 'happy':
            self.director.last_user = -math.inf
            self.play('happy', once=True, priority=Director.USER)
            self.say(speech.line('task_done'))
            self.scheduler.note('完成待办', '播放简短庆祝动作')
        elif mode == 'bubble':
            self.say(speech.line('task_done'))
            self.scheduler.note('完成待办', '冷却或安静状态：降级为轻文字回应')
        else:
            self.scheduler.note('完成待办', '勿扰中：静默记录，不打断演示或全屏')

    def complete_note(self, index):
        if not self.notes.complete(index):
            return False
        self._celebrate_note_done()
        return True

    def complete_note_by_id(self, note_id):
        if not self.notes.complete_by_id(note_id):
            return False
        self._celebrate_note_done()
        return True

    def notice_action(self):
        packs = self.library.role('notice')
        return packs[0] if packs else ('notice' if 'notice' in self.library.frames else None)

    def sync_hotkey(self):
        if self.test_mode or not self.hwnd:
            return
        if self.boss_hotkey and not self.hotkey_active:
            # MOD_ALT(1) | MOD_CONTROL(2) | MOD_NOREPEAT(0x4000) + 'P'(0x50)
            self.hotkey_active = bool(n.user.RegisterHotKey(self.hwnd, 1, 0x4003, 0x50))
        elif not self.boss_hotkey and self.hotkey_active:
            n.user.UnregisterHotKey(self.hwnd, 1)
            self.hotkey_active = False

    def give_treat(self, kind):
        self.care.record(kind)
        self.last_interact = time.monotonic()
        self.reset_automatic(self.last_interact)
        self.director.last_user = -math.inf
        if kind == 'tea':
            self.play('drinkTea' if 'drinkTea' in self.library.frames else 'happy', once=True, priority=Director.USER)
            self.say(random.choice(TEA_LINES))
        else:
            self.play('happy', once=True, priority=Director.USER)
            self.say(random.choice(SNACK_LINES))
        self.scheduler.note('陪伴投喂', '送热茶（+5）' if kind == 'tea' else '喂小点心（+5）')

    def perch_on_top_window(self):
        if self.perch.active:
            self.perch.clear()
            self.perch_offset_y = 0.0
            self.clamp()
            self.render(force=True)
            self.say('回到桌面啦。')
            return True
        if not self.window_perch or self.movement_locked:
            return False
        if self.edge.side:
            self.undock()
        for hwnd, rect in n.visible_app_windows():
            left, top, right, bottom = rect
            area = n.work_area((left + right) / 2, top)
            if right - left >= max(140, self.width * 0.7) and top >= area[1] + 24 and top <= area[3] - 24:
                self.x, self.y = self.perch.attach(hwnd, rect, (left + right - self.width) / 2, self.width, self.height, pet_y=self.y)
                self.clamp()
                self.render(force=True)
                self.say('坐到窗口顶部陪着你啦。')
                return True
        self.say('附近没有合适高度的应用程序窗口。')
        return False

    def _frame_bbox(self):
        fkey = (self.player.action, self.player.index)
        if fkey in self.bbox_cache:
            return self.bbox_cache[fkey]
        sw, sh, data = self.player.frame
        minx, miny, maxx, maxy = sw, sh, -1, -1
        for y in range(sh):
            alphas = data[y * sw * 4 + 3:(y + 1) * sw * 4:4]
            if max(alphas, default=0) <= 24:
                continue
            if y < miny: miny = y
            if y > maxy: maxy = y
            for x, a in enumerate(alphas):
                if a > 24:
                    if x < minx: minx = x
                    break
            for x in range(sw - 1, maxx, -1):
                if alphas[x] > 24:
                    maxx = x
                    break
        box = (minx, miny, maxx, maxy) if maxx >= minx else None
        self.bbox_cache[fkey] = box
        return box

    def _build_debug_surface(self, ax, ay):
        from .native_model import resample
        w, h, raw = resample(self.player.frame, self.pixel_scale, self.flip)
        buf = bytearray(raw)
        # Strictly premultiplied BGRA pixels for Windows DWM UpdateLayeredWindow.
        def premul(b, g, r, a):
            return bytes((b * a // 255, g * a // 255, r * a // 255, a))
        green = premul(60, 220, 60, 235)
        red = premul(40, 40, 245, 255)
        blue = premul(245, 130, 50, 235)
        def put(px, py, pixel):
            if 0 <= px < w and 0 <= py < h:
                o = (py * w + px) * 4
                buf[o:o + 4] = pixel
        box = self._frame_bbox()
        if box:
            sx0, sy0, sx1, sy1 = box
            if self.flip:
                sx0, sx1 = self.canvas_w - 1 - sx1, self.canvas_w - 1 - sx0
            x0, x1 = max(0, round(sx0 * self.pixel_scale)), min(w - 1, round(sx1 * self.pixel_scale))
            y0, y1 = max(0, round(sy0 * self.pixel_scale)), min(h - 1, round(sy1 * self.pixel_scale))
            span = max(0, x1 - x0 + 1)
            if span:
                hline = green * span
                for yy in (y0, y0 + 1, y1 - 1, y1):
                    if 0 <= yy < h:
                        o = (yy * w + x0) * 4
                        buf[o:o + span * 4] = hline
            for yy in range(y0, y1 + 1):
                for xx in (x0, x0 + 1, x1 - 1, x1):
                    put(xx, yy, green)
        cx, cy = round(ax * self.pixel_scale), round(ay * self.pixel_scale)
        for d in range(-8, 9):
            put(cx + d, cy, red)
            put(cx, cy + d, red)
        grip = self.library.meta[self.player.action].get('grip_x')
        if grip is not None:
            gx = round((self.canvas_w - grip if self.flip else grip) * self.pixel_scale)
            for yy in range(0, h, 2):
                put(gx, yy, blue)
        return n.Surface(w, h, bytes(buf))

    def focus_sit_actions(self):
        packs = self.library.role('focus_sit')
        if packs:
            return packs
        return ['focusSit'] if 'focusSit' in self.library.frames else []

    def update_proximity(self, now, cursor=None, sample=True):
        allowed = (self.mouse_react and not self.safe_mode and not self.reduce_motion
                   and not self.scene.quiet and not self.session.quiet and not self.edge.side
                   and not self.pressed and not self.dragging and not self.inertia.active
                   and not self.menu_open and not (self.settings and self.settings.visible)
                   and n.user.IsWindowVisible(self.hwnd)
                   and self.player.action in ('idle', self.proximity_action) and not self.director.pending)
        if sample:
            if now < self.next_proximity_check:
                return None
            self.next_proximity_check = now + .2
            if allowed:
                p = W.POINT()
                if n.user.GetCursorPos(C.byref(p)):
                    cursor = (p.x, p.y)
        ratio, side = cursor_ratio(cursor, self.x, self.y, self.width, self.height) if cursor is not None else (None, 'left')
        change = self.proximity.update(ratio, now, allowed=allowed, side=side)
        if change == 'enter':
            action = self.notice_action()
            if action:
                if self.library.meta[action].get('gaze') != 'viewer':
                    self.flip = mirrored_for(side, self.library.meta[action].get('base_facing', 'left'))
                if self.director.request(action, Director.AUTO, once=False, now=now):
                    self.proximity_action = action
                    self.scheduler.note('鼠标靠近', '靠近约 2 秒：切换注视姿态', now)
            elif self.director.request('adjustGlasses', Director.AUTO, once=True, now=now):
                self.scheduler.note('鼠标靠近', '靠近约 2 秒：扶眼镜轻回应', now)
        elif change == 'exit':
            if self.proximity_action and self.player.action == self.proximity_action:
                self.director.request('idle', Director.SESSION, now=now)
                self.scheduler.note('鼠标靠近', '离开约 3 秒：回到普通待机', now)
            self.proximity_action = None
        return change

    @property
    def motion_reduced(self):
        return self.reduce_motion or self.safe_mode

    @property
    def interaction_temporary(self):
        return time.monotonic()<self.temporary_interaction_until

    @property
    def movement_locked(self):
        return self.position_locked and not self.safe_mode and not self.interaction_temporary

    def automatic_delays(self):
        return {**{k:self.animation_timing.delay(k) for k in ('walk','random','sleep')},
                'speech':self.chat_interval}

    def reset_automatic(self,now=None):
        self.scheduler.configure(self.automatic_delays(),time.monotonic() if now is None else now)

    def apply_interaction_style(self):
        transparent=self.mouse_passthrough and not self.safe_mode and not self.interaction_temporary and bool(self.tray)
        for hwnd in (self.hwnd,self.overlay.hwnd if self.overlay else None):
            if not hwnd:continue
            style=n.user.GetWindowLongPtrW(hwnd,-20)
            wanted=(style|0x20) if transparent else (style&~0x20)
            C.set_last_error(0)
            previous=n.user.SetWindowLongPtrW(hwnd,-20,wanted)
            if not previous and C.get_last_error():raise C.WinError(C.get_last_error())
            n.checked(n.user.SetWindowPos(hwnd,None,0,0,0,0,0x37))

    def set_passthrough(self,enabled):
        if enabled and not self.tray:
            self.add_tray()
            if not self.tray:
                self.say('托盘不可用，已保留人物交互。')
                return False
        if self.pressed:self.finish_drag(allow_dock=False)
        self.mouse_passthrough=bool(enabled)
        self.temporary_interaction_until=0
        self.apply_interaction_style()
        self.persist()
        return True

    def recover_interaction(self,temporary=False):
        if temporary:self.temporary_interaction_until=time.monotonic()+15
        else:
            self.mouse_passthrough=self.position_locked=False
            self.temporary_interaction_until=0
        self.apply_interaction_style()
        self.persist()
        self.say('可临时拖动和点击 15 秒，之后恢复原偏好。' if temporary else '已恢复拖动和点击。')

    def find_pet(self):
        if self.pressed:self.finish_drag(allow_dock=False)
        self.perch.clear()
        self.undock()
        self.inertia.stop();self.target=None
        self.director.request('idle',Director.DRAG,force=True)
        area=next((m['work'] for m in n.monitor_layout() if m['primary']),n.work_area(0,0))
        self.x,self.y=area[2]-self.width-40,area[3]-self.height-40
        self.clamp(area)
        n.user.ShowWindow(self.hwnd,4)
        n.user.SetTimer(self.hwnd,1,33,None)
        self.last_tick=time.monotonic()
        self.reset_automatic()
        self.render(force=True)
        self.persist()

    def toggle_safe_mode(self):
        self.safe_mode=not self.safe_mode
        self.temporary_interaction_until=0
        self.configure_animation_cycles()
        self.apply_interaction_style()
        if self.debug_surface:
            self.debug_surface[1].close()
            self.debug_surface = None
        self.cache.clear()
        self.find_pet()
        self.scheduler.note('安全模式','启用：50% 大小、恢复交互、暂停自动动作；原偏好保留' if self.safe_mode else '退出：恢复原大小和行为偏好')
        self.say('安全模式：50% 大小、可交互、自动动作暂停。' if self.safe_mode else '已退出安全模式，恢复原偏好。')

    def apply_animation_settings(self,values):
        current={'auto_random':self.auto_random,'animation_frequency':self.animation_timing.frequency,
                 **{f'{kind}_interval':seconds for kind,seconds in self.animation_timing.intervals.items()}}
        cfg=validate_config({**current,**values})
        self.auto_random=cfg['auto_random']
        self.scene_mode=values.get('scene_mode','custom') if values.get('scene_mode','custom') in MODE_LABELS else 'custom'
        self.animation_timing=AnimationTiming(cfg)
        self.configure_animation_cycles()
        now=time.monotonic()
        self.reset_automatic(now)
        self.last_interact=now
        if math.isinf(self.animation_timing.delay('walk')) and self.director.priority==Director.AUTO and self.player.action in ('walk','walkEnter'):
            self.play('idle',priority=Director.SESSION)
        saved=self.persist()
        self.render(force=True)
        self.say('动画节奏已保存。' if saved else '已应用，但保存失败；请重试。')
        return saved

    def play(self, action, once=False, priority=Director.USER, force=False):
        if self.motion_reduced and action not in ('idle','peek'):
            self.scheduler.note('手动动作' if priority>=Director.USER else '自动动作','减少动态：保留文字与计时反馈')
            return False
        if self.edge.side and action!="peek":
            if self.movement_locked:
                if action not in ('headClick','bodyClick','happy','adjustGlasses'):return False
                # Reuse the existing blink/smile without undocking or moving the
                # grip point. A standing reaction would pull a locked pet out.
                self.director.request('peek',priority,force=True)
                self.player.index=min(1,len(self.library.frames['peek'])-1)
                self.scheduler.note('手动互动','位置锁定：保持贴边，使用探头表情回应')
                self.reset_automatic()
                self.render(force=True)
                return True
            self.undock()
        accepted = self.director.request(action, priority, once, force)
        if not accepted:
            return False
        if action!="dragRun":self.inertia.stop()
        self.target = None
        if priority>=Director.USER:self.reset_automatic()
        self.render()
        return True

    def interact(self):
        self.last_interact = time.monotonic()
        self.manual_panel_until = self.last_interact + 8
        self.reset_automatic(self.last_interact)
        if self.overlay:self.overlay.touch()
        if self.player.action in ("sleep", "sleepEnter"):
            self.play("idle", priority=Director.SESSION)

    def start_walk(self, automatic=False):
        if self.session.quiet or self.edge.side or self.perch.active or self.dragging or self.inertia.active or self.movement_locked or self.motion_reduced:
            return False
        left, _, right, _ = n.work_area(self.x + self.width / 2, self.y)
        low, high = left + 8, right - self.width - 8
        if high <= low:
            return
        choices = [max(low, min(high, self.x + d)) for d in (-180, -100, 100, 180)]
        choices = [x for x in choices if abs(x - self.x) > 20]
        if not choices:
            return
        if not self.director.request("walk", Director.AUTO if automatic else Director.USER):
            return False
        self.target = random.choice(choices)
        self.flip = mirrored_for("right" if self.target > self.x else "left",self.library.meta["walk"].get("base_facing","left"))
        return True

    def undock(self):
        if not self.edge.side:return
        direction=inward_direction(self.edge.side)
        restore=self.edge.clear()
        self.docked_on=None
        if restore:self.x,self.y=restore
        self.lift=0
        self.director.request("idle",Director.DRAG,force=True)
        self.flip=mirrored_for(direction,self.library.meta["idle"].get("base_facing","left"))
        self.clamp()
        self.render(force=True)

    def _begin_dock(self,side,area):
        self.perch.clear()
        grip=self.library.meta['peek'].get('grip_x',160)
        self.inertia.stop()
        self.edge.begin(side,area,self.x,self.y,self.width,self.pixel_scale,grip_x=grip)
        if self.motion_reduced:self.x=self.edge.advance(1)
        key=spot_key(area)
        self.edge_spots[key]={'side':side,'y':round(self.y)}
        self.docked_on=key
        self.lift=0
        self.target=None
        self.flip=mirrored_for(inward_direction(side),self.library.meta["peek"]["base_facing"])
        self.director.request("peek",Director.DRAG,force=True)
        self.render(force=True)

    def dock_if_near_edge(self):
        area=n.work_area(self.x+self.width/2,self.y+self.height/2)
        side=EdgeDock.choose(self.x,self.width,area) if self.edge_peek else None
        if not side:return False
        self._begin_dock(side,area)
        return True

    def dock_to_saved_spot(self):
        if not self.edge_peek or self.movement_locked or self.edge.side:return False
        area=n.work_area(self.x+self.width/2,self.y+self.height/2)
        key=spot_key(area)
        saved=self.edge_spots.get(key)
        side=saved['side'] if saved else ('right' if self.x+self.width/2>=(area[0]+area[2])/2 else 'left')
        if saved:
            self.y=max(area[1],min(saved['y'],max(area[1],area[3]-self.height)))
        self._begin_dock(side,area)
        self.persist()
        return True

    def restore_edge_spot(self):
        """Restore saved edge station when its monitor is present; fall back safely if unplugged."""
        if not self.docked_on or self.docked_on not in self.edge_spots:
            self.docked_on=None
            return False
        area=next((tuple(m['work']) for m in self.displays if spot_key(m['work'])==self.docked_on),None)
        if not area:
            self.docked_on=None
            self.clamp()
            return False
        spot=self.edge_spots[self.docked_on]
        self.y=max(area[1],min(spot['y'],max(area[1],area[3]-self.height)))
        self.x=area[0] if spot['side']=='left' else max(area[0],area[2]-self.width)
        self._begin_dock(spot['side'],area)
        self.x=self.edge.advance(1)
        return True

    def recover_display(self,dpi=None,suggested=None):
        keep_drag=bool(dpi and self.dragging)
        self.inertia.stop()
        if not keep_drag:
            self.pressed=None
            self.dragging=False
            n.user.ReleaseCapture()
        if self.edge.side:self.undock()
        self.dpi=max(96,min(384,dpi or n.user.GetDpiForWindow(self.hwnd) or self.dpi))
        self.displays=n.monitor_layout()
        self.drag_area=None
        if suggested:self.x,self.y=suggested.left,suggested.top
        self.target=None
        if self.player.action in ('walk','walkEnter','walkExit','dragRun') and not keep_drag:
            self.director.request('idle',Director.DRAG,force=True)
        if self.debug_surface:
            self.debug_surface[1].close()
            self.debug_surface = None
        self.cache.clear()
        self.clamp()
        if keep_drag:
            p=W.POINT()
            n.user.GetCursorPos(C.byref(p))
            self.pressed=(p.x,p.y,self.x,self.y)
            self.drag_last_x=p.x
            self.inertia.begin(self.x,self.y)
        self.render(force=True)
        self.persist()

    def drag_to(self,cursor_x,cursor_y):
        if not self.pressed or self.movement_locked:return
        px,py,x,y=self.pressed
        if not self.dragging and abs(cursor_x-px)+abs(cursor_y-py)<=5:return
        if not self.dragging:
            self.perch.clear()
            self.perch_offset_y = 0.0
            if self.capsule:self.capsule.hide()
            if self.edge.side:
                self.undock()
                x,y=self.x,self.y
                self.pressed=(cursor_x,cursor_y,x,y)
                px,py=cursor_x,cursor_y
            if not self.motion_reduced:self.play("dragRun",priority=Director.DRAG,force=True)
            self.dragging=True
            self.lift=0
            self.drag_last_x=px
        dx=cursor_x-self.drag_last_x
        if abs(dx)>2:
            self.flip=mirrored_for("right" if dx>0 else "left",self.library.meta["dragRun"]["base_facing"])
            # Keep sub-threshold motion until it accumulates, so slow drags also turn.
            self.drag_last_x=cursor_x
        self.x,self.y=x+cursor_x-px,y+cursor_y-py
        self.drag_area=n.work_area(cursor_x,cursor_y)
        self.clamp()
        self.inertia.sample(self.x,self.y)
        self.overlay.touch()
        self.render()

    def finish_drag(self,allow_dock=True):
        was_dragging=self.dragging
        self.pressed,self.dragging=None,False
        n.user.ReleaseCapture()
        if was_dragging:
            self.clamp()
            self.drag_area=None
            if allow_dock and self.dock_if_near_edge():
                pass
            elif allow_dock and self.window_perch and not self.motion_reduced and self._try_perch():
                self.inertia.stop()
                self.director.request("idle",Director.DRAG,force=True)
                self.render(force=True)
            elif allow_dock and self.drag_inertia and not self.motion_reduced and self.inertia.release():
                self.target=None
                if abs(self.inertia.vx)>35:
                    self.flip=mirrored_for("right" if self.inertia.vx>0 else "left",self.library.meta["dragRun"]["base_facing"])
                self.render(force=True)
            else:
                self.inertia.stop()
                self.director.request("idle",Director.DRAG,force=True)
                self.render(force=True)
            self.persist()
        return was_dragging

    def _try_perch(self):
        hit = WindowPerch.find_candidate(self.x, self.y, self.width, self.height, n.visible_app_windows())
        if not hit:
            return False
        hwnd, rect = hit
        self.x, self.y = self.perch.attach(hwnd, rect, self.x, self.width, self.height, pet_y=self.y)
        self.clamp()
        return True

    def advance_inertia(self,dt):
        if not self.inertia.active:return
        dx,dy=self.inertia.advance(dt)
        desired_x,desired_y=self.x+dx,self.y+dy
        self.x,self.y=desired_x,desired_y
        self.clamp()
        if abs(self.x-desired_x)>.01:self.inertia.vx=0
        if abs(self.y-desired_y)>.01:self.inertia.vy=0
        if self.dock_if_near_edge():
            self.persist()
        elif not self.inertia.active:
            if not self.motion_reduced:self.lift=3.0
            self.director.request("idle",Director.DRAG,force=True)
            self.scheduler.reset(time.monotonic(),('walk',))
            self.persist()

    def tick(self):
        now = time.monotonic()
        dt, self.last_tick = min(0.25, now - self.last_tick), now
        self.update_scene(now)
        if self.temporary_interaction_until and now>=self.temporary_interaction_until:
            if self.pressed:self.finish_drag(allow_dock=False)
            self.inertia.stop();self.target=None
            self.director.request('peek' if self.edge.side else 'idle',Director.DRAG,force=True)
            self.temporary_interaction_until=0
            self.apply_interaction_style()
            self.scheduler.note('交互','临时交互结束，恢复锁定与穿透偏好')
        prev_phase = self.session.phase
        event = self.session.poll()
        if event:
            if event == 'focus_done':
                self.stats.credit(self.session.session_id, 'focus', self.session.planned)
                self.care.record('focus')
            elif event == 'break_done':
                if prev_phase == 'focus':
                    self.stats.credit(self.session.session_id, 'focus', self.session.planned)
                    self.care.record('focus')
                self.stats.credit(self.session.session_id, 'break')
            if event in ('focus_done', 'break_done'):
                self.notes.set_focus_task(None)
                if self.settings and self.settings.notes and self.settings.notes.hwnd and n.user.IsWindowVisible(self.settings.notes.hwnd):
                    self.settings.notes.refresh()
            if self.player.action in self.focus_sit_actions() or self.director.intent in self.focus_sit_actions():
                self.director.request('idle', Director.SESSION, now=now)
            self.pending_notice = event
            if self.overlay:self.overlay.touch()
            if self.clock_sound and not (self.scene.quiet and self.dnd_mute_sound):n.user.MessageBeep(0x40)
            if self.scene.quiet:
                self.scheduler.note('计时结束', '勿扰中：计时正常推进，可在托盘查看；不补播动作', now)
                self.pending_notice = None
            self.save_progress()
        elif now-self.last_session_save>=15:
            self.save_progress()
        self.update_tray()
        self.run_gallery_action(now)
        self.update_proximity(now)
        self.run_automatic(now)
        suppressed = (self.safe_mode or self.scene.quiet or self.session.quiet
                      or not n.user.IsWindowVisible(self.hwnd) or self.pressed or self.dragging)
        rem = self.wellness.poll(now, suppressed=suppressed)
        if rem:
            kind, line = rem
            self.say(line)
            if not self.motion_reduced and not self.edge.side and self.player.action == 'idle':
                anim = 'drinkTea' if kind == 'water' and 'drinkTea' in self.library.frames else 'adjustGlasses'
                self.play(anim, once=True, priority=Director.AUTO)
            self.scheduler.note('健康提醒', '喝水提醒' if kind == 'water' else '起身活动提醒', now)
        if (self.session.quiet and not self.motion_reduced and not self.scene.quiet and not self.edge.side
                and not self.pressed and not self.dragging and not self.inertia.active
                and self.player.action == 'idle' and not self.director.pending):
            sits = self.focus_sit_actions()
            if sits:
                self.director.request(sits[0], Director.SESSION, now=now)
        if self.edge.side and not self.motion_reduced:
            self.x=self.edge.advance(dt)
        if self.perch.active and not self.dragging and n.user.IsWindowVisible(self.hwnd):
            rect = n.window_bounds(self.perch.hwnd) if self.window_perch and not self.scene.quiet else None
            area = n.work_area((rect[0] + rect[2]) / 2, rect[1]) if rect else n.work_area(self.x + self.width / 2, self.y + self.height / 2)
            pos = self.perch.follow(rect, area, self.width, self.height)
            if pos:
                self.x, self.y = pos
                self.perch_offset_y = 0.0 if self.motion_reduced else self.perch.settle_y(dt)
            else:
                self.perch_offset_y = 0.0
                self.clamp()
        else:
            self.perch_offset_y = 0.0
        if not self.dragging:self.lift=max(0,self.lift-dt*60)
        if self.overlay:self.overlay.update()
        if self.speech_bubble and self.bubble_until:
            self.speech_bubble.update(now)
            self.bubble_until = self.speech_bubble.until
        if self.capsule and self.capsule.visible:
            self.capsule.update(now)
        if not n.user.IsWindowVisible(self.hwnd):
            return
        if self.menu_open:
            return
        if self.pressed:
            # Native menus/capture can consume the release message; never get stuck dragging.
            if not (n.user.GetAsyncKeyState(1) & 0x8000):
                self.finish_drag()
            else:
                if self.dragging:
                    if not self.motion_reduced:self.director.advance(dt)
                    self.render()
                return
        self.advance_inertia(dt)
        finished = None if self.motion_reduced else self.director.advance(dt)
        if self.edge.side and self.player.action == 'idle':
            self.director.request('peek', Director.DRAG, force=True)
        if self.target is not None and self.player.action == "walk":
            delta = self.target - self.x
            walk = self.library.meta["walk"]
            cycle_ms = sum(walk.get("frame_durations_ms", [walk["duration_ms"]] * len(self.library.frames["walk"])))
            step = walk.get("cycle_distance", 80) * self.pixel_scale * dt / (cycle_ms / 1000)
            if abs(delta) <= step:
                self.x = self.target
                self.target = None
                self.director.request("idle", Director.SESSION, now=now)
                self.scheduler.reset(now,('walk',))
                self.persist()
            else:
                self.x += math.copysign(step, delta)
            self.clamp()
        if self.pending_notice and not self.director.protected and self.player.action not in ("sleep", "sleepEnter", "sleepExit"):
            self.say(speech.line(self.pending_notice))
            if self.pending_notice == "focus_done":
                self.play("happy", once=True, priority=Director.SESSION)
            self.pending_notice = None
            self.last_interact = now
        self.render()

    def run_automatic(self,now):
        reason=('安全模式' if self.safe_mode else '减少动态' if self.reduce_motion else
                self.scene.reason if self.scene.quiet else
                '正在专注' if self.session.quiet else '人物已隐藏' if not n.user.IsWindowVisible(self.hwnd) else
                '菜单或设置打开' if self.menu_open or (self.settings and self.settings.visible) else
                '正在拖动' if self.pressed or self.dragging else '惯性滑动中' if self.inertia.active else '')
        busy='动作播放中' if self.player.action!='idle' or self.director.pending or self.pending_notice else ''
        blockers={k:busy for k in self.scheduler.delays}
        enabled={'walk':self.auto_move,'random':self.auto_random,'sleep':self.auto_sleep,'speech':self.idle_chat}
        for k,on in enabled.items():
            if not on:blockers[k]='用户已关闭'
        if self.movement_locked:blockers['walk']='位置已锁定'
        if self.session.phase=='break':blockers['sleep']='休息计时中'
        event=self.scheduler.poll(now,reason,blockers)
        if event=='walk':accepted=self.start_walk(automatic=True)
        elif event=='random':
            weights={'adjustGlasses':2,'happy':2}
            if 'drinkTea' in self.library.frames:weights['drinkTea']=2
            if 'wave' in self.library.frames:weights['wave']=1
            for action in self.library.role('random'):
                weights[action]=self.library.meta[action].get('weight',1)
            chosen=self.variants.pick(weights) or 'adjustGlasses'
            accepted=self.play(chosen,once=True,priority=Director.AUTO)
            if not accepted and chosen!='adjustGlasses' and chosen not in self.library.frames:
                accepted=self.play('adjustGlasses',once=True,priority=Director.AUTO)
        elif event=='sleep':accepted=self.play('sleep',priority=Director.AUTO)
        elif event=='speech':self.say(speech.random_idle());accepted=True
        else:return
        if accepted:self.scheduler.record_started(event,now)
        self.scheduler.note(LABELS[event],'已开始' if accepted else '当前动作拒绝触发，不排队',now)

    def set_scale(self, value):
        value = max(0.5, min(2.0, round(value * 4) / 4))
        if value == self.scale:
            return
        if self.dragging:self.finish_drag(allow_dock=False)
        elif self.pressed:
            self.pressed=None
            n.user.ReleaseCapture()
        if self.inertia.active:
            self.inertia.stop()
            self.director.request("idle",Director.DRAG,force=True)
        if self.edge.side:self.undock()
        self.perch.clear()
        foot_x, foot_y = self.x + self.width / 2, self.y + self.height
        self.scale = value
        area=n.work_area(foot_x,foot_y)
        self.pixel_scale=round(fitted_scale(value,area,self.dpi),6)
        self.width, self.height = round(self.canvas_w * self.pixel_scale), round(self.canvas_h * self.pixel_scale)
        self.x, self.y = foot_x - self.width / 2, foot_y - self.height
        if self.target is not None:
            self.target = None
            self.director.request("idle", Director.USER, force=True)
        self.clamp()
        if self.debug_surface:
            self.debug_surface[1].close()
            self.debug_surface = None
        self.cache.clear()
        self.render(force=True)
        self.persist()
        self.say(f"当前大小：{int(value * 100)}%")

    def settings_values(self):
        position=self.edge.restore if self.edge.side else (self.x,self.y)
        return dict(x=round(position[0]), y=round(position[1]), scale=self.scale,
                             topmost=self.topmost, auto_move=self.auto_move, idle_chat=self.idle_chat,
                             auto_sleep=self.auto_sleep, chat_interval=self.chat_interval,
                             edge_peek=self.edge_peek,clock_sound=self.clock_sound,
                             drag_inertia=self.drag_inertia,focus_minutes=self.focus_minutes,break_minutes=self.break_minutes,
                             auto_random=self.auto_random,animation_frequency=self.animation_timing.frequency,
                             position_locked=self.position_locked,mouse_passthrough=self.mouse_passthrough,
                             reduce_motion=self.reduce_motion,
                             scene_mode=self.scene_mode,fullscreen_dnd=self.fullscreen_dnd,
                             dnd_hide_panel=self.dnd_hide_panel,dnd_mute_sound=self.dnd_mute_sound,
                             auto_budget=self.auto_budget,
                             opacity=self.opacity,wellness_minutes=self.wellness_minutes,
                             auto_start=self.auto_start,
                             window_perch=self.window_perch,boss_hotkey=self.boss_hotkey,
                             mouse_react=self.mouse_react,dock_click_notes=self.dock_click_notes,
                             action_packs=list(self.action_packs),
                             edge_spots={k:dict(v) for k,v in self.edge_spots.items()},
                             docked_on=self.docked_on,
                             **{f'{kind}_interval':seconds for kind,seconds in self.animation_timing.intervals.items()})

    def persist(self):
        if self.test_mode:return True
        try:
            save_config(self.settings_values())
            return True
        except OSError:
            log.exception("Cannot save settings")
            return False

    def save_progress(self):
        self.last_session_save=time.monotonic()
        if self.test_mode:return
        try:save_session(self.session)
        except OSError:log.exception("Cannot save focus progress")

    def toggle_visible(self):
        if n.user.IsWindowVisible(self.hwnd):
            if self.inertia.active:
                self.inertia.stop()
                self.director.request("idle",Director.DRAG,force=True)
            n.user.ShowWindow(self.hwnd, 0)
            if self.speech_bubble:self.speech_bubble.hide()
            if self.capsule:self.capsule.hide()
            self.bubble_until = 0
            if self.overlay:n.user.ShowWindow(self.overlay.hwnd,0)
            if self.settings and self.settings.notes and self.settings.notes.hwnd:
                self.settings.notes.hide()
            if self.debug_surface:
                self.debug_surface[1].close()
                self.debug_surface = None
            self.cache.clear()
            n.user.SetTimer(self.hwnd,1,1000,None)
        else:
            n.user.ShowWindow(self.hwnd, 4)
            n.user.SetTimer(self.hwnd,1,33,None)
            self.last_tick=time.monotonic()
            self.interact()
            self.render(force=True)

    def add_tray(self):
        data = n.NOTIFYICONDATA(cbSize=C.sizeof(n.NOTIFYICONDATA), hWnd=self.hwnd,
            uID=1, uFlags=1 | 2 | 4, uCallbackMessage=TRAY_MESSAGE,
            hIcon=self.icon_small, szTip="PixelPet · 右键打开菜单")
        if n.shell.Shell_NotifyIconW(0, C.byref(data)):
            self.tray = data
        else:
            self.tray=None
            self.mouse_passthrough=False
            self.apply_interaction_style()
            log.warning("System tray unavailable; use pet right-click menu")

    def update_tray(self):
        label = self.session.label
        if self.tray and label != self.tray_label:
            self.tray.szTip = f"PixelPet · {label}"[:127]
            old = self.tray.uFlags
            self.tray.uFlags = 4
            n.shell.Shell_NotifyIconW(1, C.byref(self.tray))
            self.tray.uFlags = old
            self.tray_label = label

    def begin_focus(self, minutes=None, note_id=None):
        self.manual_panel_until = time.monotonic() + 8
        self.pending_notice=None
        self.notes.set_focus_task(note_id)
        self.session.start(self.focus_minutes if minutes is None else minutes,self.break_minutes)
        self.save_progress()
        self.play("adjustGlasses", once=True, priority=Director.SESSION)
        task = self.notes.active_focus_note()
        self.say(f'开始专注：{task["text"]}' if task else speech.line("focus_start"))
        self.last_interact = time.monotonic()
        self.overlay.touch();self.overlay.update()

    def focus_note(self, note_id):
        if not self.notes.set_focus_task(note_id):
            return False
        self.begin_focus(note_id=note_id)
        return True

    def apply_settings(self, values):
        explicit_budget = 'auto_budget' in values and values['auto_budget'] != self.auto_budget
        values=validate_config({**self.settings_values(),**values})
        if values['mouse_passthrough'] and not self.tray:
            self.add_tray()
            if not self.tray:
                self.say('托盘不可用，无法开启穿透。其他设置尚未保存。')
                return False
        self.auto_move, self.idle_chat = values["auto_move"], values["idle_chat"]
        self.auto_sleep, self.chat_interval = values["auto_sleep"], values["chat_interval"]
        self.auto_random = values["auto_random"]
        self.topmost = values["topmost"]
        self.edge_peek=values["edge_peek"]
        self.clock_sound=values["clock_sound"]
        self.drag_inertia=values["drag_inertia"]
        self.focus_minutes,self.break_minutes=values["focus_minutes"],values["break_minutes"]
        self.position_locked=values['position_locked']
        self.mouse_passthrough=values['mouse_passthrough']
        self.reduce_motion=values['reduce_motion']
        if values['scene_mode'] != self.scene_mode and values['scene_mode'] in PRESETS:
            self.animation_timing=AnimationTiming({**values,**PRESETS[values['scene_mode']]})
            self.auto_budget = values['auto_budget'] if explicit_budget else SCENE_BUDGETS.get(values['scene_mode'], values['auto_budget'])
        else:
            self.auto_budget = values['auto_budget']
        self.scene_mode=values['scene_mode']
        self.fullscreen_dnd=values['fullscreen_dnd']
        self.dnd_hide_panel=values['dnd_hide_panel']
        self.dnd_mute_sound=values['dnd_mute_sound']
        self.opacity=values['opacity']
        if values['wellness_minutes'] != self.wellness_minutes:
            self.wellness_minutes=values['wellness_minutes']
            self.wellness.configure(self.wellness_minutes)
        if values['auto_start'] != self.auto_start:
            if self.test_mode or autostart.set_enabled(values['auto_start']):
                self.auto_start=values['auto_start']
        self.window_perch=values['window_perch']
        if not self.window_perch:self.perch.clear()
        self.boss_hotkey=values['boss_hotkey']
        self.sync_hotkey()
        self.mouse_react=values['mouse_react']
        self.dock_click_notes=values['dock_click_notes']
        if not self.mouse_react:
            self.update_proximity(time.monotonic(),None,False)
        self.scheduler.budget=self.auto_budget
        self.update_scene(time.monotonic(),sample=False)
        self.temporary_interaction_until=0
        if self.movement_locked or self.motion_reduced:
            if self.pressed:self.finish_drag(allow_dock=False)
            self.inertia.stop();self.target=None
            self.director.request('peek' if self.edge.side else 'idle',Director.DRAG,force=True)
            if self.edge.side and self.motion_reduced:self.x=self.edge.advance(1)
        self.configure_animation_cycles()
        self.apply_interaction_style()
        if not self.edge_peek:self.undock()
        if not self.drag_inertia and self.inertia.active:
            self.inertia.stop()
            self.director.request("idle",Director.DRAG,force=True)
        for hwnd in (self.hwnd, self.bubble):
            n.user.SetWindowPos(hwnd, W.HWND(-1 if self.topmost else -2), 0, 0, 0, 0, 0x13)
        if not self.auto_move and self.player.action in ("walk", "walkEnter"):
            self.play("idle", priority=Director.SESSION)
        self.set_scale(values["scale"])
        self.render(force=True)
        self.reset_automatic()
        saved=self.persist()
        self.say('陪伴设置已保存。' if saved else '已应用，但保存失败；请重试。')
        return saved

    def menu(self):
        self.last_interact = time.monotonic()
        self.reset_automatic(self.last_interact)
        if self.inertia.active:
            self.inertia.stop()
            self.director.request("idle",Director.DRAG,force=True)
            self.persist()
        if self.dragging:self.finish_drag(allow_dock=False)
        else:
            self.pressed=None;n.user.ReleaseCapture()
        self.overlay.touch()
        menu = n.checked(n.user.CreatePopupMenu())
        self.menu_open = True
        try:
            def append_items(target, entries):
                for entry in entries:
                    if isinstance(entry[0], str):
                        sub = n.checked(n.user.CreatePopupMenu())
                        n.checked(n.user.AppendMenuW(target, 0x10, sub, entry[0]))
                        append_items(sub, entry[1])
                        continue
                    command, label = entry
                    flags = 0x800 if command == 0 else 0
                    if (command == 6 and self.auto_move) or (command == 7 and self.topmost):
                        flags |= 8
                    if (command==19 and self.edge_peek) or (command==21 and self.clock_sound):flags|=8
                    if (command==26 and self.position_locked) or (command==27 and self.mouse_passthrough) or (command==28 and self.reduce_motion):flags|=8
                    if command==31 and self.fullscreen_dnd:flags|=8
                    if command in (32,33,34) and self.scene_mode==('quiet','daily','lively')[command-32]:flags|=8
                    if command in (42,43,44,45) and abs(self.opacity-(1.0,.8,.6,.4)[command-42])<.01:flags|=8
                    if command==52 and self.debug_overlay:flags|=8
                    if command==20 and not self.edge.side:flags|=1
                    if command==40 and (self.edge.side or not self.edge_peek or self.movement_locked):flags|=1
                    if (command == 8 and self.scale >= 2) or (command == 9 and self.scale <= 0.5):
                        flags |= 1
                    if command == 13 or (command in (16, 17) and self.session.phase not in ("focus", "break")):
                        flags |= 1
                    n.checked(n.user.AppendMenuW(target, flags, command, label))
            items = []
            if self.mouse_passthrough or self.position_locked or self.safe_mode:
                items += [(22, '恢复拖动和点击'), (23, '临时交互 · 15 秒'),
                          (25, '退出安全模式' if self.safe_mode else '一键安全模式'), (0, '')]
            items += [
                (13, self.session.label),
                (14, f"开始专注 · {self.focus_minutes} 分钟"),
                ('专注计时', [(15, '短时专注 · 5 分钟'), (16, '暂停 / 继续计时'), (17, '结束本轮计时'),
                               (21, '时钟提示音'), (0, ''), (38, '本地专注回顾…')]),
                (37, f'待办清单（{self.notes.open_count} 待办）…'),
                (53, '快捷操作胶囊（中键）'),
                (0, ''),
                ('动作与互动', [(2, '说句话'), (3, '开心跳跃'), (18, '扶眼镜'), (46, '喝杯热茶'), (47, '挥手打招呼'),
                               (4, '睡觉 / 唤醒'), (5, '走一小段'), (0, ''),
                               (49, '送一杯热茶 (+5)'), (50, '喂一块小点心 (+5)'), (51, '陪伴档案…'), (0, ''),
                               (48, '离开窗口栖息' if self.perch.active else '坐到顶层窗口上'),
                               (40, '停靠到边缘驻点'), (20, '回到桌面'),
                               (0, ''), (35, '动作图鉴…')]),
                ('场景与勿扰', [(30, '退出演示勿扰' if self.scene.presentation else '演示勿扰（临时）'),
                               (31, '全屏自动勿扰'), (0, ''),
                               (32, '节奏 · 安静'), (33, '节奏 · 日常'), (34, '节奏 · 活泼')]),
                ('窗口与恢复', [(1, '显示 / 隐藏'), (7, '总在最前'), (6, '自动散步'), (19, '边缘探头'), (0, ''),
                               (8, '放大 (+25%)'), (9, '缩小 (-25%)'), (10, '默认大小 (50%)'),
                               ('透明度', [(42, '100% 不透明'), (43, '80%'), (44, '60%'), (45, '40% 轻透')]), (0, ''),
                               (26, '锁定位置'), (27, '鼠标穿透'), (28, '减少动态'), (0, ''),
                               (22, '恢复拖动和点击'), (23, '临时交互 · 15 秒'), (24, '找回到主屏幕'),
                               (25, '退出安全模式' if self.safe_mode else '一键安全模式')]),
                ('扩展与工具', [(39, '动作扩展包…'), (29, '动作状态与原因…'), (52, '命中区与锚点调试'),
                               (36, '动画验收工作台…'), (41, '更新与备份…')]),
                (0, ''),
                (12, '陪伴设置…'),
                (11, '退出桌宠'),
            ]
            append_items(menu, items)
            cursor = W.POINT()
            n.user.GetCursorPos(C.byref(cursor))
            n.user.SetForegroundWindow(self.hwnd)
            command = n.user.TrackPopupMenu(menu, 0x100 | 2, cursor.x, cursor.y, 0, self.hwnd, None)
            n.user.PostMessageW(self.hwnd, 0, 0, 0)
        finally:
            n.user.DestroyMenu(menu)
            self.menu_open = False
            self.last_tick = time.monotonic()
        if command:
            self.command(command)

    def command(self, command):
        if command == 1:
            self.toggle_visible()
        elif command == 2:
            self.say(speech.random_idle())
        elif command == 3:
            self.play("happy", once=True)
        elif command == 4:
            self.play("idle" if self.player.action in ("sleep", "sleepEnter") else "sleep", priority=Director.SESSION)
        elif command == 5:
            self.start_walk()
        elif command == 6:
            self.auto_move = not self.auto_move
            if not self.auto_move and self.player.action in ("walk","walkEnter"):
                self.play("idle",priority=Director.SESSION)
            self.reset_automatic()
            self.persist()
        elif command == 7:
            self.topmost = not self.topmost
            for hwnd in (self.hwnd, self.bubble):
                n.user.SetWindowPos(hwnd, W.HWND(-1 if self.topmost else -2), 0, 0, 0, 0, 0x13)
            self.persist()
        elif command in (8, 9, 10):
            self.set_scale(self.scale + (0.25 if command == 8 else -0.25) if command != 10 else 0.5)
        elif command == 11:
            n.user.DestroyWindow(self.hwnd)
        elif command == 12:
            if not self.settings:
                from .settings_panel import SettingsPanel
                self.settings = SettingsPanel(self)
            self.settings.show()
        elif command in (14, 15):
            self.begin_focus(None if command == 14 else 5)
        elif command == 16:
            self.session.pause_resume()
            self.save_progress()
            self.say(speech.line("paused" if self.session.paused else "resumed"))
        elif command == 17:
            if self.session.phase == 'focus':
                self.stats.credit(self.session.session_id, 'partial', self.session.focused_seconds())
            self.session.stop()
            self.notes.set_focus_task(None)
            if self.settings and self.settings.notes and self.settings.notes.hwnd and n.user.IsWindowVisible(self.settings.notes.hwnd):
                self.settings.notes.refresh()
            if self.player.action in self.focus_sit_actions() or self.director.intent in self.focus_sit_actions():
                self.play('idle', priority=Director.SESSION)
            self.save_progress()
            self.overlay.update()
            self.pending_notice = None
            if self.director.pending and self.director.pending[0] == "adjustGlasses":
                self.director.pending = None
            self.say(speech.line("stopped"))
            self.last_interact = time.monotonic()
        elif command == 18:
            self.play("adjustGlasses", once=True)
        elif command==19:
            self.edge_peek=not self.edge_peek
            if not self.edge_peek:self.undock()
            self.persist()
        elif command==20:self.undock()
        elif command==21:
            self.clock_sound=not self.clock_sound;self.persist()
        elif command==22:self.recover_interaction()
        elif command==23:self.recover_interaction(temporary=True)
        elif command==24:self.find_pet()
        elif command==25:self.toggle_safe_mode()
        elif command==26:self.apply_settings({'position_locked':not self.position_locked})
        elif command==27:self.set_passthrough(not self.mouse_passthrough)
        elif command==28:self.apply_settings({'reduce_motion':not self.reduce_motion})
        elif command==29:
            if not self.settings:
                from .settings_panel import SettingsPanel
                self.settings=SettingsPanel(self)
            self.settings.show_status()
        elif command==30:self.toggle_presentation()
        elif command==31:self.apply_settings({'fullscreen_dnd':not self.fullscreen_dnd})
        elif command in (32,33,34):self.set_scene_mode(('quiet','daily','lively')[command-32])
        elif command==35:self.ensure_settings().show_catalog()
        elif command==36:self.open_workbench()
        elif command==37:
            panel=self.ensure_settings()
            if panel.notes and panel.notes.hwnd and n.user.IsWindowVisible(panel.notes.hwnd):
                panel.notes.hide()
            else:panel.show_notes()
        elif command==38:self.ensure_settings().show_stats()
        elif command==39:self.ensure_settings().show_packs()
        elif command==40:self.dock_to_saved_spot()
        elif command==41:self.ensure_settings().show_updater()
        elif command in (42,43,44,45):
            self.opacity=(1.0,.8,.6,.4)[command-42]
            self.render(force=True);self.persist()
        elif command==46:
            if self.play('drinkTea',once=True):self.say('泡了杯热茶，你也歇一小口吧。')
        elif command==47:
            if self.play('wave',once=True):self.say('Ciallo～ 我在这里陪着你呢！')
        elif command==48:self.perch_on_top_window()
        elif command==49:self.give_treat('tea')
        elif command==50:self.give_treat('snack')
        elif command==51:self.ensure_settings().show_care()
        elif command==52:
            self.debug_overlay=not self.debug_overlay
            self.render(force=True)
            self.say('已开启命中区与锚点调试（绿框=命中区，红十字=锚点）' if self.debug_overlay else '已关闭命中区与锚点调试。')
        elif command==53:
            if self.capsule:self.capsule.toggle()

    def _dispatch(self, hwnd, message, wp, lp):
        try:
            return self._message(hwnd, message, wp, lp)
        except Exception:
            log.exception("Window event failed: %s", hex(message))
            # Stop a repeating failure instead of logging the same error on every timer tick.
            if message == 0x113:
                n.user.KillTimer(hwnd, 1)
                n.user.PostMessageW(hwnd, 0x10, 0, 0)
            return n.user.DefWindowProcW(hwnd, message, wp, lp)

    def _message(self, hwnd, message, wp, lp):
        if message == 0x14:  # erase background: layered DIB supplies all pixels
            return 1
        if message == 0x21:
            return 3  # MA_NOACTIVATE
        if message == 0x113 and self.hwnd:
            self.tick()
            return 0
        if message == 0x201:  # mouse down
            if self.inertia.active:
                self.inertia.stop()
                self.director.request("idle",Director.DRAG,force=True)
            self.wake_click = self.player.action in ("sleep", "sleepEnter", "sleepExit")
            self.interact()
            p = W.POINT()
            n.user.GetCursorPos(C.byref(p))
            self.pressed = (p.x, p.y, self.x, self.y)
            self.drag_last_x=p.x
            self.inertia.begin(self.x,self.y)
            self.dragging = False
            n.user.SetCapture(hwnd)
            return 0
        if message == 0x200 and self.pressed:
            p = W.POINT()
            n.user.GetCursorPos(C.byref(p))
            self.drag_to(p.x,p.y)
            return 0
        if message == 0x202 and self.pressed:
            was_dragging = self.dragging
            self.finish_drag()
            if not was_dragging and self.wake_click:
                self.say(speech.line("wake"))
            elif not was_dragging and not self.suppress_click:
                if self.edge.side:
                    self.director.request('peek',Director.USER,force=True)
                    self.player.index=min(1,len(self.library.frames['peek'])-1)
                    self.render(force=True)
                    if self.dock_click_notes and not self.movement_locked:
                        self.command(37)
                    else:
                        self.scheduler.note('手动互动','边缘驻点：保持贴边与正面注视')
                else:
                    y = C.c_short((lp >> 16) & 0xffff).value
                    head = y < self.height * 0.55
                    if head:self.care.record('pet')
                    self.play("headClick" if head else "bodyClick", once=True)
                    self.say(random.choice(speech.HEAD_LINES if head else speech.BODY_LINES))
            self.suppress_click = False
            self.reset_automatic()
            self.persist()
            return 0
        if message == 0x203:  # double click
            self.pressed = None
            self.suppress_click = False
            n.user.ReleaseCapture()
            self.play("happy", once=True, priority=Director.SESSION, force=True)
            self.say("Ciallo～ 今天也一起加油！")
            return 0
        if message == 0x215:  # capture changed
            if self.dragging:self.finish_drag(allow_dock=False)
            else:self.pressed=None
            return 0
        if message == 0x20A:  # Ctrl + mouse wheel
            if wp & 8:
                delta = C.c_short((wp >> 16) & 0xffff).value
                self.set_scale(self.scale + (0.25 if delta > 0 else -0.25))
            return 0
        if message == 0x7B:  # context menu
            self.menu()
            return 0
        if message == 0x205:  # handle client right-button release explicitly
            self.menu()
            return 0
        if message == 0x208:  # middle-button release toggles quick capsule
            if self.capsule:self.capsule.toggle()
            return 0
        if message == 0x101 and (wp == 0x5D or (wp == 0x79 and n.user.GetAsyncKeyState(0x10) & 0x8000)):
            self.menu()
            return 0
        if message == TRAY_MESSAGE:
            if lp in (0x205, 0x7B):
                self.menu()
            elif lp == 0x202:
                self.toggle_visible()
            return 0
        if message == getattr(self, "taskbar_message", -1):
            self.add_tray()
            self.apply_interaction_style()
            return 0
        if message in (0x7E, 0x2E0, 0x1A):  # display, per-monitor DPI, work-area change
            if self.hwnd:
                dpi=(wp&0xffff) if message==0x2E0 else None
                rect=None
                if message==0x2E0 and lp:
                    supplied=C.cast(lp,C.POINTER(W.RECT)).contents
                    rect=W.RECT(supplied.left,supplied.top,supplied.right,supplied.bottom)
                post=self.pending_display is None
                self.pending_display=(dpi,rect)
                # UpdateLayeredWindow can deliver DPI messages synchronously. Defer cache
                # destruction until the active display call has released its GDI surface.
                if post:n.user.PostMessageW(hwnd,DISPLAY_UPDATE,0,0)
            return 0
        if message==DISPLAY_UPDATE:
            update=self.pending_display
            self.pending_display=None
            if update:self.recover_display(*update)
            return 0
        if message == 0x0312 and wp == 1:  # WM_HOTKEY (Ctrl+Alt+P)
            self.toggle_visible()
            return 0
        if message == 0x10:
            n.user.DestroyWindow(hwnd)
            return 0
        if message == 2:
            n.user.KillTimer(hwnd, 1)
            if self.running:
                n.user.PostQuitMessage(0)
            return 0
        return n.user.DefWindowProcW(hwnd, message, wp, lp)

    def run(self, show_settings=False):
        self.running = True
        if not self.tray:
            self.add_tray()
        self.apply_interaction_style()
        n.user.ShowWindow(self.hwnd, 4)
        if not self.edge.side and not self.motion_reduced and 'wave' in self.library.frames and not self.test_mode:
            self.play('wave', once=True, priority=Director.SESSION)
        self.say(("计时已恢复 · "+self.session.label) if self.restored_session and self.session.phase in ('focus','break','ready') else "Ciallo～ 右键我可以打开菜单")
        if show_settings:
            self.command(12)
        message = W.MSG()
        while True:
            result = n.user.GetMessageW(C.byref(message), None, 0, 0)
            if result == -1:
                raise C.WinError(C.get_last_error())
            if result == 0:
                break
            if self.settings and self.settings.handle_dialog_message(message):continue
            n.user.TranslateMessage(C.byref(message))
            n.user.DispatchMessageW(C.byref(message))

    def close(self):
        if self.closing:
            return
        self.closing = True
        if hasattr(self, "config"):
            self.persist()
        if hasattr(self,'session'):
            self.save_progress()
        if self.hotkey_active and self.hwnd:
            n.user.UnregisterHotKey(self.hwnd, 1)
            self.hotkey_active = False
        if self.tray:
            n.shell.Shell_NotifyIconW(2, C.byref(self.tray))
        if self.settings:
            self.settings.close()
        if self.speech_bubble:
            self.speech_bubble.close()
            self.speech_bubble = None
        if self.capsule:
            self.capsule.close()
            self.capsule = None
        if self.overlay:
            self.overlay.close()
        if self.hwnd and n.user.IsWindow(self.hwnd):
            n.user.DestroyWindow(self.hwnd)
        self.bubble = self.hwnd = None
        if self.debug_surface:
            self.debug_surface[1].close()
            self.debug_surface = None
        self.cache.clear()
        if self.registered:
            n.user.UnregisterClassW(CLASS_NAME, self.class_instance)
        for icon in (self.icon_big, self.icon_small):
            if icon:
                n.user.DestroyIcon(icon)
        self.icon_big = self.icon_small = None
        self.imaging.close()
        if self.ui_font:n.gdi.DeleteObject(self.ui_font);self.ui_font=None
