"""Validated application settings with clean v0.x -> v1.0 migration."""
import math
import re
from pathlib import Path
from ..platform.paths import DATA_DIR
from .storage import read_json, write_json

SPOT_KEY = re.compile(r"^-?\d{1,6},-?\d{1,6},-?\d{1,6},-?\d{1,6}$")

SCALE_CHOICES = (0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)
OPACITY_CHOICES = (1.0, 0.8, 0.6, 0.4)
FOCUS_CHOICES = (15, 25, 45, 60)
BREAK_CHOICES = (5, 10, 15)
WELLNESS_CHOICES = (0, 30, 45, 60)
CHAT_CHOICES = (45, 75, 150)
THEME_CHOICES = ("light", "dark")
SCENE_CHOICES = ("quiet", "daily", "lively")

DEFAULTS = {
    "x": None,
    "y": None,
    "theme": "light",
    "scale": 0.5,
    "opacity": 1.0,
    "topmost": True,
    "reduce_motion": False,
    "window_perch": True,
    "auto_start": False,
    "boss_hotkey": True,
    "position_locked": False,
    "mouse_passthrough": False,
    "scene_mode": "daily",
    "idle_chat": True,
    "chat_interval": 75,
    "auto_move": False,
    "auto_random": True,
    "auto_sleep": True,
    "edge_peek": True,
    "mouse_react": True,
    "focus_minutes": 25,
    "break_minutes": 5,
    "clock_sound": True,
    "wellness_minutes": 0,
    "fullscreen_dnd": True,
    "dnd_quiet": True,
    "edge_spots": {},
    "docked_on": None,
}

BOOL_KEYS = (
    "topmost", "reduce_motion", "window_perch", "auto_start", "boss_hotkey",
    "position_locked", "mouse_passthrough", "idle_chat", "auto_move",
    "auto_random", "auto_sleep", "edge_peek", "mouse_react",
    "clock_sound", "fullscreen_dnd", "dnd_quiet",
)


def spot_key(area) -> str:
    return ",".join(str(int(v)) for v in area)


def validate_config(raw) -> dict:
    cfg = dict(DEFAULTS)
    cfg["edge_spots"] = {}
    if not isinstance(raw, dict):
        return cfg

    # Coordinates
    for key in ("x", "y"):
        val = raw.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
            cfg[key] = max(-100000, min(100000, int(val)))

    # Theme
    if raw.get("theme") in THEME_CHOICES:
        cfg["theme"] = raw["theme"]

    # Scale (snap to 0.25 increments within [0.5, 2.0])
    sc = raw.get("scale", 0.5)
    if isinstance(sc, (int, float)) and not isinstance(sc, bool) and math.isfinite(sc):
        cfg["scale"] = max(0.5, min(2.0, round(float(sc) * 4) / 4))

    # Opacity
    op = raw.get("opacity")
    if isinstance(op, (int, float)) and not isinstance(op, bool) and math.isfinite(op):
        snapped = round(float(op), 2)
        if snapped in OPACITY_CHOICES:
            cfg["opacity"] = snapped

    # Booleans
    for key in BOOL_KEYS:
        if isinstance(raw.get(key), bool):
            cfg[key] = raw[key]

    # Migrate v0.x split DND flags if v1.0 unified key isn't present yet.
    if "dnd_quiet" not in raw and ("dnd_hide_panel" in raw or "dnd_mute_sound" in raw):
        cfg["dnd_quiet"] = bool(raw.get("dnd_hide_panel", True) or raw.get("dnd_mute_sound", True))

    # Discrete choices
    if raw.get("scene_mode") in SCENE_CHOICES:
        cfg["scene_mode"] = raw["scene_mode"]
    if type(raw.get("chat_interval")) is int and raw["chat_interval"] in CHAT_CHOICES:
        cfg["chat_interval"] = raw["chat_interval"]
    if type(raw.get("focus_minutes")) is int and raw["focus_minutes"] in FOCUS_CHOICES:
        cfg["focus_minutes"] = raw["focus_minutes"]
    if type(raw.get("break_minutes")) is int and raw["break_minutes"] in BREAK_CHOICES:
        cfg["break_minutes"] = raw["break_minutes"]
    if type(raw.get("wellness_minutes")) is int and raw["wellness_minutes"] in WELLNESS_CHOICES:
        cfg["wellness_minutes"] = raw["wellness_minutes"]

    # Monitor-indexed edge dock spots
    spots = raw.get("edge_spots")
    if isinstance(spots, dict):
        for key, spot in list(spots.items())[:8]:
            if (
                isinstance(key, str) and SPOT_KEY.match(key) and isinstance(spot, dict)
                and spot.get("side") in ("left", "right")
                and type(spot.get("y")) is int and -100000 <= spot["y"] <= 100000
            ):
                cfg["edge_spots"][key] = {"side": spot["side"], "y": spot["y"]}
    if raw.get("docked_on") in cfg["edge_spots"]:
        cfg["docked_on"] = raw["docked_on"]

    return cfg


def load_config(path: Path | None = None) -> dict:
    return validate_config(read_json(path or DATA_DIR / "config.json"))


def save_config(cfg: dict, path: Path | None = None) -> bool:
    return write_json(path or DATA_DIR / "config.json", validate_config(cfg), indent=2)
