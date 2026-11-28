"""Generate a lightweight offline review tool from the exact runtime frame manifest."""
import base64
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.action_catalog import CATALOG, ASSET_VERSION


def build_data(root=ROOT, embed=False):
    assets = root / 'assets'
    meta = json.loads((assets / 'frame_meta.json').read_text(encoding='utf-8-sig'))

    def png_data_uri(path):
        content = path.read_bytes()
        return 'data:image/png;base64,' + base64.b64encode(content).decode('ascii')

    clips = []
    fingerprint = hashlib.sha256()
    fingerprint.update(json.dumps(meta, sort_keys=True).encode('utf-8'))
    for action, spec in meta.items():
        names = spec.get('frame_files') or [p.relative_to(assets).as_posix()
                 for p in sorted((assets / action).glob(f'{action}_[0-9][0-9].png'))]
        durations = spec.get('frame_durations_ms', [spec.get('duration_ms', 200)] * len(names))
        frames = []
        for i, name in enumerate(names):
            path = (assets / name).resolve()
            if not path.is_relative_to(assets.resolve()) or not path.is_file():
                raise ValueError(f'Invalid asset: {name}')
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            fingerprint.update(digest.encode('ascii'))
            url = png_data_uri(path) if embed else f'../assets/{name}'
            frames.append({'name': name, 'ms': durations[i], 'sha256': digest, 'url': url,
                           'anchor': spec.get('anchors', [[256, 496]] * len(names))[i]})
        clips.append({'action': action, 'label': CATALOG.get(action, {}).get('label', action),
                      'frames': frames, 'grip_x': spec.get('grip_x'), 'loop_start': spec.get('loop_start', 0)})
    ref_url = png_data_uri(root / 'reference_original.png') if embed else '../reference_original.png'
    return {'format': 'pixelpet-review-assets-v1', 'version': ASSET_VERSION,
            'revision': fingerprint.hexdigest(), 'reference': ref_url, 'clips': clips}


def main():
    embed = '--embed' in sys.argv
    data = build_data(embed=embed)
    if embed:
        pool = {}
        compact = {**data, 'pool': pool, 'clips': []}
        for clip in data['clips']:
            frames = []
            for frame in clip['frames']:
                pool.setdefault(frame['name'], frame['url'])
                frames.append({**frame, 'url': frame['name']})
            compact['clips'].append({**clip, 'frames': frames})
        payload = compact
    else:
        payload = data
    template = (ROOT / 'scripts/workbench_template.html').read_text(encoding='utf-8')
    page = template.replace('__ASSET_DATA__', json.dumps(payload, ensure_ascii=False).replace('</', '<\\/'))
    path = ROOT / 'docs/动画验收工作台.html'
    path.write_text(page, encoding='utf-8')
    mode = 'embedded' if embed else 'relative-assets'
    print(f'Built offline workbench ({mode}): {len(data["clips"])} actions, {sum(len(c["frames"]) for c in data["clips"])} frames, {path.stat().st_size:,} bytes')


if __name__ == '__main__':
    main()
