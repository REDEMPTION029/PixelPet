"""Leak-free GDI+ 2D drawing toolkit & crisp geometric vector icon renderer."""
import ctypes as C
import math
from ..platform import win32 as w
from .theme import Theme, UI_FONTS, argb


class FontPool:
    """Caches GDI+ Font / FontFamily / StringFormat handles and disposes them cleanly."""

    def __init__(self):
        self._families: dict[tuple[str, ...], w.PTR] = {}
        self._fonts: dict[tuple[tuple[str, ...], float, int], w.PTR] = {}
        self._formats: dict[tuple[int, int, bool, bool], w.PTR] = {}

    def font(self, names: tuple[str, ...], size: float, bold: bool = False):
        style = 1 if bold else 0
        key = (names, float(size), style)
        if key not in self._fonts:
            fam = self._families.get(names)
            if fam is None:
                fam = w.PTR()
                for name in names:
                    if w.gdip.GdipCreateFontFamilyFromName(name, None, C.byref(fam)) == 0:
                        break
                else:
                    w.gdicheck(w.gdip.GdipGetGenericFontFamilySansSerif(C.byref(fam)))
                self._families[names] = fam
            f = w.PTR()
            w.gdicheck(w.gdip.GdipCreateFont(fam, float(size), style, 2, C.byref(f)))
            self._fonts[key] = f
        return self._fonts[key]

    def fmt(self, align: int = 0, valign: int = 1, ellipsis: bool = True, wrap: bool = False):
        key = (align, valign, bool(ellipsis), bool(wrap))
        if key not in self._formats:
            sf = w.PTR()
            flags = 0 if wrap else 0x1000  # StringFormatFlagsNoWrap
            w.gdicheck(w.gdip.GdipCreateStringFormat(flags, 0, C.byref(sf)))
            w.gdicheck(w.gdip.GdipSetStringFormatAlign(sf, align))
            w.gdicheck(w.gdip.GdipSetStringFormatLineAlign(sf, valign))
            if ellipsis:
                w.gdicheck(w.gdip.GdipSetStringFormatTrimming(sf, 3))  # EllipsisCharacter
            self._formats[key] = sf
        return self._formats[key]

    def close(self):
        for sf in self._formats.values():
            w.gdip.GdipDeleteStringFormat(sf)
        self._formats.clear()
        for f in self._fonts.values():
            w.gdip.GdipDeleteFont(f)
        self._fonts.clear()
        for fam in self._families.values():
            w.gdip.GdipDeleteFontFamily(fam)
        self._families.clear()


def measure_text(pool: FontPool, text: str, font, max_w: float, max_h: float = 180.0, wrap: bool = True) -> tuple[float, float]:
    bmp, gfx = w.PTR(), w.PTR()
    w.gdicheck(w.gdip.GdipCreateBitmapFromScan0(4, 4, 0, 0xE200B, None, C.byref(bmp)))
    try:
        w.gdicheck(w.gdip.GdipGetImageGraphicsContext(bmp, C.byref(gfx)))
        try:
            layout = w.RectF(0, 0, float(max_w), float(max_h))
            bounds = w.RectF()
            sf = pool.fmt(0, 0, ellipsis=False, wrap=wrap)
            w.gdicheck(w.gdip.GdipMeasureString(gfx, text, len(text), font, C.byref(layout), sf, C.byref(bounds), None, None))
            return float(bounds.Width), float(bounds.Height)
        finally:
            w.gdip.GdipDeleteGraphics(gfx)
    finally:
        w.gdip.GdipDisposeImage(bmp)


