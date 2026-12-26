"""Reproducible lightweight Windows one-file build (runtime assets only)."""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.version import VERSION

APP_NAME = f"PixelPet-v{VERSION}"


def asset_dirs() -> list[str]:
    meta = json.loads((ROOT / "assets/frame_meta.json").read_text(encoding="utf-8-sig"))
    dirs = set()
    for action, spec in meta.items():
        if "frame_files" in spec:
            for rel in spec["frame_files"]:
                parts = Path(rel).parts
                if len(parts) > 1:
                    dirs.add(parts[0])
        elif (ROOT / "assets" / action).is_dir():
            dirs.add(action)
    return sorted(dirs)


def main():
    icon = ROOT / "assets/app.ico"
    assert icon.is_file(), f"Missing application icon: {icon}"
    args = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", APP_NAME, "--icon", str(icon),
        "--version-file", str(ROOT / "scripts/version_info.txt"),
        "--distpath", str(ROOT / "release"),
        "--workpath", str(ROOT / "build/pyinstaller"),
        "--specpath", str(ROOT / "build"),
        "--exclude-module", "PyQt6",
        "--exclude-module", "tkinter",
        "--exclude-module", "unittest",
        "--exclude-module", "pydoc",
    ]
    for action in asset_dirs():
        args += ["--add-data", f"{ROOT / 'assets' / action}:assets/{action}"]
    for name in ("frame_meta.json", "app.ico", "companion.json"):
        args += ["--add-data", f"{ROOT / 'assets' / name}:assets"]
    args.append(str(ROOT / "pet.py"))
    subprocess.run(args, cwd=ROOT, check=True)
    exe = ROOT / "release" / f"{APP_NAME}.exe"
    print(f"Built {exe} ({exe.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
