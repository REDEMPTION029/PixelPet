"""Prepare a clean source upload and Windows release ZIP; no remote side effects."""
from pathlib import Path
import hashlib
import importlib.metadata
import json
import shutil
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.version import VERSION
EXE_NAME = f"PixelPet-v{VERSION}.exe"


def prepare_update(upload, files, release, snapshot_path):
    """Compare raw Git blob hashes; never modify or delete anything remotely."""
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    remote = snapshot['blobs']
    changed, added = [], []
    for relative in sorted(files):
        data = (upload / relative).read_bytes()
        blob = hashlib.sha1(b'blob ' + str(len(data)).encode('ascii') + b'\0' + data).hexdigest()
        name = relative.as_posix()
        if remote.get(name) != blob:
            (changed if name in remote else added).append(relative)
    delta = release / f'github-update-v{VERSION}'
    delta.mkdir(exist_ok=False)
    for relative in changed + added:
        target = delta / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(upload / relative, target)
    local = {p.as_posix() for p in files}
    remote_only = sorted(set(remote) - local)
    lines = [f'# v{VERSION} 网页上传文件清单', '',
             f'远端：{snapshot["repository"]} / {snapshot["branch"]} / `{snapshot["commit"]}`。',
             f'核对日期：{snapshot["checked"]}。本地对比不代表已经上传。', '',
             f'## 推荐：上传 github-update-v{VERSION} 文件夹内的内容', '',
             f'共 {len(changed)+len(added)} 个文件：{len(changed)} 个覆盖原路径，{len(added)} 个新增。',
             '保留目录结构，上传内层内容，不上传外层目录。', '']
    for title, group in (('覆盖原路径', changed), ('新增', added)):
        lines += ['## '+title, ''] + [f'- `{p.as_posix()}`' for p in group] + ['']
    lines += ['## 远端独有文件', '']
    lines += ([f'- `{name}`：本地完整包不包含，先人工核对；本工具未删除。' for name in remote_only]
              if remote_only else ['无。本轮无需为同步源码删除远端文件。'])
    lines += ['', '## 全量上传的备选分批', '', f'完整根目录：`github-upload-v{VERSION}/`。']
    for title, group in (('根目录和 src/scripts/docs', [p for p in files if p.parts[0] != 'assets']),
                         ('assets', [p for p in files if p.parts[0] == 'assets'])):
        lines.append(f'- {title}：{len(group)} 个文件；' + ('可一批上传。' if len(group)<=100 else '拆成每批不超过 100 个，并保持路径。'))
    lines += ['', '## Release 附件', '', *[f'- `{name}`' for name in (
        f'PixelPet-v{VERSION}-windows-x64.zip', EXE_NAME, f'PixelPet-v{VERSION}-source.zip', 'SHA256SUMS.txt')],
        '', 'Release 标签为 v'+VERSION+'；先提交源码到 main，再创建新标签并发布。',
        '正文粘贴 RELEASE_NOTES.md。不要把运行包、旧版本或缓存目录作为仓库源码上传。', '']
    manifest = release / f'UPLOAD_MANIFEST-v{VERSION}.md'
    manifest.write_text('\n'.join(lines), encoding='utf-8')
    print(f'Incremental upload: {len(changed)} changed + {len(added)} new; {len(remote_only)} remote-only, no deletions.')


