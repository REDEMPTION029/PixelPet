"""Core domain & portability unit tests for PixelPet v1.0 (no GUI windows)."""
import math
import os
from pathlib import Path
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.core.config import DEFAULTS, load_config, save_config, spot_key, validate_config
from src.core.desktop import (
    DragInertia, EdgeDock, PanelFade, WindowPerch,
    clamped_position, dragged_position, fitted_scale, horizontal_clip,
    inward_direction, mirrored_for,
)
from src.core.director import Director, VariantPicker
from src.core.focus import FocusSession, FocusStats, load_session, save_session
from src.core.motion import ease_out_pop, settle_offset, smoothstep
from src.core.notes import Celebration, MAX_NOTES, NoteStore
from src.core.scheduler import ActionScheduler, Proximity, SCENE_PRESETS, SceneState, WellnessReminder, cursor_ratio
from src.core.sprites import Player, SpriteLibrary
from src.core.updater import backup_private_data, compare, describe_short, parse_version
from src.platform import paths


def test_portable_paths():
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        old_env = os.environ.get("PIXELPET_DATA_DIR")
        try:
            os.environ["PIXELPET_DATA_DIR"] = str(t / "custom")
            d, portable = paths.resolve_data_dir()
            assert d == t / "custom" and portable is True
        finally:
            if old_env is None:
                os.environ.pop("PIXELPET_DATA_DIR", None)
            else:
                os.environ["PIXELPET_DATA_DIR"] = old_env

        # Simulate frozen exe portable detection via portable.txt and data/
        orig_frozen = getattr(sys, "frozen", False)
        orig_exec = paths.executable_dir
        try:
            sys.frozen = True
            paths.executable_dir = lambda: t
            d1, p1 = paths.resolve_data_dir(portable_flag=False)
            assert p1 is False and d1.name == "PixelPet"
            d2, p2 = paths.resolve_data_dir(portable_flag=True)
            assert p2 is True and d2 == t / "data"
            (t / "portable.txt").write_text("", encoding="utf-8")
            d3, p3 = paths.resolve_data_dir(portable_flag=False)
            assert p3 is True and d3 == t / "data"
            (t / "portable.txt").unlink()
            (t / "data").mkdir()
            d4, p4 = paths.resolve_data_dir(portable_flag=False)
            assert p4 is True and d4 == t / "data"
        finally:
            if not orig_frozen:
                delattr(sys, "frozen")
            paths.executable_dir = orig_exec


def test_config_validation_and_migration():
    cfg = validate_config("bad-json")
    assert cfg["theme"] == "light" and cfg["scale"] == 0.5 and cfg["scene_mode"] == "daily"

    # v0.x migration: split dnd_hide_panel / dnd_mute_sound -> dnd_quiet
    migrated = validate_config({"dnd_hide_panel": False, "dnd_mute_sound": False, "scale": 1.13, "theme": "dark"})
    assert migrated["dnd_quiet"] is False
    assert migrated["scale"] == 1.25
    assert migrated["theme"] == "dark"

    # Invalid values fall back safely
    safe = validate_config({"scale": float("nan"), "opacity": 0.33, "focus_minutes": 999, "x": True})
    assert safe["scale"] == 0.5 and safe["opacity"] == 1.0 and safe["focus_minutes"] == 25 and safe["x"] is None

    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "config.json"
        save_config({**DEFAULTS, "theme": "dark", "focus_minutes": 45, "edge_spots": {"0,0,1920,1040": {"side": "right", "y": 200}}, "docked_on": "0,0,1920,1040"}, p)
        loaded = load_config(p)
        assert loaded["theme"] == "dark" and loaded["focus_minutes"] == 45 and loaded["docked_on"] == "0,0,1920,1040"


