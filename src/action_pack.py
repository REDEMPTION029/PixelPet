"""Data-only action packs for the same character.

A pack is a folder (or ZIP) containing ``manifest.json`` and PNG frames. Nothing in
a pack is executed: only the manifest is parsed and only referenced PNG files are
read. Validation happens in a staging folder; a failed import never touches the
installed packs or the built-in character.
"""
import json
import math
import os
import re
import shutil
import struct
import time
import zipfile
from pathlib import Path, PurePosixPath

PACK_FORMAT = 1
CHARACTER_ID = 'pixelpet-glasses-girl'
ID_PATTERN = re.compile(r'^[a-z0-9][a-z0-9_-]{1,31}$')
ACTION_PATTERN = re.compile(r'^[A-Za-z][A-Za-z0-9]{1,31}$')
VERSION_PATTERN = re.compile(r'^\d{1,3}\.\d{1,3}(\.\d{1,3})?$')
ROLES = {
    'notice': '鼠标靠近时轻微注意（循环，需要正面一致的注视姿态）',
    'focus_sit': '专注时安静陪坐（循环，建议带进入/退出过渡）',
    'random': '随机小动作变体（单次）',
}
MAX_ACTIONS = 16
MAX_FRAMES = 96
MAX_PNG_BYTES = 4 * 1024 * 1024
MAX_ZIP_MEMBERS = 200
MAX_ZIP_BYTES = 96 * 1024 * 1024
PIXEL_BUDGET = MAX_FRAMES * 512 * 512
MAX_ENABLED = 8
PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'


class PackError(ValueError):
    """A user-facing (Chinese) reason why a pack cannot be used."""


def png_size(path):
    with open(path, 'rb') as handle:
        head = handle.read(24)
    if len(head) < 24 or head[:8] != PNG_SIGNATURE or head[12:16] != b'IHDR':
        raise PackError(f'不是有效的 PNG：{Path(path).name}')
    return struct.unpack('>II', head[16:24])


def _relative(name):
    if not isinstance(name, str) or not name or len(name) > 160 or '\\' in name or ':' in name:
        raise PackError(f'帧路径无效：{name!r}')
    path = PurePosixPath(name)
    if path.is_absolute() or any(part in ('', '.', '..') for part in path.parts):
        raise PackError(f'帧路径不能离开动作包目录：{name}')
    if path.suffix.lower() != '.png':
        raise PackError(f'帧只能是 PNG：{name}')
    return path


def _number_list(values, count, low, high, label):
    if not isinstance(values, list) or len(values) != count:
        raise PackError(f'{label} 数量必须与帧数一致')
    for value in values:
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise PackError(f'{label} 超出范围')