def main():
    release = ROOT / "release"
    upload = release / f"github-upload-v{VERSION}"
    upload.mkdir(parents=True, exist_ok=False)
    roots = ["pet.py", ".gitignore", "启动桌宠.bat", "requirements.txt",
             "requirements-build.txt", "reference_original.png", "src", "assets", "scripts", "docs"]
    if (ROOT / ".github").exists():
        roots.append(".github")
    if (ROOT / "PixelPet_开发优化报告.html").exists():
        roots.append("PixelPet_开发优化报告.html")
    files = []
    for name in roots:
        path = ROOT / name
        if not path.exists():
            continue
        for file in (path.rglob("*") if path.is_dir() else [path]):
            relative = file.relative_to(ROOT)
            if not file.is_file() or "__pycache__" in relative.parts or file.suffix in (".pyc", ".md"):
                continue
            if "candidates" in relative.parts:
                continue
            if relative.as_posix() == "docs/cleanup_record.json":
                continue
            assert not any(p in ("runtime", "backups", ".git", "build", "release") for p in relative.parts)
            target = upload / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file, target)
            files.append(relative)
    assert all((upload / f).stat().st_size < 25 * 1024 * 1024 for f in files)
    source_zip = release / f"PixelPet-v{VERSION}-source.zip"
    with zipfile.ZipFile(source_zip, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in sorted(files):
            archive.write(upload / file, file.as_posix())
    licenses = release / "licenses"
    licenses.mkdir(exist_ok=True)
    shutil.copy2(Path(sys.base_prefix) / "LICENSE.txt", licenses / "Python-LICENSE.txt")
    dist = importlib.metadata.distribution("pyinstaller")
    copyright_file = next(p for p in dist.files if str(p).endswith("licenses/COPYING.txt"))
    shutil.copy2(dist.locate_file(copyright_file), licenses / "PyInstaller-COPYING.txt")
    readme = release / "README.txt"
    readme.write_text(
        f"PixelPet v{VERSION} · Windows x64\n\n"
        f"双击 {EXE_NAME}，无需安装 Python。\n"
        "人物图标同时出现在 Windows 任务栏和托盘。\n"
        "拖动移动；点击头/身体触发表情；双击开心动作。\n"
        "右键菜单：散步、睡觉/唤醒、缩放、置顶、退出。Ctrl+滚轮缩放。\n"
        "托盘单击显隐，右键菜单。\n\n"
        "配置与日志：%LOCALAPPDATA%\\PixelPet\n"
        "v0.15.0：精简合并设置面板为三页（移除独立高级选项窗口，合并闲聊频率与勿扰选项），升级待办清单（置顶/编辑/筛选/自动沉底/一键清理已完成/专注联动）。\n"
        "v0.14.2：工作台外链瘦身、PNG 无损压缩、弹出缓动/落地缓冲、快捷操作胶囊（中键）、设置层级与文案精简、CI 自动打包。\n"
        "v0.11.0：纯数据动作扩展包（导入/启用/回退/隔离）、随人物小便签与完成庆祝、本地专注回顾、\n"
        "鼠标靠近滞回反应、动作变体防重复、按显示器保存的边缘驻点、可控更新检查与私人数据备份。\n"
        "v0.10.0：场景预设、全屏/演示勿扰、每分钟自动动作预算、动作图鉴及动画验收工作台。\n"
        "右键菜单可临时开启演示勿扰；陪伴设置的场景页独立控制计时面板与提示音。\n"
        "托盘菜单顶部支持恢复交互、15 秒临时交互与安全模式。\n"
        "减少动态仍保留专注计时；自动事件过期不补播。\n"
        "右键按设置开始专注，或选择短时专注 5 分钟。设置可选专注及休息时长。\n"
        "专注期间关闭自动散步/闲聊/打盹，手动互动仍可用。\n"
        "拖到左右边缘松手可收起，点击探头恢复。面板闲置渐退，倒计时保持。\n"
        "八帧侧身步态已接入，动作细节仍可打磨。\n"
        "源码与计划：https://github.com/REDEMPTION029/PixelPet\n"
        "随包附带 Python 和 PyInstaller 的许可文本；当前 exe 尚未代码签名。\n",
        encoding="utf-8-sig")
    runtime_zip = release / f"PixelPet-v{VERSION}-windows-x64.zip"
    with zipfile.ZipFile(runtime_zip, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in [release / EXE_NAME, readme, *licenses.iterdir()]:
            archive.write(file, file.relative_to(release).as_posix())
    notes_path = ROOT / f"docs/更新记录-v{VERSION}.md"
    notes = notes_path.read_text(encoding="utf-8-sig") if notes_path.is_file() else (
        f"# v{VERSION}\n\n"
        "- **设置面板结构精简**：移除独立“高级选项”窗口，全部常用设置收拢至「常规 / 陪伴 / 专注」三页；合并「闲聊频率」与「勿扰时隐藏面板并静音」，每分钟预算随陪伴节奏自动联动。\n"
        "- **待办清单升级与专注联动**：支持最多 20 条本地待办，新增置顶、编辑、待办/全部/已完成筛选、自动沉底排序、双击切换完成与一键清理已完成；支持「专注此项」并在头顶倒计时浮层展示当前任务。\n"
    )
    (release / "RELEASE_NOTES.md").write_text(notes, encoding="utf-8")
    hashes = []
    for file in (release / EXE_NAME, runtime_zip, source_zip):
        hashes.append(f"{hashlib.sha256(file.read_bytes()).hexdigest()}  {file.name}")
    (release / "SHA256SUMS.txt").write_text("\n".join(hashes) + "\n", encoding="ascii")
    for file in (source_zip, runtime_zip):
        with zipfile.ZipFile(file) as archive:
            assert archive.testzip() is None
    if '--remote-tree' in sys.argv:
        snapshot_path = Path(sys.argv[sys.argv.index('--remote-tree')+1])
        prepare_update(upload, files, release, snapshot_path)
    print(f"Clean source: {len(files)} files; upload root/src/scripts/docs and assets in separate web batches if over 100.")
    print(f"Source ZIP: {source_zip.stat().st_size:,} bytes")
    print(f"Windows ZIP: {runtime_zip.stat().st_size:,} bytes")
    print("Verified ZIP integrity and SHA256; no remote upload performed.")


if __name__ == "__main__":
    main()