class Canvas:
    """High-DPI offscreen GDI+ surface builder yielding a premultiplied BGRA w.Surface."""

    def __init__(self, width: float, height: float, scale: float = 1.0, fonts: FontPool | None = None):
        self.logical_w = float(width)
        self.logical_h = float(height)
        self.scale = max(1.0, min(2.5, float(scale)))
        self.px_w = max(1, round(self.logical_w * self.scale))
        self.px_h = max(1, round(self.logical_h * self.scale))
        self.fonts = fonts
        self._bitmap = w.PTR()
        self._gfx = w.PTR()

    def __enter__(self):
        w.gdicheck(w.gdip.GdipCreateBitmapFromScan0(self.px_w, self.px_h, 0, 0xE200B, None, C.byref(self._bitmap)))
        try:
            w.gdicheck(w.gdip.GdipGetImageGraphicsContext(self._bitmap, C.byref(self._gfx)))
            w.gdip.GdipGraphicsClear(self._gfx, 0)
            w.gdip.GdipSetSmoothingMode(self._gfx, 4)        # AntiAlias
            w.gdip.GdipSetTextRenderingHint(self._gfx, 4)    # AntiAliasGridFit (safe for alpha)
            w.gdicheck(w.gdip.GdipScaleWorldTransform(self._gfx, self.scale, self.scale, 0))
        except Exception:
            self.dispose()
            raise
        return self

    def __exit__(self, exc_type, exc, tb):
        self.dispose()
        return False

    def dispose(self):
        if self._gfx and self._gfx.value:
            w.gdip.GdipDeleteGraphics(self._gfx)
            self._gfx = w.PTR()
        if self._bitmap and self._bitmap.value:
            w.gdip.GdipDisposeImage(self._bitmap)
            self._bitmap = w.PTR()

    def to_surface(self) -> w.Surface:
        if self._gfx and self._gfx.value:
            w.gdip.GdipDeleteGraphics(self._gfx)
            self._gfx = w.PTR()
        bits = w.BITMAPDATA()
        rect = w.GDIRECT(0, 0, self.px_w, self.px_h)
        w.gdicheck(w.gdip.GdipBitmapLockBits(self._bitmap, C.byref(rect), 1, 0xE200B, C.byref(bits)))
        try:
            row = self.px_w * 4
            if bits.Stride == row:
                pixels = C.string_at(bits.Scan0, row * self.px_h)
            else:
                pixels = b"".join(C.string_at(bits.Scan0 + y * bits.Stride, row) for y in range(self.px_h))
        finally:
            w.gdip.GdipBitmapUnlockBits(self._bitmap, C.byref(bits))
        return w.Surface(self.px_w, self.px_h, pixels)

    def clear(self, color: int):
        w.gdip.GdipGraphicsClear(self._gfx, color)

    def set_clip(self, x: float, y: float, width: float, height: float):
        w.gdip.GdipSetClipRect(self._gfx, x, y, width, height, 0)

    def reset_clip(self):
        w.gdip.GdipResetClip(self._gfx)

    @staticmethod
    def _rounded_path(x: float, y: float, width: float, height: float, r: float):
        r = max(0.0, min(r, width / 2.0, height / 2.0))
        path = w.PTR()
        w.gdicheck(w.gdip.GdipCreatePath(0, C.byref(path)))
        if r < 0.5:
            w.gdip.GdipAddPathLine(path, x, y, x + width, y)
            w.gdip.GdipAddPathLine(path, x + width, y, x + width, y + height)
            w.gdip.GdipAddPathLine(path, x + width, y + height, x, y + height)
            w.gdip.GdipClosePathFigure(path)
            return path
        d = r * 2.0
        w.gdip.GdipAddPathArc(path, x, y, d, d, 180, 90)
        w.gdip.GdipAddPathArc(path, x + width - d, y, d, d, 270, 90)
        w.gdip.GdipAddPathArc(path, x + width - d, y + height - d, d, d, 0, 90)
        w.gdip.GdipAddPathArc(path, x, y + height - d, d, d, 90, 90)
        w.gdip.GdipClosePathFigure(path)
        return path

    def fill_rect(self, x: float, y: float, width: float, height: float, color: int):
        brush = w.PTR()
        w.gdicheck(w.gdip.GdipCreateSolidFill(color, C.byref(brush)))
        try:
            w.gdip.GdipFillRectangle(self._gfx, brush, x, y, width, height)
        finally:
            w.gdip.GdipDeleteBrush(brush)

    def fill_round_rect(self, x: float, y: float, width: float, height: float, r: float, color: int):
        if width <= 0 or height <= 0:
            return
        path = self._rounded_path(x, y, width, height, r)
        brush = w.PTR()
        w.gdicheck(w.gdip.GdipCreateSolidFill(color, C.byref(brush)))
        try:
            w.gdip.GdipFillPath(self._gfx, brush, path)
        finally:
            w.gdip.GdipDeleteBrush(brush)
            w.gdip.GdipDeletePath(path)

    def stroke_round_rect(self, x: float, y: float, width: float, height: float, r: float, color: int, stroke: float = 1.0):
        if width <= 0 or height <= 0:
            return
        path = self._rounded_path(x, y, width, height, r)
        pen = w.PTR()
        w.gdicheck(w.gdip.GdipCreatePen1(color, float(stroke), 2, C.byref(pen)))
        try:
            w.gdip.GdipDrawPath(self._gfx, pen, path)
        finally:
            w.gdip.GdipDeletePen(pen)
            w.gdip.GdipDeletePath(path)

    def card(self, x: float, y: float, width: float, height: float, r: float,
             fill: int, border: int | None = None, shadow_rgb: int | None = None, shadow_alpha: int = 0):
        if shadow_rgb is not None and shadow_alpha > 0:
            self.fill_round_rect(x, y + 3, width, height, r + 1, argb(shadow_rgb, shadow_alpha // 2))
            self.fill_round_rect(x, y + 1.5, width, height, r, argb(shadow_rgb, shadow_alpha))
        self.fill_round_rect(x, y, width, height, r, fill)
        if border is not None:
            self.stroke_round_rect(x + 0.5, y + 0.5, width - 1.0, height - 1.0, r, border, 1.0)

    def fill_circle(self, cx: float, cy: float, r: float, color: int):
        brush = w.PTR()
        w.gdicheck(w.gdip.GdipCreateSolidFill(color, C.byref(brush)))
        try:
            w.gdip.GdipFillEllipse(self._gfx, brush, cx - r, cy - r, r * 2.0, r * 2.0)
        finally:
            w.gdip.GdipDeleteBrush(brush)

    def stroke_circle(self, cx: float, cy: float, r: float, color: int, stroke: float = 1.5):
        pen = w.PTR()
        w.gdicheck(w.gdip.GdipCreatePen1(color, float(stroke), 2, C.byref(pen)))
        try:
            w.gdip.GdipDrawEllipse(self._gfx, pen, cx - r, cy - r, r * 2.0, r * 2.0)
        finally:
            w.gdip.GdipDeletePen(pen)

    def line(self, x1: float, y1: float, x2: float, y2: float, color: int, stroke: float = 1.5, round_cap: bool = True):
        pen = w.PTR()
        w.gdicheck(w.gdip.GdipCreatePen1(color, float(stroke), 2, C.byref(pen)))
        try:
            if round_cap:
                w.gdip.GdipSetPenStartCap(pen, 2)  # LineCapRound
                w.gdip.GdipSetPenEndCap(pen, 2)
                w.gdip.GdipSetPenLineJoin(pen, 2)
            w.gdip.GdipDrawLine(self._gfx, pen, x1, y1, x2, y2)
        finally:
            w.gdip.GdipDeletePen(pen)

    def polyline(self, pts: list[tuple[float, float]], color: int, stroke: float = 1.6, closed: bool = False):
        if len(pts) < 2:
            return
        path = w.PTR()
        w.gdicheck(w.gdip.GdipCreatePath(0, C.byref(path)))
        pen = w.PTR()
        w.gdicheck(w.gdip.GdipCreatePen1(color, float(stroke), 2, C.byref(pen)))
        try:
            w.gdip.GdipSetPenStartCap(pen, 2)
            w.gdip.GdipSetPenEndCap(pen, 2)
            w.gdip.GdipSetPenLineJoin(pen, 2)
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                w.gdip.GdipAddPathLine(path, x1, y1, x2, y2)
            if closed:
                w.gdip.GdipClosePathFigure(path)
            w.gdip.GdipDrawPath(self._gfx, pen, path)
        finally:
            w.gdip.GdipDeletePen(pen)
            w.gdip.GdipDeletePath(path)

    def fill_polygon(self, pts: list[tuple[float, float]], color: int):
        if len(pts) < 3:
            return
        path = w.PTR()
        w.gdicheck(w.gdip.GdipCreatePath(0, C.byref(path)))
        brush = w.PTR()
        w.gdicheck(w.gdip.GdipCreateSolidFill(color, C.byref(brush)))
        try:
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                w.gdip.GdipAddPathLine(path, x1, y1, x2, y2)
            w.gdip.GdipClosePathFigure(path)
            w.gdip.GdipFillPath(self._gfx, brush, path)
        finally:
            w.gdip.GdipDeleteBrush(brush)
            w.gdip.GdipDeletePath(path)

    def text(self, value: str, x: float, y: float, width: float, height: float, font, color: int,
             align: int = 0, valign: int = 1, ellipsis: bool = True, wrap: bool = False):
        if not value:
            return
        brush = w.PTR()
        w.gdicheck(w.gdip.GdipCreateSolidFill(color, C.byref(brush)))
        try:
            sf = self.fonts.fmt(align, valign, ellipsis=ellipsis, wrap=wrap) if self.fonts else None
            box = w.RectF(x, y, max(1.0, width), max(1.0, height))
            w.gdip.GdipDrawString(self._gfx, value, len(value), font, C.byref(box), sf, brush)
        finally:
            w.gdip.GdipDeleteBrush(brush)

    def draw_toggle(self, x: float, y: float, checked: bool, theme: Theme,
                    hovered: bool = False, focused: bool = False):
        tw, th = 38.0, 22.0
        track = (theme.accent_hover if hovered else theme.accent) if checked else (
            theme.border_strong if hovered else theme.track_off
        )
        self.fill_round_rect(x, y, tw, th, th / 2.0, argb(track))
        if focused:
            self.stroke_round_rect(x - 2.0, y - 2.0, tw + 4.0, th + 4.0, (th + 4.0) / 2.0, argb(theme.ring), 1.8)
        knob_r = 8.0
        kx = x + tw - 11.0 if checked else x + 11.0
        ky = y + th / 2.0
        self.fill_circle(kx, ky + 0.6, knob_r, argb(theme.shadow_rgb, 28))
        self.fill_circle(kx, ky, knob_r, argb(theme.thumb))

    def draw_checkbox(self, x: float, y: float, size: float, checked: bool, theme: Theme, hovered: bool = False):
        if checked:
            self.fill_round_rect(x, y, size, size, 5.5, argb(theme.accent_hover if hovered else theme.accent))
            self.draw_icon("check", x + size / 2.0, y + size / 2.0, size * 0.68, argb(theme.on_accent), 1.9)
        else:
            bg = theme.surface_hover if hovered else theme.surface
            bd = theme.accent if hovered else theme.border_strong
            self.fill_round_rect(x, y, size, size, 5.5, argb(bg))
            self.stroke_round_rect(x + 0.6, y + 0.6, size - 1.2, size - 1.2, 5.0, argb(bd), 1.4)

    def arc(self, cx: float, cy: float, r: float, start_deg: float, sweep_deg: float, color: int, stroke: float = 1.6):
        pen = w.PTR()
        w.gdicheck(w.gdip.GdipCreatePen1(color, float(stroke), 2, C.byref(pen)))
        try:
            w.gdip.GdipSetPenStartCap(pen, 2)
            w.gdip.GdipSetPenEndCap(pen, 2)
            w.gdip.GdipDrawArc(self._gfx, pen, cx - r, cy - r, r * 2.0, r * 2.0, start_deg, sweep_deg)
        finally:
            w.gdip.GdipDeletePen(pen)

    def draw_icon(self, name: str, cx: float, cy: float, size: float, color: int, stroke: float = 1.6,
                  inner_color: int | None = None):
        """Render clean geometric vector icons without relying on emoji fonts."""
        s = size / 2.0
        if name == "clock":
            self.stroke_circle(cx, cy, s * 0.88, color, stroke)
            self.polyline([(cx, cy - s * 0.48), (cx, cy), (cx + s * 0.38, cy + s * 0.22)], color, stroke)
        elif name == "list":
            for dy in (-0.48, 0.0, 0.48):
                yy = cy + s * dy
                self.fill_circle(cx - s * 0.62, yy, max(1.0, stroke * 0.68), color)
                self.line(cx - s * 0.24, yy, cx + s * 0.72, yy, color, stroke)
        elif name == "sliders":
            for dy, kx in ((-0.45, -0.2), (0.0, 0.35), (0.45, -0.35)):
                yy = cy + s * dy
                self.line(cx - s * 0.75, yy, cx + s * 0.75, yy, color, stroke * 0.9)
                self.fill_circle(cx + s * kx, yy, s * 0.22, color)
        elif name == "database":
            w_ = s * 1.3
            self.stroke_round_rect(cx - w_ / 2, cy - s * 0.72, w_, s * 0.46, s * 0.22, color, stroke)
            self.line(cx - w_ / 2, cy - s * 0.46, cx - w_ / 2, cy + s * 0.50, color, stroke)
            self.line(cx + w_ / 2, cy - s * 0.46, cx + w_ / 2, cy + s * 0.50, color, stroke)
            self.polyline([(cx - w_ / 2, cy + s * 0.04), (cx, cy + s * 0.22), (cx + w_ / 2, cy + s * 0.04)], color, stroke)
            self.polyline([(cx - w_ / 2, cy + s * 0.50), (cx, cy + s * 0.68), (cx + w_ / 2, cy + s * 0.50)], color, stroke)
        elif name == "tea":
            # Minimal teacup + rising steam
            self.stroke_round_rect(cx - s * 0.62, cy - s * 0.12, s * 1.06, s * 0.78, s * 0.22, color, stroke)
            self.polyline([(cx + s * 0.44, cy + s * 0.05), (cx + s * 0.76, cy + s * 0.14),
                           (cx + s * 0.76, cy + s * 0.42), (cx + s * 0.44, cy + s * 0.48)], color, stroke)
            self.line(cx - s * 0.22, cy - s * 0.38, cx - s * 0.22, cy - s * 0.72, color, stroke * 0.85)
            self.line(cx + s * 0.14, cy - s * 0.34, cx + s * 0.14, cy - s * 0.64, color, stroke * 0.85)
        elif name == "play":
            pts = [(cx - s * 0.42, cy - s * 0.70), (cx + s * 0.68, cy), (cx - s * 0.42, cy + s * 0.70)]
            self.fill_polygon(pts, color)
        elif name == "pause":
            bw = max(2.2, s * 0.34)
            bh = s * 1.15
            self.fill_round_rect(cx - s * 0.46, cy - bh / 2, bw, bh, 1.2, color)
            self.fill_round_rect(cx + s * 0.46 - bw, cy - bh / 2, bw, bh, 1.2, color)
        elif name == "stop":
            sz = s * 1.28
            self.fill_round_rect(cx - sz / 2, cy - sz / 2, sz, sz, max(1.0, sz * 0.22), color)
        elif name == "check":
            self.polyline([
                (cx - s * 0.62, cy + s * 0.02),
                (cx - s * 0.14, cy + s * 0.50),
                (cx + s * 0.66, cy - s * 0.46),
            ], color, stroke)
        elif name in ("pin", "pin_filled"):
            # Crisp 5-point star / pin mark
            pts = []
            for i in range(10):
                ang = -math.pi / 2 + i * math.pi / 5
                rad = s * (0.85 if i % 2 == 0 else 0.38)
                pts.append((cx + math.cos(ang) * rad, cy + math.sin(ang) * rad))
            if name == "pin_filled":
                self.fill_polygon(pts, color)
            else:
                self.polyline(pts, color, stroke * 0.85, closed=True)
        elif name == "edit":
            self.polyline([
                (cx - s * 0.55, cy + s * 0.55),
                (cx - s * 0.42, cy + s * 0.12),
                (cx + s * 0.38, cy - s * 0.64),
                (cx + s * 0.66, cy - s * 0.36),
                (cx - s * 0.12, cy + s * 0.44),
            ], color, stroke * 0.9, closed=True)
        elif name == "trash":
            self.line(cx - s * 0.68, cy - s * 0.45, cx + s * 0.68, cy - s * 0.45, color, stroke)
            self.line(cx - s * 0.26, cy - s * 0.72, cx + s * 0.26, cy - s * 0.72, color, stroke)
            self.polyline([
                (cx - s * 0.50, cy - s * 0.42),
                (cx - s * 0.42, cy + s * 0.66),
                (cx + s * 0.42, cy + s * 0.66),
                (cx + s * 0.50, cy - s * 0.42),
            ], color, stroke)
        elif name == "plus":
            self.line(cx - s * 0.6, cy, cx + s * 0.6, cy, color, stroke)
            self.line(cx, cy - s * 0.6, cx, cy + s * 0.6, color, stroke)
        elif name == "close":
            d = s * 0.54
            self.line(cx - d, cy - d, cx + d, cy + d, color, stroke)
            self.line(cx + d, cy - d, cx - d, cy + d, color, stroke)
        elif name == "sun":
            self.stroke_circle(cx, cy, s * 0.38, color, stroke)
            for i in range(8):
                ang = i * math.pi / 4
                self.line(
                    cx + math.cos(ang) * s * 0.62, cy + math.sin(ang) * s * 0.62,
                    cx + math.cos(ang) * s * 0.86, cy + math.sin(ang) * s * 0.86,
                    color, stroke * 0.9,
                )
        elif name == "moon":
            # Exact circle-circle intersection crescent opening top-right (+Y down screen coords)
            pts = []
            r_out = s * 0.78
            for i in range(17):
                ang = math.radians(17.1 + i * (255.4 / 16.0))
                pts.append((cx + math.cos(ang) * r_out, cy + math.sin(ang) * r_out))
            icx, icy, r_in = cx + s * 0.34, cy - s * 0.24, s * 0.62
            for i in range(13):
                ang = math.radians(240.4 - i * (191.2 / 12.0))
                pts.append((icx + math.cos(ang) * r_in, icy + math.sin(ang) * r_in))
            self.polyline(pts, color, stroke * 0.95, closed=True)
        elif name == "refresh":
            r = s * 0.68
            self.arc(cx, cy, r, 35, 290, color, stroke)
            ax, ay = cx + r * math.cos(math.radians(-35)), cy + r * math.sin(math.radians(-35))
            self.polyline([(ax - s * 0.06, ay - s * 0.42), (ax + s * 0.08, ay + s * 0.04), (ax - s * 0.38, ay + s * 0.04)], color, stroke)
        elif name == "folder":
            self.polyline([
                (cx - s * 0.75, cy - s * 0.52),
                (cx - s * 0.22, cy - s * 0.52),
                (cx - s * 0.04, cy - s * 0.28),
                (cx + s * 0.75, cy - s * 0.28),
                (cx + s * 0.75, cy + s * 0.58),
                (cx - s * 0.75, cy + s * 0.58),
            ], color, stroke, closed=True)
        elif name == "pet_mark":
            self.fill_round_rect(cx - s, cy - s, s * 2, s * 2, s * 0.55, color)
            inner = inner_color if inner_color is not None else argb(0xFFFFFF, 240)
            self.fill_circle(cx - s * 0.30, cy - s * 0.06, s * 0.16, inner)
            self.fill_circle(cx + s * 0.30, cy - s * 0.06, s * 0.16, inner)
            self.polyline([(cx - s * 0.24, cy + s * 0.32), (cx, cy + s * 0.48), (cx + s * 0.24, cy + s * 0.32)], inner, stroke)
