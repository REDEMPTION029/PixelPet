"""Application root & portable-first runtime data path resolution."""
import os
import sys
from pathlib import Path

# Source layout: <ROOT>/src/platform/paths.py -> parents[2] is project root.
# PyInstaller --onefile extracts bundled files into sys._MEIPASS.
ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))


def executable_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def resolve_data_dir(portable_flag: bool = False) -> tuple[Path, bool]:
    """Return (data_dir, is_portable).

    Priority:
    1. Explicit ``PIXELPET_DATA_DIR`` environment variable (for tests / custom profiles).
    2. Frozen exe with ``--portable``, sibling ``portable.txt``, or sibling ``data/`` folder.
    3. Frozen exe default: ``%LOCALAPPDATA%\\PixelPet``.
    4. Source checkout default: ``<ROOT>/runtime``.
    """
    env = os.environ.get("PIXELPET_DATA_DIR", "").strip()
    if env:
        return Path(env), True
    if getattr(sys, "frozen", False):
        exe_dir = executable_dir()
        if portable_flag or (exe_dir / "portable.txt").is_file() or (exe_dir / "data").is_dir():
            return exe_dir / "data", True
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
        return base / "PixelPet", False
    return executable_dir() / "runtime", True


DATA_DIR, IS_PORTABLE = resolve_data_dir("--portable" in sys.argv)


def configure_portable(enabled: bool = True) -> tuple[Path, bool]:
    """Re-resolve module-level DATA_DIR / IS_PORTABLE when CLI flags are parsed."""
    global DATA_DIR, IS_PORTABLE
    DATA_DIR, IS_PORTABLE = resolve_data_dir(enabled)
    return DATA_DIR, IS_PORTABLE