def test_lazy_sprites_and_director():
    lib = SpriteLibrary()
    assert lib.total_frames() == 99
    assert {"idle", "walk", "peek", "focusSit", "notice", "drinkTea", "wave"} <= set(lib.actions)
    assert len(lib.head_tops) == 0  # Strictly lazy: nothing decoded at init!

    player = Player(lib)
    player.set_cycle_interval("peek", 10.0)
    player.play("peek")
    player.advance(3.5)
    assert player.index == 0
    player.advance(6.5)
    assert (player.index, player.elapsed) == (0, 0.0)
    player.advance(8.4)
    assert player.index == 1

    director = Director(player)
    assert director.request("focusSit", Director.SESSION, now=10.0)
    assert player.action == "focusSitEnter"
    for _ in range(30):
        director.advance(0.1)
    assert player.action == "focusSit"
    assert director.request("idle", Director.SESSION, now=20.0)
    assert player.action == "focusSitExit"
    for _ in range(30):
        director.advance(0.1)
    assert player.action == "idle"

    vp = VariantPicker()
    seq = [vp.pick({"a": 2, "b": 2}) for _ in range(40)]
    assert not any(a == b == c for a, b, c in zip(seq, seq[1:], seq[2:]))


def test_focus_and_stats():
    now = [100.0]
    s = FocusSession(clock=lambda: now[0])
    s.start(25, 5)
    assert s.active and s.quiet and s.remaining == 1500 and s.progress == 0.0
    now[0] += 750.0
    assert s.remaining == 750 and abs(s.progress - 0.5) < 0.01
    s.pause_resume()
    now[0] += 300.0
    assert s.paused and s.remaining == 750
    s.pause_resume()
    now[0] += 750.0
    assert s.poll() == "focus_done" and s.phase == "break"

    with tempfile.TemporaryDirectory() as tmp:
        sp = Path(tmp) / "session.json"
        save_session(s, sp)
        s2 = FocusSession()
        assert load_session(s2, sp) and s2.phase == "break"

        st = FocusStats(Path(tmp) / "stats.json")
        assert st.credit("sid1", "focus", 1500)
        assert not st.credit("sid1", "focus", 1500)  # idempotent
        assert not st.credit("sid1", "partial", 300)  # never double-count
        assert st.credit("sid1", "break")
        recent = st.recent_days(7)
        assert len(recent) == 7 and recent[-1]["is_today"] and recent[-1]["minutes"] == 25
        st.clear()
        assert st.today()["focus_seconds"] == 0


def test_notes_and_celebration():
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "notes.json"
        ns = NoteStore(p)
        ok, _ = ns.add("写单元测试")
        assert ok
        ok, _ = ns.add("重构控制中心")
        assert ok
        n1, n2 = ns.notes[0]["id"], ns.notes[1]["id"]
        assert ns.toggle_pin_by_id(n2) == (True, True)
        assert [x["id"] for x in ns.ordered_notes("all")] == [n2, n1]
        assert ns.set_focus_task(n2) and ns.active_focus_note()["id"] == n2
        assert ns.edit_by_id(n2, "完成控制中心 v1.0")[0]
        assert ns.complete_by_id(n2)
        assert ns.active_focus_note() is None  # auto-cleared on completion
        assert [x["id"] for x in ns.ordered_notes("all")] == [n1, n2]  # done drops to bottom
        assert ns.clear_done() == 1 and len(ns.notes) == 1

        # Cap check
        for i in range(MAX_NOTES):
            ns.add(f"任务 {i}")
        assert len(ns.notes) == MAX_NOTES
        assert not ns.add("溢出")[0]

        # Reload persistence
        ns2 = NoteStore(p)
        assert len(ns2.notes) == MAX_NOTES

    clk = [0.0]
    cel = Celebration(cooldown=20.0, clock=lambda: clk[0])
    assert cel.decide() == "happy"
    assert cel.decide() == "bubble"  # cooldown active
    clk[0] = 25.0
    assert cel.decide(scene_quiet=True) == "silent"
    assert cel.decide(focusing=True) == "bubble"


