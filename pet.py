"""PixelPet native Windows entry point. Python standard library only."""
import ctypes
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys


def smoke_test(report_path):
    """Exercise the actual bundled assets/window and exit without saving user settings."""
    import json
    from src import native_api as n
    from src.native_app import PetApp
    from src.native_model import ROOT, DATA_DIR, save_session, load_session
    from src.behavior import FocusSession
    from src.version import VERSION
    app = PetApp(test_mode=True, preview=True)
    try:
        counts = {a: len(f) for a, f in app.library.frames.items()}
        assert sum(counts.values()) == 99 and {'focusSit', 'notice', 'drinkTea', 'wave'} <= set(counts)
        assert n.user.GetWindowLongPtrW(app.hwnd, -20) & 0x40000
        assert n.user.SendMessageW(app.hwnd, 0x7f, 1, 0) == app.icon_big
        for action, frames in app.library.frames.items():
            app.player.play(action)
            for index in range(len(frames)):
                app.player.index = index
                app.render(force=True)
        if "--headless-smoke" in sys.argv:
            import math
            from src.action_catalog import CATALOG
            assert app.player.cycle_intervals['peek']==10
            app.player.play('peek')
            app.player.advance(3.5)
            assert app.player.index==0
            app.player.advance(6.5)
            assert (app.player.index,app.player.elapsed)==(0,0)
            app.player.advance(8.4)
            assert app.player.index==1
            panel=app.overlay.painter.surface(299,"focus",False,0)
            pixels=ctypes.string_at(panel.bits,panel.width*panel.height*4)
            assert sum(a>0 for a in pixels[3::4])>400
            assert pixels[(5*panel.width+5)*4+3]==0
            app.session.start(5)
            assert app.session.remaining==300
            app.session.pause_resume()
            session_path=DATA_DIR/'smoke-session.json'
            save_session(app.session,session_path)
            restored=FocusSession()
            assert load_session(restored,session_path) and restored.paused and restored.remaining==app.session.remaining
            assert app.cache.bytes<=app.cache.byte_budget
            app.overlay.update()
            assert not n.user.IsWindowVisible(app.hwnd)
            workbench=ROOT/'docs/动画验收工作台.html'
            assert workbench.is_file() and workbench.stat().st_size>1000000
            before=app.settings_values()
            app.scene.presentation=True;app.configure_animation_cycles()
            assert app.panel_suppressed and math.isinf(app.player.cycle_intervals['idle'])
            app.scene.presentation=False;app.configure_animation_cycles()
            assert app.settings_values()==before and app.session.paused
            for action in CATALOG:
                app.director.request('idle',app.director.DRAG,force=True,now=99)
                assert app.director.request(action,once=True,now=100),action
                for _ in range(250):app.director.advance(.1)
                assert app.player.action=='idle' and not app.director.pending,action
            from src.companion import Proximity, VariantPicker
            from src.updater import compare
            assert app.notes.add('smoke-note')[0] and app.complete_note(0)
            assert app.stats.credit('smoke-s1','focus',300) and not app.stats.credit('smoke-s1','focus',300)
            prox=Proximity();assert prox.update(.5,0) is None and prox.update(.5,2.1)=='enter'
            vp=VariantPicker();seq=[vp.pick({'a':2,'b':2}) for _ in range(40)]
            assert not any(a==b==c for a,b,c in zip(seq,seq[1:],seq[2:]))
            assert compare(VERSION,'v0.99.0')==-1
            report_path.parent.mkdir(parents=True,exist_ok=True)
            report_path.write_text(json.dumps({"ok":True,"version":VERSION,"frozen":bool(getattr(sys,"frozen",False)),
                "headless":True,"actions":counts,"countdown_render":True,"icon_handles":True,
                "animation_timing":True,
                "p1_scene_restore":True,"p1_one_shot_actions":len(CATALOG),"workbench_bytes":workbench.stat().st_size,
                "v11_modules":True,
                "session_roundtrip":True,"cache_bytes":app.cache.bytes,"cache_budget":app.cache.byte_budget,
                "dpi":app.dpi,"monitors":app.displays,
                "resources":str(ROOT),"settings":str(DATA_DIR)},ensure_ascii=False,indent=2),encoding="utf-8")
            return
        app.add_tray()
        assert app.tray is not None
        n.user.ShowWindow(app.hwnd, 4)
        app.play("idle", force=True)
        app.command(12)
        assert app.settings and n.user.IsWindowVisible(app.settings.hwnd)
        app.settings.dispatch(app.settings.hwnd, 0x10, 0, 0)
        app.begin_focus(5)
        assert app.session.quiet and app.player.action == "adjustGlasses"
        assert not app.start_walk(automatic=True)
        n.user.PostMessageW(app.hwnd, 0x10, 0, 0)
        app.run()
        assert not n.user.IsWindow(app.hwnd)
        report = {"ok": True, "frozen": bool(getattr(sys, "frozen", False)),
                  "python": sys.version, "actions": counts, "taskbar_icon": True,
                  "tray_icon": True, "focus": True, "settings_panel": True,
                  "resources": str(ROOT), "settings": str(DATA_DIR)}
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    finally:
        app.close()


def main():
    if sys.platform != "win32":
        raise SystemExit("This version requires Windows 10 or later.")
    from src.native_model import DATA_DIR
    runtime = DATA_DIR
    runtime.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(runtime / "pet.log", maxBytes=1024 * 1024, backupCount=2, encoding="utf-8")
    logging.basicConfig(handlers=[handler], level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from src import native_api as n
    n.shell.SetCurrentProcessExplicitAppUserModelID("REDEMPTION029.PixelPet")
    try:
        n.bind(n.user, "SetProcessDpiAwarenessContext", n.W.BOOL, ctypes.c_void_p)(ctypes.c_void_p(-4))
    except AttributeError:
        n.bind(n.user, "SetProcessDPIAware", n.W.BOOL)()
    preview = "--preview" in sys.argv
    smoke_report = Path(sys.argv[sys.argv.index("--smoke-test-report") + 1]) if "--smoke-test-report" in sys.argv else None
    mutex_name = "Local\\PixelPetSmokeV1" if smoke_report else ("Local\\PixelPetNativePreviewV1" if preview else "Local\\PixelPetNativeV1")
    mutex = n.checked(n.kernel.CreateMutexW(None, False, mutex_name))
    already_running = ctypes.get_last_error() == 183
    app = None
    try:
        if already_running:
            logging.info("Another native pet is already running")
            return 0
        if smoke_report:
            smoke_test(smoke_report)
            return 0
        from src.native_app import PetApp
        app = PetApp(test_mode=preview, preview=preview)
        logging.info("Native pet started with %s", sys.executable)
        app.run(show_settings="--settings" in sys.argv)
        return 0
    except Exception:
        logging.exception("Pet failed")
        if smoke_report:
            return 1
        n.user.MessageBoxW(None, f"桌宠启动或运行失败。\n请查看：{runtime / 'pet.log'}", "PixelPet", 0x10)
        return 1
    finally:
        if app:
            app.close()
        n.kernel.CloseHandle(mutex)


if __name__ == "__main__":
    sys.exit(main())