def validate_manifest(raw, base, builtin_actions=()):
    """Return a normalised manifest; raise PackError with a readable reason."""
    base = Path(base).resolve()
    if not isinstance(raw, dict):
        raise PackError('manifest.json 必须是对象')
    if raw.get('format') != PACK_FORMAT:
        raise PackError(f'不支持的动作包格式（需要 format = {PACK_FORMAT}）')
    pack_id = raw.get('id')
    if not isinstance(pack_id, str) or not ID_PATTERN.match(pack_id):
        raise PackError('id 只能使用 2-32 个小写字母、数字、- 或 _')
    name = raw.get('name')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
        raise PackError('name 需要 1-40 个字符')
    version = raw.get('version')
    if not isinstance(version, str) or not VERSION_PATTERN.match(version):
        raise PackError('version 需要形如 1.0 或 1.0.0')
    if raw.get('character') != CHARACTER_ID:
        raise PackError('这个动作包不是给当前人物制作的（character 不匹配）')
    description = raw.get('description', '')
    if not isinstance(description, str) or len(description) > 200:
        raise PackError('description 最多 200 个字符')
    actions = raw.get('actions')
    if not isinstance(actions, dict) or not 1 <= len(actions) <= MAX_ACTIONS:
        raise PackError(f'actions 需要 1-{MAX_ACTIONS} 个动作')
    builtin = set(builtin_actions)
    names = set(actions)
    normalised, files = {}, {}
    for action, spec in actions.items():
        if not ACTION_PATTERN.match(action):
            raise PackError(f'动作名无效：{action}')
        if not isinstance(spec, dict):
            raise PackError(f'{action} 的定义必须是对象')
        if action in builtin and spec.get('replaces') is not True:
            raise PackError(f'{action} 与内置动作同名；如确实要替换，需写 "replaces": true')
        frames = spec.get('frames')
        if not isinstance(frames, list) or not 1 <= len(frames) <= 24:
            raise PackError(f'{action} 需要 1-24 帧')
        resolved = []
        for frame in frames:
            relative = _relative(frame)
            path = (base / Path(*relative.parts)).resolve()
            if not path.is_relative_to(base):
                raise PackError(f'帧路径不能离开动作包目录：{frame}')
            if not path.is_file():
                raise PackError(f'缺少帧文件：{frame}')
            if path not in files:
                if path.stat().st_size > MAX_PNG_BYTES:
                    raise PackError(f'单帧超过 4 MiB：{frame}')
                if png_size(path) != (512, 512):
                    raise PackError(f'帧尺寸必须是 512×512：{frame}')
                files[path] = relative.as_posix()
            resolved.append(relative.as_posix())
        count = len(frames)
        duration = spec.get('duration_ms', 200)
        if type(duration) not in (int, float) or not 10 <= duration <= 10000:
            raise PackError(f'{action} 的 duration_ms 需要 10-10000')
        item = {'frame_files': resolved, 'duration_ms': duration,
                'loop': spec.get('loop', True), 'next': spec.get('next')}
        if type(item['loop']) is not bool:
            raise PackError(f'{action} 的 loop 必须是 true/false')
        if 'frame_durations_ms' in spec:
            _number_list(spec['frame_durations_ms'], count, 10, 10000, f'{action} 的 frame_durations_ms')
            item['frame_durations_ms'] = spec['frame_durations_ms']
        if 'anchors' in spec:
            anchors = spec['anchors']
            if not isinstance(anchors, list) or len(anchors) != count:
                raise PackError(f'{action} 的 anchors 数量必须与帧数一致')
            for anchor in anchors:
                _number_list(anchor, 2, 0, 512, f'{action} 的锚点')
            item['anchors'] = anchors
        loop_start = spec.get('loop_start', 0)
        if type(loop_start) is not int or not 0 <= loop_start < count:
            raise PackError(f'{action} 的 loop_start 超出帧范围')
        item['loop_start'] = loop_start
        if 'grip_x' in spec:
            if type(spec['grip_x']) not in (int, float) or not 0 <= spec['grip_x'] <= 512:
                raise PackError(f'{action} 的 grip_x 需要 0-512')
            item['grip_x'] = spec['grip_x']
        facing = spec.get('base_facing', 'left')
        if facing not in ('left', 'right'):
            raise PackError(f'{action} 的 base_facing 只能是 left/right')
        item['base_facing'] = facing
        for key in ('enter', 'exit', 'next'):
            target = spec.get(key)
            if target is None:
                continue
            if not isinstance(target, str) or (target not in names and target not in builtin):
                raise PackError(f'{action} 的 {key} 引用了不存在的动作：{target}')
            item[key] = target
        role = spec.get('role')
        if role is not None and role not in ROLES:
            raise PackError(f'{action} 的 role 不受支持：{role}')
        weight = spec.get('weight', 1)
        if type(weight) is not int or not 1 <= weight <= 10:
            raise PackError(f'{action} 的 weight 需要 1-10 的整数')
        label = spec.get('label', action)
        note = spec.get('note', '')
        if not isinstance(label, str) or not 1 <= len(label) <= 20 or not isinstance(note, str) or len(note) > 80:
            raise PackError(f'{action} 的 label 最多 20 字，note 最多 80 字')
        item.update(role=role, weight=weight, label=label, note=note, replaces=spec.get('replaces') is True)
        normalised[action] = item
    if len(files) > MAX_FRAMES or len(files) * 512 * 512 > PIXEL_BUDGET:
        raise PackError(f'总帧数超过预算（最多 {MAX_FRAMES} 张不同的 512×512 帧）')
    return {'format': PACK_FORMAT, 'id': pack_id, 'name': name.strip(), 'version': version,
            'character': CHARACTER_ID, 'description': description, 'actions': normalised,
            'base': str(base), 'files': sorted(files.values())}


