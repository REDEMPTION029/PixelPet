"""Measure sprite alpha bounding boxes and calibrate per-frame anchors in frame_meta.json.

Preserves intentional jump arcs (`happy`) and edge-grip coordinates (`peek`), while
eliminating horizontal/vertical frame snaps on `walk`, `dragRun`, `walkEnter/Exit`,
`sleepEnter/Exit` and `adjustGlasses`.
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.native_api import Imaging

KEEP_FIXED = {'happy', 'peek'}


def measure_frame(imaging, path):
    w, h, data = imaging.decode(path)
    minx, miny, maxx, maxy = w, h, -1, -1
    for y in range(h):
        row = data[y * w * 4:(y + 1) * w * 4]
        for x in range(w):
            if row[x * 4 + 3] > 24:
                if x < minx:
                    minx = x
                if x > maxx:
                    maxx = x
                if y < miny:
                    miny = y
                if y > maxy:
                    maxy = y
    if maxx < 0:
        return 256, 496
    return round((minx + maxx) / 2), min(512, maxy + 2)


def main():
    meta_path = ROOT / 'assets/frame_meta.json'
    meta = json.loads(meta_path.read_text(encoding='utf-8-sig'))
    imaging = Imaging()
    try:
        for action, spec in meta.items():
            if action in KEEP_FIXED:
                continue
            files = spec.get('frame_files') or [
                p.relative_to(ROOT / 'assets').as_posix()
                for p in sorted((ROOT / 'assets' / action).glob(f'{action}_[0-9][0-9].png'))
            ]
            if not files:
                continue
            anchors = [list(measure_frame(imaging, ROOT / 'assets' / rel)) for rel in files]
            spec['anchors'] = anchors
            xs = [a[0] for a in anchors]
            ys = [a[1] for a in anchors]
            print(f'calibrated {action:14s}: {len(anchors)} frames  ax={min(xs)}..{max(xs)}  ay={min(ys)}..{max(ys)}')
    finally:
        imaging.close()
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('Updated', meta_path)


if __name__ == '__main__':
    main()
