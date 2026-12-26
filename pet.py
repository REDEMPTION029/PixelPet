"""PixelPet v1.0 native Windows entry point. Python standard library only."""
import ctypes
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys


def smoke_test(report_path: Path):
    """Exercise bundled assets, rendering, overlays and Hub cleanly without writing user settings."""
    from src.app import PetApp
    from src.core.focus import FocusSession, load_session, save_session
    from src.platform import paths, win32 as w
    from src.ui.theme import DARK, LIGHT
    from src.version import VERSION

    app = PetApp(test_mode=True, preview=True)
    try:
        counts = {a: app.library.frame_count(a) for a in app.library.actions}
        assert sum(counts.values()) == 99 and {"focusSit", "notice", "drinkTea", "wave"} <= set(counts)
        assert w.user.GetWindowLongPtrW(app.hwnd, -20) & 0x40000
        assert w.user.SendMessageW(app.hwnd, 0x7F, 1, 0) == app.icon_big

        # Render representative frames across every action via lazy GDI+ cache
        for action in app.library.actions:
            app.player.play(action)
            app.player.index = 0
            app.render(force=True)
        assert app.cache.bytes <= app.cache.byte_budget

        # Verify Light & Dark overlays and Hub paint cleanly with zero errors
        for theme in (LIGHT, DARK):
            s = app.overlay.painter.surface(299, "focus", False, 0.4, 1.0, theme, scale=1.0, task_title="代码重构")
            px = ctypes.string_at(s.bits, s.width * s.height * 4)
            assert sum(a > 0 for a in px[3::4]) > 800
            b = app.speech_bubble.painter.surface("Ciallo～ 主题渲染自检", theme, 1.0, False)
            assert b.width > 60 and b.height > 30
            c = app.capsule.painter.surface(False, False, 0, theme, 1.0)
            assert c.width > 200 and c.height > 40

        app.session.start(5)
        assert app.session.remaining == 300
        app.session.pause_resume()
        spath = paths.DATA_DIR / "smoke-session.json"
        save_session(app.session, spath)
        restored = FocusSession()
        assert load_session(restored, spath) and restored.paused and restored.remaining == app.session.remaining
        spath.unlink(missing_ok=True)

        hub = app.ensure_hub()
        for tab in ("todo", "focus", "settings", "data"):
            hub.tab = tab
            surf = hub.render_surface()
            assert surf.width > 400 and surf.height > 500
            surf.close()

        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps({
            "ok": True,
            "version": VERSION,
            "frozen": bool(getattr(sys, "frozen", False)),
            "portable": paths.IS_PORTABLE,
            "actions": len(counts),
            "frames": sum(counts.values()),
            "cache_bytes": app.cache.bytes,
            "cache_budget": app.cache.byte_budget,
            "dpi": app.dpi,
            "resources": str(paths.ROOT),
            "data_dir": str(paths.DATA_DIR),
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    finally:
        app.close()


def main() -> int:
    if sys.platform != "win32":
        raise SystemExit("PixelPet requires Windows 10 or later.")

    from src.platform import paths, win32 as w

    if "--portable" in sys.argv:
        paths.configure_portable(True)

    runtime = paths.DATA_DIR
    runtime.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(runtime / "pet.log", maxBytes=1024 * 1024, backupCount=2, encoding="utf-8")
    logging.basicConfig(
        handlers=[handler], level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    w.shell.SetCurrentProcessExplicitAppUserModelID("REDEMPTION029.PixelPet")
    try:
        w.bind(w.user, "SetProcessDpiAwarenessContext", w.W.BOOL, ctypes.c_void_p)(ctypes.c_void_p(-4))
    except AttributeError:
        w.bind(w.user, "SetProcessDPIAware", w.W.BOOL)()

    preview = "--preview" in sys.argv
    smoke_report = (
        Path(sys.argv[sys.argv.index("--smoke-test-report") + 1])
        if "--smoke-test-report" in sys.argv else None
    )
    mutex_name = (
        "Local\\PixelPetSmokeV2" if smoke_report
        else ("Local\\PixelPetPreviewV2" if preview else "Local\\PixelPetV2")
    )
    mutex = w.checked(w.kernel.CreateMutexW(None, False, mutex_name))
    already_running = ctypes.get_last_error() == 183
    app = None
    try:
        if already_running:
            logging.info("Another PixelPet instance is already running")
            return 0
        if smoke_report:
            smoke_test(smoke_report)
            return 0
        from src.app import PetApp
        app = PetApp(test_mode=preview, preview=preview)
        logging.info("PixelPet started (%s, portable=%s)", sys.executable, paths.IS_PORTABLE)
        app.run(show_settings="--settings" in sys.argv)
        return 0
    except Exception:
        logging.exception("PixelPet failed")
        if smoke_report:
            return 1
        w.user.MessageBoxW(None, f"PixelPet 启动或运行失败。\n请查看日志：{runtime / 'pet.log'}", "PixelPet", 0x10)
        return 1
    finally:
        if app:
            app.close()
        w.kernel.CloseHandle(mutex)


if __name__ == "__main__":
    sys.exit(main())
