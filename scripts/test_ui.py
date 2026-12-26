"""UI theme WCAG contrast, GDI+ vector rendering, overlays, Hub painting & GDI leak tests."""
import ctypes as C
from pathlib import Path
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.platform import win32 as w
from src.ui.canvas import Canvas, FontPool
from src.ui.overlays import BubblePainter, CapsulePainter, FocusPainter
from src.ui.theme import DARK, LIGHT, Theme, argb


def _rel_luminance(rgb: int) -> float:
    def ch(v):
        s = v / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4
    r, g, b = (rgb >> 16) & 0xFF, (rgb >> 8) & 0xFF, rgb & 0xFF
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast_ratio(fg: int, bg: int) -> float:
    l1, l2 = _rel_luminance(fg), _rel_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def test_wcag_contrast():
    for theme in (LIGHT, DARK):
        assert contrast_ratio(theme.text, theme.bg) >= 10.0, f"{theme.name}: text/bg"
        assert contrast_ratio(theme.text, theme.surface) >= 10.0, f"{theme.name}: text/surface"
        assert contrast_ratio(theme.text_secondary, theme.surface) >= 4.5, f"{theme.name}: secondary/surface"
        assert contrast_ratio(theme.on_accent, theme.accent) >= 4.5, f"{theme.name}: on_accent/accent"
        assert contrast_ratio(theme.accent, theme.accent_soft) >= 4.5, f"{theme.name}: accent/accent_soft"


def save_surface_png(surface: w.Surface, path: Path):
    """Pure-stdlib PNG encoder for premultiplied BGRA Surface (for visual QA)."""
    width, height = surface.width, surface.height
    raw = C.string_at(surface.bits, width * height * 4)
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        base = y * width * 4
        for x in range(width):
            o = base + x * 4
            b, g, r, a = raw[o], raw[o + 1], raw[o + 2], raw[o + 3]
            if 0 < a < 255:
                r = min(255, r * 255 // a)
                g = min(255, g * 255 // a)
                b = min(255, b * 255 // a)
            rows.extend((r, g, b, a))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def test_canvas_icons_and_overlays(preview_dir: Path | None = None):
    imaging = w.Imaging()
    fonts = FontPool()
    fp = FocusPainter()
    bp = BubblePainter()
    cp = CapsulePainter()
    try:
        icons = (
            "clock", "list", "sliders", "database", "tea", "play", "pause", "stop",
            "check", "pin", "pin_filled", "edit", "trash", "plus", "close", "sun",
            "moon", "refresh", "folder", "pet_mark",
        )
        with Canvas(320, 64, 1.0, fonts) as cv:
            cv.clear(argb(LIGHT.surface))
            for i, name in enumerate(icons):
                cv.draw_icon(name, 16 + (i % 10) * 30, 18 + (i // 10) * 28, 16, argb(LIGHT.accent), 1.6)
            surf = cv.to_surface()
            px = C.string_at(surf.bits, surf.width * surf.height * 4)
            assert len(px) == 320 * 64 * 4
            surf.close()

        for theme in (LIGHT, DARK):
            s1 = fp.surface(1125, "focus", False, 0.25, 1.0, theme, hover_btn=0, scale=1.0, task_title="完成架构重构")
            s2 = fp.surface(240, "break", False, 0.2, 0.0, theme, hover_btn=-1, scale=1.0)
            b1 = bp.surface("Ciallo～ 统一设计系统上线啦！", theme, 1.0, tail_up=False)
            b2 = bp.surface("上方弹出测试", theme, 1.25, tail_up=True)
            c1 = cp.surface(False, False, 1, theme, 1.0)
            c2 = cp.surface(True, True, 0, theme, 1.5)
            for surf in (s1, s2, b1, b2, c1, c2):
                px = C.string_at(surf.bits, surf.width * surf.height * 4)
                assert sum(a > 0 for a in px[3::4]) > 300
            if preview_dir:
                save_surface_png(s1, preview_dir / f"overlay_focus_{theme.name}.png")
                save_surface_png(b1, preview_dir / f"overlay_bubble_{theme.name}.png")
                save_surface_png(c1, preview_dir / f"overlay_capsule_{theme.name}.png")
    finally:
        cp.close()
        bp.close()
        fp.close()
        fonts.close()
        imaging.close()


def test_hub_paint_and_zero_gdi_leaks(preview_dir: Path | None = None):
    from src.app import PetApp

    app = PetApp(test_mode=True, preview=True)
    proc = w.kernel.GetCurrentProcess()
    try:
        app.notes.add("完成 PixelPet v1.0 架构重构")
        app.notes.add("整理 GitHub 发行说明")
        app.notes.add("给桌宠泡一杯热茶")
        app.notes.toggle_pin_by_id(app.notes.notes[0]["id"])
        app.notes.complete_by_id(app.notes.notes[2]["id"])
        app.stats.credit("demo1", "focus", 1500)
        app.stats.credit("demo2", "focus", 900)
        app.stats.credit("demo1", "break")
        app.focus_note(app.notes.notes[0]["id"])

        hub = app.ensure_hub()
        # Warm up fonts
        s0 = hub.render_surface()
        s0.close()
        before = w.user.GetGuiResources(proc, 0)

        for theme_name in ("light", "dark"):
            app.set_theme(theme_name)
            for tab in ("todo", "focus", "settings", "data"):
                hub.tab = tab
                for _ in range(4):
                    surf = hub.render_surface()
                    assert surf.width > 400 and surf.height > 500
                    assert len(hub.hits) >= 6
                    if preview_dir:
                        save_surface_png(surf, preview_dir / f"hub_{tab}_{theme_name}.png")
                    surf.close()

        after = w.user.GetGuiResources(proc, 0)
        assert after - before <= 2, f"GDI leak detected: before={before}, after={after}"
    finally:
        app.close()


def main():
    preview_dir = None
    if "--render-preview" in sys.argv:
        preview_dir = Path(sys.argv[sys.argv.index("--render-preview") + 1])
    test_wcag_contrast()
    test_canvas_icons_and_overlays(preview_dir)
    test_hub_paint_and_zero_gdi_leaks(preview_dir)
    print("test_ui.py: ALL PASSED")


if __name__ == "__main__":
    main()
