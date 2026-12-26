"""Manual GitHub release check and local private data ZIP backup."""
import json
from pathlib import Path
import re
import time
import urllib.request
import zipfile

REPOSITORY = "REDEMPTION029/PixelPet"
RELEASES_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPOSITORY}/releases"
PRIVATE_FILES = ("config.json", "session.json", "notes.json", "focus_stats.json")


def parse_version(text: str):
    match = re.match(r"^v?(\d+)\.(\d+)(?:\.(\d+))?$", (text or "").strip())
    if not match:
        return None
    return tuple(int(part or 0) for part in match.groups())


def compare(local: str, remote: str):
    a, b = parse_version(local), parse_version(remote)
    if a is None or b is None:
        return None
    return (a > b) - (a < b)


def fetch_latest(timeout: int = 8, opener=urllib.request.urlopen) -> dict:
    request = urllib.request.Request(
        RELEASES_API,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "PixelPet-update-check"},
    )
    with opener(request, timeout=timeout) as response:
        raw = json.loads(response.read(1024 * 1024).decode("utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("tag_name"), str):
        raise ValueError("发布信息格式无法识别")
    url = raw.get("html_url")
    if not isinstance(url, str) or not url.startswith(f"https://github.com/{REPOSITORY}/"):
        url = RELEASES_PAGE
    notes = raw.get("body") if isinstance(raw.get("body"), str) else ""
    return {
        "version": raw["tag_name"],
        "name": str(raw.get("name") or raw["tag_name"])[:80],
        "notes": notes[:600],
        "url": url,
    }


def describe_short(local: str, result) -> str:
    if isinstance(result, Exception) or result is None:
        return f"检查失败：无法连接 GitHub（离线可正常使用）"
    state = compare(local, result["version"])
    if state == -1:
        return f"发现新版本 {result['version']}（当前 v{local}），可打开发布页下载"
    if state == 0:
        return f"已是最新版本 v{local}"
    if state == 1:
        return f"当前 v{local} 高于最新公开版 {result['version']}"
    return f"远端版本：{result['version']}"


def backup_private_data(data_dir: Path, wall: float | None = None) -> tuple[Path, int]:
    root = Path(data_dir)
    target_dir = root / "backups"
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() if wall is None else wall))
    target = target_dir / f"pixelpet-backup-{stamp}.zip"
    count = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in PRIVATE_FILES:
            path = root / name
            if path.is_file():
                archive.write(path, name)
                count += 1
    return target, count