def read_manifest(folder, builtin_actions=()):
    folder = Path(folder)
    path = folder / 'manifest.json'
    if not path.is_file():
        raise PackError('缺少 manifest.json')
    if path.stat().st_size > 256 * 1024:
        raise PackError('manifest.json 过大')
    try:
        raw = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as error:
        raise PackError(f'manifest.json 无法读取：{error}') from None
    return validate_manifest(raw, folder, builtin_actions)


def validate_enabled(value):
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        if isinstance(item, str) and ID_PATTERN.match(item) and item not in result:
            result.append(item)
    return result[:MAX_ENABLED]


class PackStore:
    """Installed packs under ``<data>/packs``. The previous copy is kept for rollback."""

    def __init__(self, root, builtin_actions=()):
        self.root = Path(root)
        self.builtin = tuple(builtin_actions)

    @property
    def previous_root(self):
        return self.root / '.previous'

    def installed(self):
        """List every installed pack with either its manifest or a load error."""
        result = []
        if not self.root.is_dir():
            return result
        for folder in sorted(self.root.iterdir()):
            if not folder.is_dir() or folder.name.startswith('.'):
                continue
            try:
                manifest = read_manifest(folder, self.builtin)
                if manifest['id'] != folder.name:
                    raise PackError('目录名与 id 不一致')
                result.append({'id': folder.name, 'manifest': manifest, 'error': None,
                               'previous': (self.previous_root / folder.name).is_dir()})
            except (PackError, OSError) as error:
                result.append({'id': folder.name, 'manifest': None, 'error': str(error),
                               'previous': (self.previous_root / folder.name).is_dir()})
        return result

    def load_enabled(self, enabled):
        manifests, errors = [], {}
        for pack_id in validate_enabled(enabled):
            folder = self.root / pack_id
            try:
                manifest = read_manifest(folder, self.builtin)
                if manifest['id'] != pack_id:
                    raise PackError('目录名与 id 不一致')
                manifests.append(manifest)
            except (PackError, OSError) as error:
                errors[pack_id] = str(error)
        return manifests, errors

    def _stage_folder(self, source, staging):
        manifest = read_manifest(source, self.builtin)
        staging.mkdir(parents=True)
        shutil.copy2(Path(source) / 'manifest.json', staging / 'manifest.json')
        for relative in manifest['files']:
            target = staging / Path(*PurePosixPath(relative).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(manifest['base']) / Path(*PurePosixPath(relative).parts), target)

    def _stage_zip(self, source, staging):
        with zipfile.ZipFile(source) as archive:
            members = [m for m in archive.infolist() if not m.is_dir()]
            if len(members) > MAX_ZIP_MEMBERS:
                raise PackError('ZIP 内文件过多')
            if sum(m.file_size for m in members) > MAX_ZIP_BYTES:
                raise PackError('ZIP 解压后过大')
            manifests = [m.filename for m in members if PurePosixPath(m.filename).name == 'manifest.json']
            if len(manifests) != 1 or len(PurePosixPath(manifests[0]).parts) > 2:
                raise PackError('ZIP 需要恰好一个位于根目录（或单层文件夹）的 manifest.json')
            prefix = PurePosixPath(manifests[0]).parent
            staging.mkdir(parents=True)
            for member in members:
                path = PurePosixPath(member.filename)
                if path.is_absolute() or '..' in path.parts or '\\' in member.filename or ':' in member.filename:
                    raise PackError(f'ZIP 中有不安全的路径：{member.filename}')
                if prefix.parts and path.parts[:len(prefix.parts)] != prefix.parts:
                    continue
                inner = PurePosixPath(*path.parts[len(prefix.parts):])
                if inner.name != 'manifest.json' and inner.suffix.lower() != '.png':
                    continue  # Scripts, executables and other files are never extracted.
                if member.file_size > MAX_PNG_BYTES:
                    raise PackError(f'文件过大：{member.filename}')
                target = (staging / Path(*inner.parts)).resolve()
                if not target.is_relative_to(staging.resolve()):
                    raise PackError(f'ZIP 中有不安全的路径：{member.filename}')
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as src, open(target, 'wb') as dst:
                    shutil.copyfileobj(src, dst)
        read_manifest(staging, self.builtin)

    def install(self, source):
        """Validate in staging, then swap in. Returns the manifest; raises PackError."""
        source = Path(source)
        if source.is_file() and source.name.lower() == 'manifest.json':
            source = source.parent
        self.root.mkdir(parents=True, exist_ok=True)
        staging = self.root / f'.staging-{os.getpid()}-{time.monotonic_ns()}'
        try:
            if source.is_dir():
                self._stage_folder(source, staging)
            elif source.is_file() and source.suffix.lower() == '.zip':
                try:
                    self._stage_zip(source, staging)
                except zipfile.BadZipFile:
                    raise PackError('ZIP 文件已损坏') from None
            else:
                raise PackError('请选择动作包的 manifest.json 或 .zip 文件')
            manifest = read_manifest(staging, self.builtin)
            target = self.root / manifest['id']
            if target.exists():
                previous = self.previous_root / manifest['id']
                if previous.exists():
                    shutil.rmtree(previous)
                previous.parent.mkdir(parents=True, exist_ok=True)
                os.replace(target, previous)
            os.replace(staging, target)
            return read_manifest(target, self.builtin)
        except OSError as error:
            raise PackError(f'复制动作包失败：{error}') from None
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)

    def remove(self, pack_id):
        """Move to ``.previous`` instead of deleting, so removal can be undone."""
        if not ID_PATTERN.match(pack_id):
            return False
        target = self.root / pack_id
        if not target.is_dir():
            return False
        previous = self.previous_root / pack_id
        if previous.exists():
            shutil.rmtree(previous)
        previous.parent.mkdir(parents=True, exist_ok=True)
        os.replace(target, previous)
        return True

    def restore_previous(self, pack_id):
        if not ID_PATTERN.match(pack_id):
            return False
        previous = self.previous_root / pack_id
        if not previous.is_dir():
            return False
        read_manifest(previous, self.builtin)
        target = self.root / pack_id
        swap = self.root / f'.swap-{pack_id}'
        if target.exists():
            os.replace(target, swap)
        os.replace(previous, target)
        if swap.exists():
            os.replace(swap, previous)
        return True


