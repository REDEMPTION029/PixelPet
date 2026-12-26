"""Single source of truth for PixelPet visual design tokens (Light & Dark)."""
from dataclasses import dataclass

UI_FONTS = ("Microsoft YaHei UI", "Segoe UI", "Microsoft YaHei")
MONO_FONTS = ("Cascadia Mono", "Consolas", "Courier New")

# 4/8px spacing & radius rhythm
SPACE_XS = 4
SPACE_SM = 8
SPACE_MD = 12
SPACE_LG = 16
SPACE_XL = 24

RADIUS_SM = 8
RADIUS_MD = 12
RADIUS_LG = 16


def argb(rgb: int, alpha: int = 255) -> int:
    return ((max(0, min(255, alpha)) & 0xFF) << 24) | (rgb & 0xFFFFFF)


def colorref(rgb: int) -> int:
    """Convert 0xRRGGBB to Win32 GDI COLORREF 0x00BBGGRR."""
    r = (rgb >> 16) & 0xFF
    g = (rgb >> 8) & 0xFF
    b = rgb & 0xFF
    return (b << 16) | (g << 8) | r


@dataclass(frozen=True)
class Theme:
    name: str
    is_dark: bool
    bg: int
    surface: int
    surface_subtle: int
    surface_hover: int
    surface_pressed: int
    border: int
    border_strong: int
    text: int
    text_secondary: int
    text_muted: int
    accent: int
    accent_hover: int
    accent_soft: int
    on_accent: int
    focus: int
    focus_soft: int
    rest: int
    rest_soft: int
    danger: int
    danger_soft: int
    shadow_rgb: int
    ring: int
    track_off: int
    thumb: int
    segment_track: int
    segment_active: int
    segment_border: int


LIGHT = Theme(
    name="light",
    is_dark=False,
    bg=0xF5F6F2,
    surface=0xFFFFFF,
    surface_subtle=0xECEFE9,
    surface_hover=0xE2E7DF,
    surface_pressed=0xD5DDD2,
    border=0xDCE2D8,
    border_strong=0xBEC8BA,
    text=0x1B2622,
    text_secondary=0x4D5C56,
    text_muted=0x73827B,
    accent=0x2A6857,
    accent_hover=0x215546,
    accent_soft=0xE2EFEA,
    on_accent=0xFFFFFF,
    focus=0xC46A28,
    focus_soft=0xFBF0E6,
    rest=0x267B75,
    rest_soft=0xE3F2F0,
    danger=0xC54242,
    danger_soft=0xFBEBEB,
    shadow_rgb=0x18241E,
    ring=0x2A6857,
    track_off=0xC8D1C6,
    thumb=0xFFFFFF,
    segment_track=0xECEFE9,
    segment_active=0xFFFFFF,
    segment_border=0xD8DFD4,
)

DARK = Theme(
    name="dark",
    is_dark=True,
    bg=0x15191D,
    surface=0x1E242B,
    surface_subtle=0x28303A,
    surface_hover=0x333D49,
    surface_pressed=0x3D4856,
    border=0x2E3640,
    border_strong=0x455160,
    text=0xEEF3F0,
    text_secondary=0xAEBBB5,
    text_muted=0x8E9C96,
    accent=0x5CC0A3,
    accent_hover=0x6FD0B3,
    accent_soft=0x1A2F29,
    on_accent=0x0C1714,
    focus=0xE69955,
    focus_soft=0x35261A,
    rest=0x52BCB4,
    rest_soft=0x1B3432,
    danger=0xE56B6B,
    danger_soft=0x382022,
    shadow_rgb=0x000000,
    ring=0x5BB89D,
    track_off=0x3D4652,
    thumb=0xF2F6F4,
    segment_track=0x161B20,
    segment_active=0x2D3540,
    segment_border=0x414D5C,
)

THEMES = {"light": LIGHT, "dark": DARK}


def get_theme(name: str) -> Theme:
    return THEMES.get(name, LIGHT)