def test_scene_scheduler_desktop_and_updater():
    scene = SceneState(enter_seconds=2, exit_seconds=3)
    assert not scene.observe(True, 0.0)
    assert scene.observe(True, 2.1) and scene.quiet
    assert not scene.observe(False, 3.0)
    assert scene.observe(False, 6.2) and not scene.quiet

    sch = ActionScheduler({"walk": 10.0, "speech": 5.0}, now=0.0, budget=2)
    assert sch.poll(6.0) == "speech"
    sch.record_started("speech", 6.0)
    assert sch.budget_used(6.0) == 1
    assert sch.poll(10.5) is None  # walk costs 2, remaining budget is 1

    prox = Proximity()
    assert prox.update(0.5, 0.0) is None
    assert prox.update(0.5, 2.1) == "enter"
    assert prox.update(1.3, 3.0) is None
    assert prox.update(1.3, 6.1) == "exit"
    ratio, side = cursor_ratio((50, 100), 100, 100, 200, 200)
    assert side == "left" and ratio > 0

    rem = WellnessReminder(30, now=0.0)
    assert rem.poll(1000.0) is None
    assert rem.poll(1800.0, suppressed=True) is None
    assert rem.poll(3600.0)[0] == "water"
    assert rem.poll(5400.0)[0] == "stretch"

    # Desktop geometry & perch
    assert fitted_scale(1.0, (0, 0, 1920, 1040), 96) == 1.0
    assert clamped_position(-50, 9999, 256, 256, (0, 0, 1920, 1040)) == (0, 784)
    assert dragged_position(-100, 100, 256, 256, (0, 0, 1920, 1040), [(0, 0, 1920, 1040), (-1920, 0, 0, 1040)])[0] == -100
    assert mirrored_for("right", "left") is True and inward_direction("left") == "right"
    assert horizontal_clip(-20, 200, (0, 0, 1920, 1040)) == (20, 200)
    assert 0.0 <= ease_out_pop(0.5) <= 1.0 and smoothstep(0.5) == 0.5 and settle_offset(1.0) == 0.0

    perch = WindowPerch()
    hit = WindowPerch.find_candidate(300, 100, 200, 200, [(11, (200, 305, 900, 800))])
    assert hit and hit[0] == 11
    x, y = perch.attach(11, (200, 305, 900, 800), 300, 200, 200, pet_y=100)
    assert perch.active and y < 305
    assert perch.follow((220, 320, 920, 820), (0, 0, 1920, 1040), 200, 200) is not None
    assert perch.follow(None, (0, 0, 1920, 1040), 200, 200) is None and not perch.active

    # Edge dock & drag inertia
    dock = EdgeDock()
    assert EdgeDock.choose(5, 256, (0, 0, 1920, 1040)) == "left"
    dock.begin("left", (0, 0, 1920, 1040), 10, 300, 256, 0.5)
    assert dock.advance(0.28) < 0
    assert dock.clear() == (10, 300)

    t = [0.0]
    di = DragInertia(clock=lambda: t[0])
    di.begin(100, 100)
    t[0] = 0.05
    di.sample(150, 100)
    assert di.release() and di.active
    dx, _ = di.advance(0.05)
    assert dx > 0
    assert PanelFade(clock=lambda: 0.0).strength == 1.0

    # Updater & backup
    assert parse_version("v1.0.0") == (1, 0, 0)
    assert compare("1.0.0", "v1.1.0") == -1 and compare("1.0.0", "1.0.0") == 0
    assert "发现新版本" in describe_short("1.0.0", {"version": "v1.2.0"})
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "config.json").write_text("{}", encoding="utf-8")
        (d / "notes.json").write_text("{}", encoding="utf-8")
        zp, cnt = backup_private_data(d)
        assert cnt == 2 and zp.is_file()
        with zipfile.ZipFile(zp) as zf:
            assert set(zf.namelist()) == {"config.json", "notes.json"}


def main():
    test_portable_paths()
    test_config_validation_and_migration()
    test_lazy_sprites_and_director()
    test_focus_and_stats()
    test_notes_and_celebration()
    test_scene_scheduler_desktop_and_updater()
    print("test_core.py: ALL PASSED")


if __name__ == "__main__":
    main()