def export_template(target_dir, assets_root):
    """Create a valid, editable starter action-pack folder for creators."""
    target = Path(target_dir)
    frames = target / 'frames'
    frames.mkdir(parents=True, exist_ok=True)
    src_a = Path(assets_root) / 'idle/idle_01.png'
    src_b = Path(assets_root) / 'wave/wave_02.png'
    if not src_b.is_file():
        src_b = Path(assets_root) / 'happy/happy_03.png'
    shutil.copy2(src_a, frames / 'sample_01.png')
    shutil.copy2(src_b, frames / 'sample_02.png')
    manifest = {
        'format': PACK_FORMAT,
        'id': 'my-custom-pack',
        'name': '我的自制动作包',
        'version': '1.0.0',
        'character': CHARACTER_ID,
        'description': '示例动作包模板：替换 frames/ 下的 512x512 PNG 即可导入。',
        'actions': {
            'customGreet': {
                'frames': ['frames/sample_01.png', 'frames/sample_02.png'],
                'duration_ms': 220,
                'loop': False,
                'next': 'idle',
                'role': 'random',
                'weight': 2,
                'label': '自定义招手',
                'note': '示例变体：可在动作图鉴查看，也会参与随机小动作。',
            }
        },
    }
    (target / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (target / 'README.txt').write_text(
        'PixelPet 动作包模板说明\n\n'
        '1. 所有帧必须是 512x512 透明底 PNG，路径不能离开本目录。\n'
        '2. role 可选：notice（靠近注视）、focus_sit（专注陪坐）、random（随机变体）。\n'
        '3. 改完后把整个文件夹打成 .zip，或直接选择本目录里的 manifest.json 导入。\n',
        encoding='utf-8-sig')
    read_manifest(target, builtin_actions=('idle',))
    return target

