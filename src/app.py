"""Lean native Windows PixelPet coordinator wiring core engine, overlays and Control Hub."""
import ctypes as C
from ctypes import wintypes as W
import logging
import math
import random
import time

from .core import speech
from .core.config import load_config, save_config, spot_key, validate_config
from .core.desktop import (
    DragInertia, EdgeDock, WindowPerch, clamped_position, dragged_position,
    fitted_scale, horizontal_clip, inward_direction, mirrored_for,
)
from .core.director import Director, VariantPicker
from .core.focus import FocusSession, FocusStats, load_session, save_session
from .core.notes import Celebration, NoteStore
from .core.scheduler import ActionScheduler, Proximity, SCENE_PRESETS, SceneState, WellnessReminder, cursor_ratio
from .core.sprites import Player, SpriteCache, SpriteLibrary
from .platform import autostart, paths
from .platform import win32 as w
from .ui.overlays import FocusOverlay, QuickCapsule, SpeechBubble

TITLE = "PixelPet"
CLASS_NAME = "PixelPetWindowV2"
TRAY_MESSAGE = 0x8001
DISPLAY_UPDATE = 0x8002
log = logging.getLogger(__name__)


class PetApp:
    def __init__(self, test_mode: bool = False, preview: bool = False):
        self.test_mode = test_mode
        self.imaging = w.Imaging()
        self.library = SpriteLibrary()
        self.cache = SpriteCache(self.imaging, w.Surface)
        self.player = Player(self.library)
        self.director = Director(self.player)

        self.hwnd = self.tray = None
        self.overlay: FocusOverlay | None = None
        self.speech_bubble: SpeechBubble | None = None
        self.capsule: QuickCapsule | None = None
        self.hub = None
        self.icon_big = self.icon_small = None
        self.registered = self.closing = self.running = self.menu_open = False
        self.hotkey_active = False

        self.edge = EdgeDock()
        self.perch = WindowPerch()
        self.perch_offset_y = 0.0
        self.inertia = DragInertia()
        self.clip_key = None
        self.lift = 0.0
        self.dpi = 96
        self.pixel_scale = 0.5
        self.displays = w.monitor_layout()
        self.drag_area = None
        self.pending_display = None
        self.drag_last_x = 0

        self.safe_mode = False
        self.scene = SceneState()
        self.manual_panel_until = 0.0
        self.next_scene_check = 0.0
        self.next_proximity_check = 0.0
        self.proximity_action: str | None = None
        self.temporary_interaction_until = 0.0

        self.class_instance = w.kernel.GetModuleHandleW(None)
        self.callback = w.WNDPROC(self._dispatch)
        self.class_definition = w.WNDCLASS(
            style=0x0008,  # CS_DBLCLKS
            lpfnWndProc=self.callback,
            hInstance=self.class_instance,
            hCursor=w.user.LoadCursorW(None, C.c_void_p(32512)),
            lpszClassName=CLASS_NAME,
        )

        try:
            icon_path = str(paths.ROOT / "assets/app.ico")
            self.icon_big = w.checked(w.user.LoadImageW(None, icon_path, 1, 48, 48, 0x10))
            self.icon_small = w.checked(w.user.LoadImageW(None, icon_path, 1, 16, 16, 0x10))
            self.class_definition.hIcon = self.icon_big

            cfg = validate_config({}) if test_mode else load_config()
            self._load_config_fields(cfg)

            data_dir = None if test_mode else paths.DATA_DIR
            self.notes = NoteStore(None if not data_dir else data_dir / "notes.json")
            self.celebration = Celebration()
            self.stats = FocusStats(None if not data_dir else data_dir / "focus_stats.json")
            self.proximity = Proximity()
            self.variants = VariantPicker()
            self.session = FocusSession()
            self.restored_session = False if test_mode else load_session(self.session)
            if self.restored_session and self.session.offline_events:
                if "focus_done" in self.session.offline_events:
                    self.stats.credit(self.session.session_id, "focus", self.session.planned)
                if "break_done" in self.session.offline_events:
                    self.stats.credit(self.session.session_id, "break")
                self.session.offline_events.clear()
            self.last_session_save = time.monotonic()

            self.wellness = WellnessReminder(self.wellness_minutes)
            self._configure_cycles()

            self.wake_click = False
            self.pending_notice: str | None = None
            self.tray_label = ""
            self.flip = False
            self.canvas_w, self.canvas_h = self.library.canvas
            self.width = round(self.canvas_w * self.scale)
            self.height = round(self.canvas_h * self.scale)
            if self.x is None or self.y is None:
                left, top, right, bottom = w.work_area(0, 0)
                self.x, self.y = float(right - self.width - 100), float(bottom - self.height - 30)
            else:
                self.x, self.y = float(self.x), float(self.y)

            self.pressed = None
            self.dragging = False
            self.suppress_click = False
            self.target: float | None = None
            now = time.monotonic()
            self.last_tick = self.last_interact = now
            self.scheduler = ActionScheduler(self._auto_delays(), now, budget=self._preset["budget"])
            self.last_render = None

            self.taskbar_message = w.user.RegisterWindowMessageW("TaskbarCreated")
            w.checked(w.user.RegisterClassW(C.byref(self.class_definition)))
            self.registered = True
            ex = 0x80000 | 0x40000 | 0x08000000 | (8 if self.topmost else 0)
            self.hwnd = w.checked(w.user.CreateWindowExW(
                ex, CLASS_NAME, TITLE + (" · Preview" if preview else ""), 0x80000000,
                round(self.x), round(self.y), self.width, self.height, None, None, self.class_instance, None,
            ))
            w.user.SendMessageW(self.hwnd, 0x80, 1, self.icon_big)
            w.user.SendMessageW(self.hwnd, 0x80, 0, self.icon_small)

            self.overlay = FocusOverlay(self)
            self.speech_bubble = SpeechBubble(self)
            self.capsule = QuickCapsule(self)

            self.dpi = w.user.GetDpiForWindow(self.hwnd) or 96
            self.clamp()
            if not test_mode and self.edge_peek and self.docked_on:
                self.restore_edge_spot()
            self.sync_hotkey()
            self.render(force=True)
            w.checked(w.user.SetTimer(self.hwnd, 1, 33, None))
        except Exception:
            self.close()
            raise

    # ------------------------------------------------------------------
    # Configuration & State Helpers
    # ------------------------------------------------------------------
    def _load_config_fields(self, cfg: dict):
        self.x, self.y = cfg["x"], cfg["y"]
        self.theme_name = cfg["theme"]
        self.scale = cfg["scale"]
        self.opacity = cfg["opacity"]
        self.topmost = cfg["topmost"]
        self.reduce_motion = cfg["reduce_motion"]
        self.window_perch = cfg["window_perch"]
        self.auto_start = cfg["auto_start"] if self.test_mode else autostart.is_enabled()
        self.boss_hotkey = cfg["boss_hotkey"]
        self.position_locked = cfg["position_locked"]
        self.mouse_passthrough = cfg["mouse_passthrough"]
        self.scene_mode = cfg["scene_mode"]
        self.idle_chat = cfg["idle_chat"]
        self.chat_interval = cfg["chat_interval"]
        self.auto_move = cfg["auto_move"]
        self.auto_random = cfg["auto_random"]
        self.auto_sleep = cfg["auto_sleep"]
        self.edge_peek = cfg["edge_peek"]
        self.mouse_react = cfg["mouse_react"]
        self.focus_minutes = cfg["focus_minutes"]
        self.break_minutes = cfg["break_minutes"]
        self.clock_sound = cfg["clock_sound"]
        self.wellness_minutes = cfg["wellness_minutes"]
        self.fullscreen_dnd = cfg["fullscreen_dnd"]
        self.dnd_quiet = cfg["dnd_quiet"]
        self.edge_spots = {k: dict(v) for k, v in cfg["edge_spots"].items()}
        self.docked_on = cfg["docked_on"]

    def settings_values(self) -> dict:
        pos = self.edge.restore if self.edge.side else (self.x, self.y)
        return {
            "x": round(pos[0]), "y": round(pos[1]),
            "theme": self.theme_name, "scale": self.scale, "opacity": self.opacity,
            "topmost": self.topmost, "reduce_motion": self.reduce_motion,
            "window_perch": self.window_perch, "auto_start": self.auto_start,
            "boss_hotkey": self.boss_hotkey, "position_locked": self.position_locked,
            "mouse_passthrough": self.mouse_passthrough, "scene_mode": self.scene_mode,
            "idle_chat": self.idle_chat, "chat_interval": self.chat_interval,
            "auto_move": self.auto_move, "auto_random": self.auto_random,
            "auto_sleep": self.auto_sleep, "edge_peek": self.edge_peek,
            "mouse_react": self.mouse_react, "focus_minutes": self.focus_minutes,
            "break_minutes": self.break_minutes, "clock_sound": self.clock_sound,
            "wellness_minutes": self.wellness_minutes, "fullscreen_dnd": self.fullscreen_dnd,
            "dnd_quiet": self.dnd_quiet,
            "edge_spots": {k: dict(v) for k, v in self.edge_spots.items()},
            "docked_on": self.docked_on,
        }

    @property
    def _preset(self) -> dict:
        return SCENE_PRESETS.get(self.scene_mode, SCENE_PRESETS["daily"])

    @property
    def motion_reduced(self) -> bool:
        return self.reduce_motion or self.safe_mode

    @property
    def interaction_temporary(self) -> bool:
        return time.monotonic() < self.temporary_interaction_until

    @property
    def movement_locked(self) -> bool:
        return self.position_locked and not self.safe_mode and not self.interaction_temporary

    @property
    def panel_suppressed(self) -> bool:
        return self.scene.quiet and self.dnd_quiet and time.monotonic() >= self.manual_panel_until

    def _auto_delays(self) -> dict[str, float]:
        p = self._preset
        return {
            "walk": p["walk"],
            "random": p["random"],
            "sleep": p["sleep"],
            "speech": float(self.chat_interval),
        }

    def _configure_cycles(self):
        p = self._preset
        for action in ("idle", "peek"):
            self.player.set_cycle_interval(
                action, math.inf if (self.motion_reduced or self.scene.quiet) else p[action]
            )

    def _reset_automatic(self, now: float | None = None):
        self.scheduler.budget = self._preset["budget"]
        self.scheduler.configure(self._auto_delays(), time.monotonic() if now is None else now)

    def persist(self) -> bool:
        if self.test_mode:
            return True
        try:
            save_config(self.settings_values())
            return True
        except OSError:
            log.exception("Cannot save settings")
            return False

    def save_progress(self):
        self.last_session_save = time.monotonic()
        if self.test_mode:
            return
        try:
            save_session(self.session)
        except OSError:
            log.exception("Cannot save focus progress")

    # ------------------------------------------------------------------
    # Hub, Theme & Overlays
    # ------------------------------------------------------------------
    def ensure_hub(self):
        if not self.hub:
            from .ui.hub import PixelPetHub
            self.hub = PixelPetHub(self)
        return self.hub

    def open_hub(self, tab: str = "todo", beside_pet: bool = False):
        hub = self.ensure_hub()
        hub.open(tab=tab, beside_pet=beside_pet)

    def set_theme(self, name: str):
        if name not in ("light", "dark") or name == self.theme_name:
            return
        self.theme_name = name
        if self.overlay:
            self.overlay.update(force=True)
        if self.speech_bubble and self.speech_bubble.until:
            self.speech_bubble.update(force=True)
        if self.capsule and self.capsule.visible:
            self.capsule.update(force=True)
        if self.hub:
            self.hub.sync_theme()
        self.persist()

    def _sync_all_topmost(self):
        """Synchronize Z-order across pet window and every floating overlay."""
        z = W.HWND(-1 if self.topmost else -2)
        if self.hwnd and w.user.IsWindow(self.hwnd):
            w.user.SetWindowPos(self.hwnd, z, 0, 0, 0, 0, 0x13)
        for ov in (self.overlay, self.speech_bubble, self.capsule):
            if ov:
                ov.sync_topmost()

    def say(self, text: str):
        if self.speech_bubble:
            self.speech_bubble.show(text, 4.2)

    # ------------------------------------------------------------------
    # Rendering & Geometry
    # ------------------------------------------------------------------
    def clamp(self, area=None):
        if self.edge.side:
            _, top, _, bottom = self.edge.area
            self.y = max(top, min(self.y, max(top, bottom - self.height)))
            return
        left, top, right, bottom = area or self.drag_area or w.work_area(self.x + self.width / 2, self.y + self.height / 2)
        area = (left, top, right, bottom)
        self.pixel_scale = round(fitted_scale(0.5 if self.safe_mode else self.scale, area, self.dpi), 6)
        self.width = round(self.canvas_w * self.pixel_scale)
        self.height = round(self.canvas_h * self.pixel_scale)
        if self.dragging:
            self.x, self.y = dragged_position(self.x, self.y, self.width, self.height, area, [m["work"] for m in self.displays])
        else:
            self.x, self.y = clamped_position(self.x, self.y, self.width, self.height, area)

    def render(self, force: bool = False):
        ax, ay = self.player.anchor
        if self.flip:
            ax = self.canvas_w - ax
        rx = self.x + (256.0 - ax) * self.pixel_scale
        ry = self.y + (496.0 - ay) * self.pixel_scale - self.lift + self.perch_offset_y
        alpha = 255 if self.safe_mode else round(255 * self.opacity)
        key = (self.player.action, self.player.index, self.pixel_scale, self.flip, round(rx), round(ry), alpha)
        if force or key != self.last_render:
            self.cache.get(self.player, self.pixel_scale, self.flip).display(self.hwnd, rx, ry, alpha=alpha)
            self.last_render = key
        if self.edge.side:
            l, r = horizontal_clip(rx, self.width, self.edge.area)
            clip = (l, r, self.height)
            if clip != self.clip_key:
                region = w.checked(w.gdi.CreateRectRgn(l, 0, max(l + 1, r), self.height))
                if not w.user.SetWindowRgn(self.hwnd, region, True):
                    w.gdi.DeleteObject(region)
                    raise C.WinError(C.get_last_error())
                self.clip_key = clip
        elif self.clip_key is not None:
            w.user.SetWindowRgn(self.hwnd, None, True)
            self.clip_key = None
        if self.overlay:
            self.overlay.update()
        if self.speech_bubble and self.speech_bubble.until:
            self.speech_bubble.update()
        if self.capsule and self.capsule.visible:
            self.capsule.update()

    # ------------------------------------------------------------------
    # Settings Application (Single atomic persist, zero duplicate bubbles)
    # ------------------------------------------------------------------
    def apply_settings(self, patch: dict, silent: bool = False) -> bool:
        values = validate_config({**self.settings_values(), **patch})
        if values["mouse_passthrough"] and not self.tray:
            self.add_tray()
            if not self.tray:
                if not silent:
                    self.say("托盘不可用，无法开启鼠标穿透。")
                return False

        old_scale = self.scale
        old_theme = self.theme_name
        self.theme_name = values["theme"]
        self.opacity = values["opacity"]
        self.topmost = values["topmost"]
        self.reduce_motion = values["reduce_motion"]
        self.window_perch = values["window_perch"]
        if not self.window_perch:
            self.perch.clear()
        self.boss_hotkey = values["boss_hotkey"]
        self.sync_hotkey()
        if values["auto_start"] != self.auto_start:
            if self.test_mode or autostart.set_enabled(values["auto_start"]):
                self.auto_start = values["auto_start"]
        self.position_locked = values["position_locked"]
        self.mouse_passthrough = values["mouse_passthrough"]
        self.scene_mode = values["scene_mode"]
        self.idle_chat = values["idle_chat"]
        self.chat_interval = values["chat_interval"]
        self.auto_move = values["auto_move"]
        self.auto_random = values["auto_random"]
        self.auto_sleep = values["auto_sleep"]
        self.edge_peek = values["edge_peek"]
        self.mouse_react = values["mouse_react"]
        self.focus_minutes = values["focus_minutes"]
        self.break_minutes = values["break_minutes"]
        self.clock_sound = values["clock_sound"]
        if values["wellness_minutes"] != self.wellness_minutes:
            self.wellness_minutes = values["wellness_minutes"]
            self.wellness.configure(self.wellness_minutes)
        self.fullscreen_dnd = values["fullscreen_dnd"]
        self.dnd_quiet = values["dnd_quiet"]

        if not self.mouse_react:
            self.update_proximity(time.monotonic(), None, sample=False)
        self.update_scene(time.monotonic(), sample=False)
        self.temporary_interaction_until = 0.0
        if self.movement_locked or self.motion_reduced:
            if self.pressed:
                self.finish_drag(allow_dock=False)
            self.inertia.stop()
            self.target = None
            self.director.request("peek" if self.edge.side else "idle", Director.DRAG, force=True)
            if self.edge.side and self.motion_reduced:
                self.x = self.edge.advance(1.0)
        if not self.edge_peek:
            self.undock()
        if not self.auto_move and self.player.action in ("walk", "walkEnter"):
            self.play("idle", priority=Director.SESSION)

        self._configure_cycles()
        self.apply_interaction_style()
        self._sync_all_topmost()

        if values["scale"] != old_scale:
            self._apply_scale_geometry(values["scale"])

        if self.theme_name != old_theme and self.hub:
            self.hub.sync_theme()
        elif self.hub and self.hub.visible:
            self.hub.invalidate()

        if self.overlay:
            self.overlay.update(force=True)
        if self.speech_bubble and self.speech_bubble.until:
            self.speech_bubble.update(force=True)
        self.render(force=True)
        self._reset_automatic()
        saved = self.persist()
        if not silent:
            self.say("设置已保存。" if saved else "已应用，但写入配置文件失败。")
        return saved

    def _apply_scale_geometry(self, value: float):
        value = max(0.5, min(2.0, round(value * 4) / 4))
        if self.dragging:
            self.finish_drag(allow_dock=False)
        elif self.pressed:
            self.pressed = None
            w.user.ReleaseCapture()
        if self.inertia.active:
            self.inertia.stop()
            self.director.request("idle", Director.DRAG, force=True)
        if self.edge.side:
            self.undock()
        self.perch.clear()
        foot_x, foot_y = self.x + self.width / 2.0, self.y + self.height
        self.scale = value
        area = w.work_area(foot_x, foot_y)
        self.pixel_scale = round(fitted_scale(value, area, self.dpi), 6)
        self.width = round(self.canvas_w * self.pixel_scale)
        self.height = round(self.canvas_h * self.pixel_scale)
        self.x, self.y = foot_x - self.width / 2.0, foot_y - self.height
        if self.target is not None:
            self.target = None
            self.director.request("idle", Director.USER, force=True)
        self.clamp()
        self.cache.clear()

    def set_scale(self, value: float):
        value = max(0.5, min(2.0, round(value * 4) / 4))
        if value == self.scale:
            return
        self._apply_scale_geometry(value)
        self.render(force=True)
        self.persist()
        if self.hub and self.hub.visible:
            self.hub.invalidate()
        self.say(f"当前大小：{int(value * 100)}%")

    def set_scene_mode(self, mode: str, silent: bool = False):
        if mode not in SCENE_PRESETS:
            return
        self.apply_settings({"scene_mode": mode}, silent=True)
        if not silent:
            self.say(f"陪伴节奏已切换为：{SCENE_PRESETS[mode]['label']}")

    # ------------------------------------------------------------------
    # Actions, Focus & Todo Linkage
    # ------------------------------------------------------------------
    def play(self, action: str, once: bool = False, priority: int = Director.USER, force: bool = False) -> bool:
        if self.motion_reduced and action not in ("idle", "peek"):
            return False
        if self.edge.side and action != "peek":
            if self.movement_locked:
                if action not in ("headClick", "bodyClick", "happy", "adjustGlasses"):
                    return False
                self.director.request("peek", priority, force=True)
                self.player.index = min(1, self.library.frame_count("peek") - 1)
                self._reset_automatic()
                self.render(force=True)
                return True
            self.undock()
        if not self.director.request(action, priority, once, force):
            return False
        if action != "dragRun":
            self.inertia.stop()
        self.target = None
        if priority >= Director.USER:
            self._reset_automatic()
        self.render()
        return True

    def serve_tea(self):
        self.interact()
        self.director.last_user = -math.inf
        self.play("drinkTea" if "drinkTea" in self.library.paths else "happy", once=True, priority=Director.USER)
        self.say(speech.random_tea())

    def begin_focus(self, minutes: int | None = None, note_id: int | None = None):
        self.manual_panel_until = time.monotonic() + 8.0
        self.pending_notice = None
        self.notes.set_focus_task(note_id)
        self.session.start(self.focus_minutes if minutes is None else minutes, self.break_minutes)
        self.save_progress()
        self.play("adjustGlasses", once=True, priority=Director.SESSION)
        task = self.notes.active_focus_note()
        self.say(f"开始专注：{task['text']}" if task else speech.line("focus_start"))
        self.last_interact = time.monotonic()
        if self.overlay:
            self.overlay.touch()
            self.overlay.update(force=True)
        if self.hub and self.hub.visible:
            self.hub.invalidate()

    def focus_note(self, note_id: int) -> bool:
        if not self.notes.set_focus_task(note_id):
            return False
        self.begin_focus(note_id=note_id)
        return True

    def toggle_pause_focus(self):
        if not self.session.active:
            return
        self.session.pause_resume()
        self.save_progress()
        self.say(speech.line("paused" if self.session.paused else "resumed"))
        if self.overlay:
            self.overlay.update(force=True)
        if self.hub and self.hub.visible:
            self.hub.invalidate()

    def stop_focus(self):
        if not self.session.active:
            return
        if self.session.phase == "focus":
            self.stats.credit(self.session.session_id, "partial", self.session.focused_seconds())
        self.session.stop()
        self.notes.set_focus_task(None)
        if self.player.action == "focusSit" or self.director.intent == "focusSit":
            self.play("idle", priority=Director.SESSION)
        self.save_progress()
        if self.overlay:
            self.overlay.update(force=True)
        self.pending_notice = None
        if self.director.pending and self.director.pending[0] == "adjustGlasses":
            self.director.pending = None
        self.say(speech.line("stopped"))
        self.last_interact = time.monotonic()
        if self.hub and self.hub.visible:
            self.hub.invalidate()

    def complete_note_by_id(self, note_id: int) -> bool:
        if not self.notes.complete_by_id(note_id):
            return False
        if self.overlay:
            self.overlay.update(force=True)
        mode = self.celebration.decide(
            scene_quiet=self.scene.quiet, focusing=self.session.quiet, reduced=self.motion_reduced
        )
        if mode == "happy":
            self.director.last_user = -math.inf
            self.play("happy", once=True, priority=Director.USER)
            self.say(speech.line("task_done"))
        elif mode == "bubble":
            self.say(speech.line("task_done"))
        return True

    # ------------------------------------------------------------------
    # Movement, Docking, Perching & Display Recovery
    # ------------------------------------------------------------------
    def interact(self):
        self.last_interact = time.monotonic()
        self.manual_panel_until = self.last_interact + 8.0
        self._reset_automatic(self.last_interact)
        if self.overlay:
            self.overlay.touch()
        if self.player.action in ("sleep", "sleepEnter"):
            self.play("idle", priority=Director.SESSION)

    def start_walk(self, automatic: bool = False) -> bool:
        if (
            self.session.quiet or self.edge.side or self.perch.active
            or self.dragging or self.inertia.active or self.movement_locked or self.motion_reduced
        ):
            return False
        left, _, right, _ = w.work_area(self.x + self.width / 2, self.y)
        low, high = left + 8, right - self.width - 8
        if high <= low:
            return False
        choices = [max(low, min(high, self.x + d)) for d in (-180, -100, 100, 180)]
        choices = [x for x in choices if abs(x - self.x) > 20]
        if not choices or not self.director.request("walk", Director.AUTO if automatic else Director.USER):
            return False
        self.target = random.choice(choices)
        self.flip = mirrored_for("right" if self.target > self.x else "left", self.library.meta["walk"].get("base_facing", "left"))
        return True

    def undock(self):
        if not self.edge.side:
            return
        direction = inward_direction(self.edge.side)
        restore = self.edge.clear()
        self.docked_on = None
        if restore:
            self.x, self.y = restore
        self.lift = 0.0
        self.director.request("idle", Director.DRAG, force=True)
        self.flip = mirrored_for(direction, self.library.meta["idle"].get("base_facing", "left"))
        self.clamp()
        self.render(force=True)

    def _begin_dock(self, side: str, area):
        self.perch.clear()
        self.inertia.stop()
        grip = self.library.meta["peek"].get("grip_x", 160)
        self.edge.begin(side, area, self.x, self.y, self.width, self.pixel_scale, grip_x=grip)
        if self.motion_reduced:
            self.x = self.edge.advance(1.0)
        key = spot_key(area)
        self.edge_spots[key] = {"side": side, "y": round(self.y)}
        self.docked_on = key
        self.lift = 0.0
        self.target = None
        self.flip = mirrored_for(inward_direction(side), self.library.meta["peek"]["base_facing"])
        self.director.request("peek", Director.DRAG, force=True)
        self.render(force=True)

    def dock_if_near_edge(self) -> bool:
        area = w.work_area(self.x + self.width / 2, self.y + self.height / 2)
        side = EdgeDock.choose(self.x, self.width, area) if self.edge_peek else None
        if not side:
            return False
        self._begin_dock(side, area)
        return True

    def dock_to_saved_spot(self) -> bool:
        if not self.edge_peek or self.movement_locked or self.edge.side:
            return False
        area = w.work_area(self.x + self.width / 2, self.y + self.height / 2)
        saved = self.edge_spots.get(spot_key(area))
        side = saved["side"] if saved else ("right" if self.x + self.width / 2 >= (area[0] + area[2]) / 2 else "left")
        if saved:
            self.y = max(area[1], min(saved["y"], max(area[1], area[3] - self.height)))
        self._begin_dock(side, area)
        self.persist()
        return True

    def restore_edge_spot(self) -> bool:
        if not self.docked_on or self.docked_on not in self.edge_spots:
            self.docked_on = None
            return False
        area = next((tuple(m["work"]) for m in self.displays if spot_key(m["work"]) == self.docked_on), None)
        if not area:
            self.docked_on = None
            self.clamp()
            return False
        spot = self.edge_spots[self.docked_on]
        self.y = max(area[1], min(spot["y"], max(area[1], area[3] - self.height)))
        self.x = area[0] if spot["side"] == "left" else max(area[0], area[2] - self.width)
        self._begin_dock(spot["side"], area)
        self.x = self.edge.advance(1.0)
        return True

    def perch_on_top_window(self) -> bool:
        if self.perch.active:
            self.perch.clear()
            self.perch_offset_y = 0.0
            self.clamp()
            self.render(force=True)
            self.say("回到桌面啦。")
            return True
        if not self.window_perch or self.movement_locked:
            return False
        if self.edge.side:
            self.undock()
        for hwnd, rect in w.visible_app_windows():
            left, top, right, bottom = rect
            area = w.work_area((left + right) / 2, top)
            if right - left >= max(140, self.width * 0.7) and area[1] + 24 <= top <= area[3] - 24:
                self.x, self.y = self.perch.attach(hwnd, rect, (left + right - self.width) / 2, self.width, self.height, pet_y=self.y)
                self.clamp()
                self.render(force=True)
                self.say("坐到窗口顶部陪着你啦。")
                return True
        self.say("附近没有合适高度的应用窗口。")
        return False

    def drag_to(self, cx: int, cy: int):
        if not self.pressed or self.movement_locked:
            return
        px, py, ox, oy = self.pressed
        if not self.dragging and abs(cx - px) + abs(cy - py) <= 5:
            return
        if not self.dragging:
            self.perch.clear()
            self.perch_offset_y = 0.0
            if self.capsule:
                self.capsule.hide()
            if self.edge.side:
                self.undock()
                ox, oy = self.x, self.y
                self.pressed = (cx, cy, ox, oy)
                px, py = cx, cy
            if not self.motion_reduced:
                self.play("dragRun", priority=Director.DRAG, force=True)
            self.dragging = True
            self.lift = 0.0
            self.drag_last_x = px
        dx = cx - self.drag_last_x
        if abs(dx) > 2:
            self.flip = mirrored_for("right" if dx > 0 else "left", self.library.meta["dragRun"]["base_facing"])
            self.drag_last_x = cx
        self.x, self.y = ox + cx - px, oy + cy - py
        self.drag_area = w.work_area(cx, cy)
        self.clamp()
        self.inertia.sample(self.x, self.y)
        if self.overlay:
            self.overlay.touch()
        self.render()

    def finish_drag(self, allow_dock: bool = True) -> bool:
        was = self.dragging
        self.pressed, self.dragging = None, False
        w.user.ReleaseCapture()
        if was:
            self.clamp()
            self.drag_area = None
            if allow_dock and self.dock_if_near_edge():
                pass
            elif allow_dock and self.window_perch and not self.motion_reduced and self._try_perch():
                self.inertia.stop()
                self.director.request("idle", Director.DRAG, force=True)
                self.render(force=True)
            elif allow_dock and not self.motion_reduced and self.inertia.release():
                self.target = None
                if abs(self.inertia.vx) > 35:
                    self.flip = mirrored_for("right" if self.inertia.vx > 0 else "left", self.library.meta["dragRun"]["base_facing"])
                self.render(force=True)
            else:
                self.inertia.stop()
                self.director.request("idle", Director.DRAG, force=True)
                self.render(force=True)
            self.persist()
        return was

    def _try_perch(self) -> bool:
        hit = WindowPerch.find_candidate(self.x, self.y, self.width, self.height, w.visible_app_windows())
        if not hit:
            return False
        hwnd, rect = hit
        self.x, self.y = self.perch.attach(hwnd, rect, self.x, self.width, self.height, pet_y=self.y)
        self.clamp()
        return True

    def _advance_inertia(self, dt: float):
        if not self.inertia.active:
            return
        dx, dy = self.inertia.advance(dt)
        desired_x, desired_y = self.x + dx, self.y + dy
        self.x, self.y = desired_x, desired_y
        self.clamp()
        if abs(self.x - desired_x) > 0.01:
            self.inertia.vx = 0.0
        if abs(self.y - desired_y) > 0.01:
            self.inertia.vy = 0.0
        if self.dock_if_near_edge():
            self.persist()
        elif not self.inertia.active:
            if not self.motion_reduced:
                self.lift = 3.0
            self.director.request("idle", Director.DRAG, force=True)
            self.scheduler.reset(time.monotonic(), ("walk",))
            self.persist()

    # ------------------------------------------------------------------
    # Safety, Passthrough, Boss Hotkey & Tray
    # ------------------------------------------------------------------
    def sync_hotkey(self):
        if self.test_mode or not self.hwnd:
            return
        if self.boss_hotkey and not self.hotkey_active:
            self.hotkey_active = bool(w.user.RegisterHotKey(self.hwnd, 1, 0x4003, 0x50))  # Ctrl+Alt+P
        elif not self.boss_hotkey and self.hotkey_active:
            w.user.UnregisterHotKey(self.hwnd, 1)
            self.hotkey_active = False

    def apply_interaction_style(self):
        transparent = self.mouse_passthrough and not self.safe_mode and not self.interaction_temporary and bool(self.tray)
        for hwnd in (self.hwnd, self.overlay.hwnd if self.overlay else None):
            if not hwnd or not w.user.IsWindow(hwnd):
                continue
            style = w.user.GetWindowLongPtrW(hwnd, -20)
            wanted = (style | 0x20) if transparent else (style & ~0x20)
            C.set_last_error(0)
            prev = w.user.SetWindowLongPtrW(hwnd, -20, wanted)
            if not prev and C.get_last_error():
                raise C.WinError(C.get_last_error())
            w.checked(w.user.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x37))

    def recover_interaction(self, temporary: bool = False):
        if temporary:
            self.temporary_interaction_until = time.monotonic() + 15.0
        else:
            self.mouse_passthrough = self.position_locked = False
            self.temporary_interaction_until = 0.0
        self.apply_interaction_style()
        self.persist()
        if self.hub and self.hub.visible:
            self.hub.invalidate()
        self.say("已开启 15 秒临时交互。" if temporary else "已恢复拖动与点击。")

    def find_pet(self):
        if self.pressed:
            self.finish_drag(allow_dock=False)
        self.perch.clear()
        self.undock()
        self.inertia.stop()
        self.target = None
        self.director.request("idle", Director.DRAG, force=True)
        area = next((m["work"] for m in w.monitor_layout() if m["primary"]), w.work_area(0, 0))
        self.x, self.y = float(area[2] - self.width - 40), float(area[3] - self.height - 40)
        self.clamp(area)
        w.user.ShowWindow(self.hwnd, 4)
        w.user.SetTimer(self.hwnd, 1, 33, None)
        self.last_tick = time.monotonic()
        self._reset_automatic()
        self.render(force=True)
        self.persist()

    def toggle_safe_mode(self):
        self.safe_mode = not self.safe_mode
        self.temporary_interaction_until = 0.0
        self._configure_cycles()
        self.apply_interaction_style()
        self.cache.clear()
        self.find_pet()
        self.say("安全模式：50% 大小、恢复交互并暂停自动动作。" if self.safe_mode else "已退出安全模式。")

    def toggle_visible(self):
        """Hide or restore pet AND all associated overlays & control hub cleanly."""
        if w.user.IsWindowVisible(self.hwnd):
            if self.inertia.active:
                self.inertia.stop()
                self.director.request("idle", Director.DRAG, force=True)
            w.user.ShowWindow(self.hwnd, 0)
            if self.speech_bubble:
                self.speech_bubble.hide()
            if self.capsule:
                self.capsule.hide()
            if self.overlay:
                w.user.ShowWindow(self.overlay.hwnd, 0)
            if self.hub:
                self.hub.hide()
            self.cache.clear()
            w.user.SetTimer(self.hwnd, 1, 1000, None)
        else:
            w.user.ShowWindow(self.hwnd, 4)
            w.user.SetTimer(self.hwnd, 1, 33, None)
            self.last_tick = time.monotonic()
            self.interact()
            self.render(force=True)

    def recover_display(self, dpi=None, suggested=None):
        keep_drag = bool(dpi and self.dragging)
        self.inertia.stop()
        if not keep_drag:
            self.pressed = None
            self.dragging = False
            w.user.ReleaseCapture()
        if self.edge.side:
            self.undock()
        self.dpi = max(96, min(384, dpi or w.user.GetDpiForWindow(self.hwnd) or self.dpi))
        self.displays = w.monitor_layout()
        self.drag_area = None
        if suggested:
            self.x, self.y = float(suggested.left), float(suggested.top)
        self.target = None
        if self.player.action in ("walk", "walkEnter", "walkExit", "dragRun") and not keep_drag:
            self.director.request("idle", Director.DRAG, force=True)
        self.cache.clear()
        self.clamp()
        if keep_drag:
            p = W.POINT()
            w.user.GetCursorPos(C.byref(p))
            self.pressed = (p.x, p.y, self.x, self.y)
            self.drag_last_x = p.x
            self.inertia.begin(self.x, self.y)
        self.render(force=True)
        self.persist()

    def add_tray(self):
        data = w.NOTIFYICONDATA(
            cbSize=C.sizeof(w.NOTIFYICONDATA), hWnd=self.hwnd, uID=1,
            uFlags=1 | 2 | 4, uCallbackMessage=TRAY_MESSAGE,
            hIcon=self.icon_small, szTip="PixelPet · 右键打开菜单",
        )
        if w.shell.Shell_NotifyIconW(0, C.byref(data)):
            self.tray = data
        else:
            self.tray = None
            self.mouse_passthrough = False
            self.apply_interaction_style()
            log.warning("System tray unavailable; use pet right-click menu")

    def _update_tray(self):
        label = self.session.label
        if self.tray and label != self.tray_label:
            self.tray.szTip = f"PixelPet · {label}"[:127]
            old = self.tray.uFlags
            self.tray.uFlags = 4
            w.shell.Shell_NotifyIconW(1, C.byref(self.tray))
            self.tray.uFlags = old
            self.tray_label = label

    # ------------------------------------------------------------------
    # Scene, Proximity & Tick Loop
    # ------------------------------------------------------------------
    def update_scene(self, now: float, detected=None, sample: bool = True):
        if sample:
            if now < self.next_scene_check:
                return
            self.next_scene_check = now + 0.5
            try:
                detected = w.foreground_fullscreen() if self.fullscreen_dnd else False
            except (OSError, RuntimeError):
                detected = None
        prev = self.scene.reason
        self.scene.observe(detected, now, self.fullscreen_dnd)
        if self.scene.reason != prev:
            self._scene_changed()

    def _scene_changed(self):
        self._configure_cycles()
        if self.scene.quiet:
            self.pending_notice = None
            if self.speech_bubble:
                self.speech_bubble.hide()
            if self.capsule:
                self.capsule.hide()
            if self.director.priority == Director.AUTO:
                self.target = None
                self.director.request("peek" if self.edge.side else "idle", Director.SESSION, force=True)
        self._reset_automatic()
        if self.overlay:
            self.overlay.update(force=True)
        self.render(force=True)

    def toggle_presentation(self):
        self.scene.presentation = not self.scene.presentation
        self.manual_panel_until = 0.0
        self._scene_changed()

    def update_proximity(self, now: float, cursor=None, sample: bool = True):
        allowed = (
            self.mouse_react and not self.safe_mode and not self.reduce_motion
            and not self.scene.quiet and not self.session.quiet and not self.edge.side
            and not self.pressed and not self.dragging and not self.inertia.active
            and not self.menu_open and not (self.hub and self.hub.visible)
            and w.user.IsWindowVisible(self.hwnd)
            and self.player.action in ("idle", self.proximity_action) and not self.director.pending
        )
        if sample:
            if now < self.next_proximity_check:
                return None
            self.next_proximity_check = now + 0.2
            if allowed:
                p = W.POINT()
                if w.user.GetCursorPos(C.byref(p)):
                    cursor = (p.x, p.y)
        ratio, side = cursor_ratio(cursor, self.x, self.y, self.width, self.height) if cursor is not None else (None, "left")
        change = self.proximity.update(ratio, now, allowed=allowed, side=side)
        if change == "enter":
            action = "notice" if "notice" in self.library.paths else "adjustGlasses"
            if action == "notice":
                if self.library.meta[action].get("gaze") != "viewer":
                    self.flip = mirrored_for(side, self.library.meta[action].get("base_facing", "left"))
                if self.director.request(action, Director.AUTO, once=False, now=now):
                    self.proximity_action = action
            else:
                self.director.request(action, Director.AUTO, once=True, now=now)
        elif change == "exit":
            if self.proximity_action and self.player.action == self.proximity_action:
                self.director.request("idle", Director.SESSION, now=now)
            self.proximity_action = None
        return change

    def _run_automatic(self, now: float):
        reason = (
            "safe" if self.safe_mode else "reduced" if self.reduce_motion else
            self.scene.reason if self.scene.quiet else
            "focus" if self.session.quiet else "hidden" if not w.user.IsWindowVisible(self.hwnd) else
            "ui" if self.menu_open or (self.hub and self.hub.visible) else
            "drag" if self.pressed or self.dragging else "inertia" if self.inertia.active else ""
        )
        busy = "busy" if self.player.action != "idle" or self.director.pending or self.pending_notice else ""
        blockers = {k: busy for k in self.scheduler.delays}
        for k, on in (("walk", self.auto_move), ("random", self.auto_random), ("sleep", self.auto_sleep), ("speech", self.idle_chat)):
            if not on:
                blockers[k] = "off"
        if self.movement_locked:
            blockers["walk"] = "locked"
        if self.session.phase == "break":
            blockers["sleep"] = "break"
        event = self.scheduler.poll(now, reason, blockers)
        if not event:
            return
        accepted = False
        if event == "walk":
            accepted = self.start_walk(automatic=True)
        elif event == "random":
            weights = {"adjustGlasses": 2, "happy": 2}
            if "drinkTea" in self.library.paths:
                weights["drinkTea"] = 2
            if "wave" in self.library.paths:
                weights["wave"] = 1
            chosen = self.variants.pick(weights) or "adjustGlasses"
            accepted = self.play(chosen, once=True, priority=Director.AUTO)
        elif event == "sleep":
            accepted = self.play("sleep", priority=Director.AUTO)
        elif event == "speech":
            self.say(speech.random_idle())
            accepted = True
        if accepted:
            self.scheduler.record_started(event, now)

    def tick(self):
        now = time.monotonic()
        dt, self.last_tick = min(0.25, now - self.last_tick), now
        self.update_scene(now)

        if self.temporary_interaction_until and now >= self.temporary_interaction_until:
            if self.pressed:
                self.finish_drag(allow_dock=False)
            self.inertia.stop()
            self.target = None
            self.director.request("peek" if self.edge.side else "idle", Director.DRAG, force=True)
            self.temporary_interaction_until = 0.0
            self.apply_interaction_style()

        prev_phase = self.session.phase
        event = self.session.poll()
        if event:
            if event == "focus_done":
                self.stats.credit(self.session.session_id, "focus", self.session.planned)
            elif event == "break_done":
                if prev_phase == "focus":
                    self.stats.credit(self.session.session_id, "focus", self.session.planned)
                self.stats.credit(self.session.session_id, "break")
            self.notes.set_focus_task(None)
            if self.player.action == "focusSit" or self.director.intent == "focusSit":
                self.director.request("idle", Director.SESSION, now=now)
            self.pending_notice = None if self.scene.quiet else event
            if self.overlay:
                self.overlay.touch()
                self.overlay.update(force=True)
            if self.clock_sound and not (self.scene.quiet and self.dnd_quiet):
                w.user.MessageBeep(0x40)
            self.save_progress()
            if self.hub and self.hub.visible:
                self.hub.invalidate()
        elif now - self.last_session_save >= 15.0:
            self.save_progress()

        self._update_tray()
        self.update_proximity(now)
        self._run_automatic(now)

        suppressed = (
            self.safe_mode or self.scene.quiet or self.session.quiet
            or not w.user.IsWindowVisible(self.hwnd) or self.pressed or self.dragging
        )
        rem = self.wellness.poll(now, suppressed=suppressed)
        if rem:
            kind, line = rem
            self.say(line)
            if not self.motion_reduced and not self.edge.side and self.player.action == "idle":
                anim = "drinkTea" if (kind == "water" and "drinkTea" in self.library.paths) else "adjustGlasses"
                self.play(anim, once=True, priority=Director.AUTO)

        if (
            self.session.quiet and not self.motion_reduced and not self.scene.quiet and not self.edge.side
            and not self.pressed and not self.dragging and not self.inertia.active
            and self.player.action == "idle" and not self.director.pending
            and "focusSit" in self.library.paths
        ):
            self.director.request("focusSit", Director.SESSION, now=now)

        if self.edge.side and not self.motion_reduced:
            self.x = self.edge.advance(dt)

        if self.perch.active and not self.dragging and w.user.IsWindowVisible(self.hwnd):
            rect = w.window_bounds(self.perch.hwnd) if (self.window_perch and not self.scene.quiet) else None
            area = w.work_area((rect[0] + rect[2]) / 2, rect[1]) if rect else w.work_area(self.x + self.width / 2, self.y + self.height / 2)
            pos = self.perch.follow(rect, area, self.width, self.height)
            if pos:
                self.x, self.y = pos
                self.perch_offset_y = 0.0 if self.motion_reduced else self.perch.settle_y(dt)
            else:
                self.perch_offset_y = 0.0
                self.clamp()
        else:
            self.perch_offset_y = 0.0

        if not self.dragging:
            self.lift = max(0.0, self.lift - dt * 60.0)
        if self.overlay:
            self.overlay.update()
        if self.speech_bubble and self.speech_bubble.until:
            self.speech_bubble.update(now)
        if self.capsule and self.capsule.visible:
            self.capsule.update(now)

        if not w.user.IsWindowVisible(self.hwnd) or self.menu_open:
            return
        if self.pressed:
            if not (w.user.GetAsyncKeyState(1) & 0x8000):
                self.finish_drag()
            else:
                if self.dragging:
                    if not self.motion_reduced:
                        self.director.advance(dt)
                    self.render()
                return

        self._advance_inertia(dt)
        if not self.motion_reduced:
            self.director.advance(dt)
        if self.edge.side and self.player.action == "idle":
            self.director.request("peek", Director.DRAG, force=True)

        if self.target is not None and self.player.action == "walk":
            delta = self.target - self.x
            walk = self.library.meta["walk"]
            cycle_ms = sum(walk.get("frame_durations_ms", [walk["duration_ms"]] * self.library.frame_count("walk")))
            step = walk.get("cycle_distance", 80) * self.pixel_scale * dt / (cycle_ms / 1000.0)
            if abs(delta) <= step:
                self.x = self.target
                self.target = None
                self.director.request("idle", Director.SESSION, now=now)
                self.scheduler.reset(now, ("walk",))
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

    # ------------------------------------------------------------------
    # Clean, Lean Right-Click Menu (8 top-level items)
    # ------------------------------------------------------------------
    def open_menu(self):
        self.last_interact = time.monotonic()
        self._reset_automatic(self.last_interact)
        if self.inertia.active:
            self.inertia.stop()
            self.director.request("idle", Director.DRAG, force=True)
            self.persist()
        if self.dragging:
            self.finish_drag(allow_dock=False)
        else:
            self.pressed = None
            w.user.ReleaseCapture()
        if self.overlay:
            self.overlay.touch()
        menu = w.checked(w.user.CreatePopupMenu())
        self.menu_open = True
        try:
            def append(target, entries):
                for entry in entries:
                    if isinstance(entry[0], str):
                        sub = w.checked(w.user.CreatePopupMenu())
                        w.checked(w.user.AppendMenuW(target, 0x10, sub, entry[0]))
                        append(sub, entry[1])
                        continue
                    cmd, lbl = entry
                    flags = 0x800 if cmd == 0 else 0
                    if cmd == 1:
                        flags |= 1  # disabled status header
                    elif (cmd == 30 and self.topmost) or (cmd == 31 and self.position_locked) or (cmd == 32 and self.mouse_passthrough):
                        flags |= 8
                    elif cmd == 20 and self.scene.presentation:
                        flags |= 8
                    elif cmd in (21, 22, 23) and self.scene_mode == ("quiet", "daily", "lively")[cmd - 21]:
                        flags |= 8
                    elif (cmd == 24 and self.theme_name == "light") or (cmd == 25 and self.theme_name == "dark"):
                        flags |= 8
                    elif cmd == 17 and not self.edge.side and (not self.edge_peek or self.movement_locked):
                        flags |= 1
                    w.checked(w.user.AppendMenuW(target, flags, cmd, lbl))

            items = []
            if self.mouse_passthrough or self.position_locked or self.safe_mode:
                items += [
                    (40, "恢复拖动和点击"),
                    (41, "临时交互 · 15 秒"),
                    (43, "退出安全模式" if self.safe_mode else "一键安全模式"),
                    (0, ""),
                ]
            items.append((1, self.session.label))
            if self.session.active:
                items += [(3, "继续专注" if self.session.paused else "暂停专注"), (4, "结束专注")]
            else:
                items.append((2, f"开始专注 · {self.focus_minutes} 分钟"))
            items += [
                (5, f"待办清单（{self.notes.open_count} 待办）"),
                (6, "快捷操作胶囊"),
                (0, ""),
                ("互动", [
                    (10, "说句话"), (11, "送一杯热茶"), (12, "开心跳跃"),
                    (13, "走一小段"), (14, "睡觉 / 唤醒"), (0, ""),
                    (16, "离开窗口栖息" if self.perch.active else "坐到顶层窗口"),
                    (17, "回到桌面" if self.edge.side else "贴边探头"),
                ]),
                ("模式与主题", [
                    (20, "退出演示勿扰" if self.scene.presentation else "演示勿扰（临时）"),
                    (0, ""),
                    (21, "节奏 · 安静"), (22, "节奏 · 日常"), (23, "节奏 · 活泼"),
                    (0, ""),
                    (24, "浅色主题"), (25, "深色主题"),
                ]),
                ("窗口与恢复", [
                    (29, "显示 / 隐藏"), (30, "始终置顶"), (31, "锁定位置"), (32, "鼠标穿透"),
                    (0, ""), (42, "找回到主屏幕"),
                    (43, "退出安全模式" if self.safe_mode else "一键安全模式"),
                ]),
                (0, ""),
                (50, "控制中心与设置…"),
                (99, "退出桌宠"),
            ]
            append(menu, items)
            cursor = W.POINT()
            w.user.GetCursorPos(C.byref(cursor))
            w.user.SetForegroundWindow(self.hwnd)
            cmd = w.user.TrackPopupMenu(menu, 0x100 | 2, cursor.x, cursor.y, 0, self.hwnd, None)
            w.user.PostMessageW(self.hwnd, 0, 0, 0)
        finally:
            w.user.DestroyMenu(menu)
            self.menu_open = False
            self.last_tick = time.monotonic()
        if cmd:
            self.command(cmd)

    def command(self, cmd: int):
        if cmd == 2:
            self.begin_focus()
        elif cmd == 3:
            self.toggle_pause_focus()
        elif cmd == 4:
            self.stop_focus()
        elif cmd == 5:
            self.open_hub("todo", beside_pet=True)
        elif cmd == 6:
            if self.capsule:
                self.capsule.toggle()
        elif cmd == 10:
            self.say(speech.random_idle())
        elif cmd == 11:
            self.serve_tea()
        elif cmd == 12:
            self.play("happy", once=True)
        elif cmd == 13:
            self.start_walk()
        elif cmd == 14:
            self.play("idle" if self.player.action in ("sleep", "sleepEnter") else "sleep", priority=Director.SESSION)
        elif cmd == 16:
            self.perch_on_top_window()
        elif cmd == 17:
            if self.edge.side:
                self.undock()
            else:
                self.dock_to_saved_spot()
        elif cmd == 20:
            self.toggle_presentation()
        elif cmd in (21, 22, 23):
            self.set_scene_mode(("quiet", "daily", "lively")[cmd - 21])
        elif cmd == 24:
            self.set_theme("light")
        elif cmd == 25:
            self.set_theme("dark")
        elif cmd == 29:
            self.toggle_visible()
        elif cmd == 30:
            self.apply_settings({"topmost": not self.topmost}, silent=True)
        elif cmd == 31:
            self.apply_settings({"position_locked": not self.position_locked}, silent=True)
        elif cmd == 32:
            self.apply_settings({"mouse_passthrough": not self.mouse_passthrough}, silent=False)
        elif cmd == 40:
            self.recover_interaction(temporary=False)
        elif cmd == 41:
            self.recover_interaction(temporary=True)
        elif cmd == 42:
            self.find_pet()
        elif cmd == 43:
            self.toggle_safe_mode()
        elif cmd == 50:
            self.open_hub("settings")
        elif cmd == 99:
            w.user.DestroyWindow(self.hwnd)

    # ------------------------------------------------------------------
    # Win32 Message Dispatch & Main Loop
    # ------------------------------------------------------------------
    def _dispatch(self, hwnd, message, wp, lp):
        try:
            return self._message(hwnd, message, wp, lp)
        except Exception:
            log.exception("Window event failed: %s", hex(message))
            if message == 0x113:
                w.user.KillTimer(hwnd, 1)
                w.user.PostMessageW(hwnd, 0x10, 0, 0)
            return w.user.DefWindowProcW(hwnd, message, wp, lp)

    def _message(self, hwnd, message, wp, lp):
        if message == 0x14:
            return 1
        if message == 0x21:
            return 3  # MA_NOACTIVATE
        if message == 0x113 and self.hwnd:
            self.tick()
            return 0
        if message == 0x201:  # LBUTTONDOWN
            if self.inertia.active:
                self.inertia.stop()
                self.director.request("idle", Director.DRAG, force=True)
            self.wake_click = self.player.action in ("sleep", "sleepEnter", "sleepExit")
            self.interact()
            p = W.POINT()
            w.user.GetCursorPos(C.byref(p))
            self.pressed = (p.x, p.y, self.x, self.y)
            self.drag_last_x = p.x
            self.inertia.begin(self.x, self.y)
            self.dragging = False
            w.user.SetCapture(hwnd)
            return 0
        if message == 0x200 and self.pressed:
            p = W.POINT()
            w.user.GetCursorPos(C.byref(p))
            self.drag_to(p.x, p.y)
            return 0
        if message == 0x202 and self.pressed:
            was_dragging = self.dragging
            self.finish_drag()
            if not was_dragging and self.wake_click:
                self.say(speech.line("wake"))
            elif not was_dragging and not self.suppress_click:
                if self.edge.side:
                    self.director.request("peek", Director.USER, force=True)
                    self.player.index = min(1, self.library.frame_count("peek") - 1)
                    self.render(force=True)
                    if not self.movement_locked:
                        self.open_hub("todo", beside_pet=True)
                else:
                    y = C.c_short((lp >> 16) & 0xFFFF).value
                    head = y < self.height * 0.55
                    self.play("headClick" if head else "bodyClick", once=True)
                    self.say(random.choice(speech.HEAD_LINES if head else speech.BODY_LINES))
            self.suppress_click = False
            self._reset_automatic()
            self.persist()
            return 0
        if message == 0x203:  # Double click
            self.pressed = None
            self.suppress_click = False
            w.user.ReleaseCapture()
            self.play("happy", once=True, priority=Director.SESSION, force=True)
            self.say("Ciallo～ 今天也一起加油！")
            return 0
        if message == 0x215:  # Capture changed
            if self.dragging:
                self.finish_drag(allow_dock=False)
            else:
                self.pressed = None
            return 0
        if message == 0x20A:  # Ctrl + mouse wheel -> zoom
            if wp & 8:
                delta = C.c_short((wp >> 16) & 0xFFFF).value
                self.set_scale(self.scale + (0.25 if delta > 0 else -0.25))
            return 0
        if message in (0x7B, 0x205):
            self.open_menu()
            return 0
        if message == 0x208:  # Middle click -> QuickCapsule
            if self.capsule:
                self.capsule.toggle()
            return 0
        if message == 0x101 and (wp == 0x5D or (wp == 0x79 and w.user.GetAsyncKeyState(0x10) & 0x8000)):
            self.open_menu()
            return 0
        if message == TRAY_MESSAGE:
            if lp in (0x205, 0x7B):
                self.open_menu()
            elif lp == 0x202:
                self.toggle_visible()
            return 0
        if message == getattr(self, "taskbar_message", -1):
            self.add_tray()
            self.apply_interaction_style()
            return 0
        if message in (0x7E, 0x2E0, 0x1A):
            if self.hwnd:
                dpi = (wp & 0xFFFF) if message == 0x2E0 else None
                rect = None
                if message == 0x2E0 and lp:
                    sup = C.cast(lp, C.POINTER(W.RECT)).contents
                    rect = W.RECT(sup.left, sup.top, sup.right, sup.bottom)
                post = self.pending_display is None
                self.pending_display = (dpi, rect)
                if post:
                    w.user.PostMessageW(hwnd, DISPLAY_UPDATE, 0, 0)
            return 0
        if message == DISPLAY_UPDATE:
            upd = self.pending_display
            self.pending_display = None
            if upd:
                self.recover_display(*upd)
            return 0
        if message == 0x0312 and wp == 1:  # Boss hotkey
            self.toggle_visible()
            return 0
        if message == 0x10:
            w.user.DestroyWindow(hwnd)
            return 0
        if message == 2:
            w.user.KillTimer(hwnd, 1)
            if self.running:
                w.user.PostQuitMessage(0)
            return 0
        return w.user.DefWindowProcW(hwnd, message, wp, lp)

    def run(self, show_settings: bool = False):
        self.running = True
        if not self.tray:
            self.add_tray()
        self.apply_interaction_style()
        w.user.ShowWindow(self.hwnd, 4)
        if not self.edge.side and not self.motion_reduced and "wave" in self.library.paths and not self.test_mode:
            self.play("wave", once=True, priority=Director.SESSION)
        if self.restored_session and self.session.phase in ("focus", "break", "ready"):
            self.say("计时已恢复 · " + self.session.label)
        else:
            self.say("Ciallo～ 右键菜单或中键唤出快捷胶囊")
        if show_settings:
            self.open_hub("settings")
        msg = W.MSG()
        while True:
            res = w.user.GetMessageW(C.byref(msg), None, 0, 0)
            if res == -1:
                raise C.WinError(C.get_last_error())
            if res == 0:
                break
            w.user.TranslateMessage(C.byref(msg))
            w.user.DispatchMessageW(C.byref(msg))

    def close(self):
        if self.closing:
            return
        self.closing = True
        if hasattr(self, "theme_name"):
            self.persist()
        if hasattr(self, "session"):
            self.save_progress()
        if self.hotkey_active and self.hwnd:
            w.user.UnregisterHotKey(self.hwnd, 1)
            self.hotkey_active = False
        if self.tray:
            w.shell.Shell_NotifyIconW(2, C.byref(self.tray))
        for child in (self.hub, self.speech_bubble, self.capsule, self.overlay):
            if child:
                child.close()
        self.hub = self.speech_bubble = self.capsule = self.overlay = None
        if self.hwnd and w.user.IsWindow(self.hwnd):
            w.user.DestroyWindow(self.hwnd)
        self.hwnd = None
        self.cache.clear()
        if self.registered:
            w.user.UnregisterClassW(CLASS_NAME, self.class_instance)
        for icon in (self.icon_big, self.icon_small):
            if icon:
                w.user.DestroyIcon(icon)
        self.icon_big = self.icon_small = None
        self.imaging.close()
