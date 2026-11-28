"""User-initiated update check and private-data backup. No automatic downloads.

The check only reads the public GitHub release metadata after the user clicks.
Downloading is done by the user in a browser; the current exe stays untouched,
so the old version remains available as the rollback path.
"""
import json
import re
import time
import urllib.request
import zipfile
from pathlib import Path

REPOSITORY = 'REDEMPTION029/PixelPet'
RELEASES_API = f'https://api.github.com/repos/{REPOSITORY}/releases/latest'
RELEASES_PAGE = f'https://github.com/{REPOSITORY}/releases'
PRIVATE_FILES = ('config.json', 'session.json', 'notes.json', 'focus_stats.json', 'care.json')


def parse_version(text):
    match = re.match(r'^v?(\d+)\.(\d+)(?:\.(\d+))?$', (text or '').strip())
    if not match:
        return None
    return tuple(int(part or 0) for part in match.groups())


def compare(local, remote):
    """-1 if an update exists, 0 if equal, 1 if local is newer, None if unknown."""
    a, b = parse_version(local), parse_version(remote)
    if a is None or b is None:
        return None
    return (a > b) - (a < b)


def fetch_latest(timeout=8, opener=urllib.request.urlopen):
    request = urllib.request.Request(RELEASES_API, headers={
        'Accept': 'application/vnd.github+json', 'User-Agent': 'PixelPet-update-check'})
    with opener(request, timeout=timeout) as response:
        raw = json.loads(response.read(1024 * 1024).decode('utf-8'))
    if not isinstance(raw, dict) or not isinstance(raw.get('tag_name'), str):
        raise ValueError('发布信息格式无法识别')
    url = raw.get('html_url')
    if not isinstance(url, str) or not url.startswith(f'https://github.com/{REPOSITORY}/'):
        url = RELEASES_PAGE
    assets = [{'name': a.get('name'), 'size': a.get('size')} for a in raw.get('assets', [])
              if isinstance(a, dict) and isinstance(a.get('name'), str)][:12]
    notes = raw.get('body') if isinstance(raw.get('body'), str) else ''
    return {'version': raw['tag_name'], 'name': str(raw.get('name') or raw['tag_name'])[:80],
            'notes': notes[:1200], 'url': url, 'assets': assets}


def describe(local, result):
    if isinstance(result, Exception) or result is None:
        return (f'当前版本 v{local}。\r\n无法连接发布页（{result}）。\r\n'
                '离线时一切功能照常使用；可稍后再试。')
    state = compare(local, result['version'])
    head = {-1: f'发现新版本 {result["version"]}（当前 v{local}）。',
            0: f'已是最新版本 v{local}。',
            1: f'本地 v{local} 比发布页 {result["version"]} 更新（开发版本）。'}.get(state, f'无法比较版本：{result["version"]}')
    lines = [head]
    if state == -1:
        lines += ['', '更新前建议先点“备份我的数据”。', '下载由你在浏览器中完成；当前 exe 不会被覆盖，',
                  '如果新版有问题，继续运行旧 exe 即可回退。', '下载后可用 SHA256SUMS.txt 校验：',
                  'certutil -hashfile 文件名 SHA256', '', '变化摘要：', result['notes'].replace('\n', '\r\n')[:700]]
        if result['assets']:
            lines += ['', '附件：' + '、'.join(a['name'] for a in result['assets'])]
    return '\r\n'.join(lines)


def backup_private_data(data_dir, wall=None):
    """Zip private settings/progress/notes/stats into <data>/backups. Returns the path."""
    data_dir = Path(data_dir)
    target_dir = data_dir / 'backups'
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%Y%m%d-%H%M%S', time.localtime(time.time() if wall is None else wall))
    target = target_dir / f'pixelpet-data-{stamp}.zip'
    count = 0
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name in PRIVATE_FILES:
            path = data_dir / name
            if path.is_file():
                archive.write(path, name)
                count += 1
        packs = data_dir / 'packs'
        if packs.is_dir():
            for path in sorted(packs.rglob('*')):
                if path.is_file() and '.staging-' not in path.as_posix():
                    archive.write(path, path.relative_to(data_dir).as_posix())
                    count += 1
    return target, count
