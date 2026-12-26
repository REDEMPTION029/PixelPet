"""Package clean PixelPet Windows x64 release ZIP, source ZIP, and SHA256SUMS."""
import hashlib
import importlib.metadata
from pathlib import Path
import shutil
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.version import VERSION

EXE_NAME = f"PixelPet-v{VERSION}.exe"

SOURCE_ROOTS = (
    "pet.py",
    ".gitignore",
    "启动桌宠.bat",
    "requirements.txt",
    "requirements-build.txt",
    "src",
    "assets",
    "scripts/build_exe.py",
    "scripts/package_release.py",
    "scripts/version_info.txt",
    "scripts/test_core.py",
    "scripts/test_ui.py",
    "scripts/test_app.py",
    ".github",
)


def collect_source_files() -> list[Path]:
    files = []
    for entry in SOURCE_ROOTS:
        path = ROOT / entry
        if not path.exists():
            continue
        candidates = path.rglob("*") if path.is_dir() else [path]
        for file in candidates:
            rel = file.relative_to(ROOT)
            if not file.is_file() or "__pycache__" in rel.parts or file.suffix in (".pyc", ".md"):
                continue
            if "sheets" in rel.parts or "candidates" in rel.parts:
                continue
            if any(p in ("runtime", "backups", ".git", "build", "release", "docs") for p in rel.parts):
                continue
            files.append(rel)
    return sorted(files)


def main():
    release = ROOT / "release"
    release.mkdir(parents=True, exist_ok=True)
    exe = release / EXE_NAME
    assert exe.is_file(), f"Build executable first: {exe}"

    files = collect_source_files()
    source_zip = release / f"PixelPet-v{VERSION}-source.zip"
    with zipfile.ZipFile(source_zip, "w", zipfile.ZIP_DEFLATED) as archive:
        for rel in files:
            archive.write(ROOT / rel, rel.as_posix())

    licenses = release / "licenses"
    licenses.mkdir(exist_ok=True)
    py_lic = Path(sys.base_prefix) / "LICENSE.txt"
    if py_lic.is_file():
        shutil.copy2(py_lic, licenses / "Python-LICENSE.txt")
    dist = importlib.metadata.distribution("pyinstaller")
    copyright_file = next(p for p in dist.files if str(p).endswith("licenses/COPYING.txt"))
    shutil.copy2(dist.locate_file(copyright_file), licenses / "PyInstaller-COPYING.txt")

    readme = release / "README.txt"
    readme.write_text(
        f"PixelPet v{VERSION} · Windows x64\n\n"
        f"双击 {EXE_NAME} 即可运行，无需安装 Python。\n\n"
        "【基础操作】\n"
        "- 拖动：自由移动，拖至屏幕左右边缘可贴边探头，拖至应用窗口顶边可栖息。\n"
        "- 单击：点击头部/身体触发动作与气泡；贴边状态下点击直接展开待办清单。\n"
        "- 双击：开心互动。\n"
        "- 中键：唤出/收起悬浮快捷胶囊（专注 / 待办 / 热茶 / 面板）。\n"
        "- 右键：精简快捷菜单；Ctrl + 滚轮缩放；Ctrl + Alt + P 老板键一键隐身。\n\n"
        "【绿色便携模式】\n"
        "- 默认数据目录：%LOCALAPPDATA%\\PixelPet\n"
        "- 便携模式：在 exe 同级目录新建一个 data 文件夹（或空文件 portable.txt），\n"
        "  或使用命令行参数 --portable 启动，配置/待办/专注统计将全部随文件夹带走。\n\n"
        "源码与发布页：https://github.com/REDEMPTION029/PixelPet\n"
        "随包附带 Python 与 PyInstaller 许可文本；当前 exe 尚未代码签名。\n",
        encoding="utf-8-sig",
    )

    runtime_zip = release / f"PixelPet-v{VERSION}-windows-x64.zip"
    with zipfile.ZipFile(runtime_zip, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in [exe, readme, *sorted(licenses.iterdir())]:
            archive.write(file, file.relative_to(release).as_posix())

    notes = (
        f"# PixelPet v{VERSION}\n\n"
        "全面架构重构与现代 UI 重塑版本，聚焦**轻量、质感、简洁、无冗余、绿色可移植**。\n\n"
        "### 内核与架构重构\n"
        "- **清晰分层**：将旧版 1,600+ 行单文件主控重构为 `platform/`、`core/`、`ui/`、`app.py` 清晰四层架构，统一 Win32/GDI+/DWM 绑定与原子 JSON 存储。\n"
        "- **极致轻量渲染**：动画资源改为按需懒加载 + 原生 GDI+ 最近邻硬件缩放与有界 LRU 表面缓存（16 MiB 上限），启动更快、常驻内存大幅降低。\n"
        "- **绿色便携模式**：新增便携目录自动识别（同级 `data/`、`portable.txt` 或 `--portable` 启动参数），配置、待办与统计可随身携带。\n"
        "- **关键问题修复**：修复老板键未同步隐藏子面板、置顶切换未同步浮层 Z-order、保存设置重复写盘与气泡覆盖等问题。\n\n"
        "### 全新现代 UI 体系（支持浅色 / 深色主题）\n"
        "- **统一设计语言**：建立单一 Design Token 系统（「晨纸松青」浅色 / 「暮砚松雾」深色），全矢量 GDI+ 图标、等宽计时数字与 4/8px 留白韵律。\n"
        "- **现代单窗控制中心**：将原先碎片化的 9 个传统 Win32 灰窗彻底收拢为 1 个 DWM 圆角自绘控制中心（`待办` / `专注` / `设置` / `数据`），支持原生中文输入法、即时生效 Toggle 开关、分段选择器与近 7 天专注可视化柱状图。\n"
        "- **统一浮层三件套 & 极简菜单**：专注倒计时卡片（含进度条与悬停按钮）、对话气泡与中键快捷胶囊全面换肤统一；右键菜单从 50+ 项精简为高频直达入口。\n"
    )
    (release / "RELEASE_NOTES.md").write_text(notes, encoding="utf-8")

    hashes = [
        f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}"
        for f in (exe, runtime_zip, source_zip)
    ]
    (release / "SHA256SUMS.txt").write_text("\n".join(hashes) + "\n", encoding="ascii")

    for zf in (source_zip, runtime_zip):
        with zipfile.ZipFile(zf) as archive:
            assert archive.testzip() is None

    print(f"Packaged {len(files)} clean source files.")
    print(f"Source ZIP : {source_zip.stat().st_size:,} bytes")
    print(f"Windows ZIP: {runtime_zip.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
