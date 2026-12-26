"""End-to-end native PetApp window, interaction, bugfix & smoke-test verification."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.app import PetApp
from src.platform import win32 as w


def test_app_lifecycle_and_bugfixes():
    app = PetApp(test_mode=True, preview=True)
    try:
        # 1. Lazy sprite cache renders all actions well within 16 MiB budget
        for action in app.library.actions:
            app.player.play(action)
            app.player.index = 0
            app.render(force=True)
        assert app.cache.bytes <= app.cache.byte_budget

        # 2. Focus + Todo linkage
        ok, _ = app.notes.add("端到端集成测试任务")
        assert ok
        nid = app.notes.notes[0]["id"]
        assert app.focus_note(nid)
        assert app.session.active and app.notes.active_focus_note()["id"] == nid
        app.toggle_pause_focus()
        assert app.session.paused
        app.toggle_pause_focus()
        assert not app.session.paused
        app.stop_focus()
        assert not app.session.active and app.notes.active_focus_note() is None

        # 3. Complete note celebration & Hub interactions
        assert app.complete_note_by_id(nid)
        assert app.notes.done_count == 1
        app.open_hub("todo")
        assert app.hub.visible and app.hub.tab == "todo"
        app.open_hub("settings")
        assert app.hub.visible and app.hub.tab == "settings"

        # 4. Bugfix verification: Boss key / toggle_visible hides pet AND Hub & overlays!
        w.user.ShowWindow(app.hwnd, 4)
        app.say("测试气泡")
        app.capsule.show()
        assert w.user.IsWindowVisible(app.hwnd)
        assert app.hub.visible
        app.toggle_visible()
        assert not w.user.IsWindowVisible(app.hwnd)
        assert not app.hub.visible
        assert not app.capsule.visible
        assert not w.user.IsWindowVisible(app.speech_bubble.hwnd)
        app.toggle_visible()
        assert w.user.IsWindowVisible(app.hwnd)

        # 5. Bugfix verification: topmost switch syncs pet + all overlays
        app.apply_settings({"topmost": False}, silent=True)
        assert not app.topmost
        app.apply_settings({"topmost": True}, silent=True)
        assert app.topmost

        # 6. Theme switching, scale, opacity, scene rhythm, dock & perch
        app.set_theme("dark")
        assert app.theme_name == "dark"
        app.set_theme("light")
        assert app.theme_name == "light"
        app.set_scale(0.75)
        assert app.scale == 0.75
        app.set_scene_mode("quiet", silent=True)
        assert app.scene_mode == "quiet" and app.scheduler.budget == 2
        app.dock_to_saved_spot()
        assert app.edge.side in ("left", "right")
        app.undock()
        assert app.edge.side is None
        app.serve_tea()
        assert app.player.action == "drinkTea"

        # 7. Recovery & safe mode
        app.apply_settings({"position_locked": True}, silent=True)
        assert app.movement_locked
        app.recover_interaction(temporary=True)
        assert app.interaction_temporary and not app.movement_locked
        app.recover_interaction(temporary=False)
        assert not app.position_locked
        app.toggle_safe_mode()
        assert app.safe_mode
        app.toggle_safe_mode()
        assert not app.safe_mode
    finally:
        app.close()
    assert not app.hwnd


def test_cli_smoke_report():
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "smoke.json"
        res = subprocess.run(
            [sys.executable, str(ROOT / "pet.py"), "--portable", "--smoke-test-report", str(report)],
            cwd=ROOT, capture_output=True, text=True, check=False,
        )
        assert res.returncode == 0, f"Smoke failed: {res.stdout}\n{res.stderr}"
        data = json.loads(report.read_text(encoding="utf-8"))
        assert data["ok"] is True and data["frames"] == 99 and data["portable"] is True


def main():
    test_app_lifecycle_and_bugfixes()
    test_cli_smoke_report()
    print("test_app.py: ALL PASSED")


if __name__ == "__main__":
    main()
