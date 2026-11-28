"""Slice, chroma-key, despill and pixel-align v0.13.0 sprite sheets using stdlib + GDI+."""
from collections import deque
from pathlib import Path
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.native_api import Imaging

BRAIN = Path(r'C:\Users\34420\.gemini\antigravity\brain\d30e9c89-07e3-4267-ba1c-759ddf728a6b')

SOURCES = {
    'focusSit': (BRAIN / 'focussit_v13_fixed_1795441072944.jpg', 420, 493),
    'notice': (BRAIN / 'notice_v13_attempt2_1795441071129.jpg', 468, 493),
    'drinkTea': (BRAIN / 'drinktea_v13_fixed_1795441068667.jpg', 468, 493),
    'wave': (BRAIN / 'wave_v13_attempt3_1795441093938.jpg', 468, 493),
}


def write_png(path, w, h, rgba_rows):
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    raw = b''.join(b'\x00' + row for row in rgba_rows)
    ihdr = struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)
    Path(path).write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))


def bgra_to_rgba_grid(w, h, data):
    # GDI+ 0xE200B is premultiplied BGRA (opaque for JPEG).
    grid = []
    for y in range(h):
        off = y * w * 4
        row = [[data[off + x * 4 + 2], data[off + x * 4 + 1], data[off + x * 4], data[off + x * 4 + 3]] for x in range(w)]
        grid.append(row)
    return grid


def is_magenta(r, g, b, strict=False):
    if strict:
        return r > 155 and b > 155 and g < 115 and (min(r, b) - g) > 65
    return r > 115 and b > 115 and g < 145 and ((r + b) / 2 - g) > 45 and abs(r - b) < 90


def clean_cell(grid):
    h, w = len(grid), len(grid[0])
    visited = [[False] * w for _ in range(h)]
    q = deque()
    for x in range(w):
        for y in (0, h - 1):
            if is_magenta(*grid[y][x][:3]):
                visited[y][x] = True
                q.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            if not visited[y][x] and is_magenta(*grid[y][x][:3]):
                visited[y][x] = True
                q.append((x, y))
    while q:
        x, y = q.popleft()
        grid[y][x] = [0, 0, 0, 0]
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < w and 0 <= ny < h and not visited[ny][nx]:
                if is_magenta(*grid[ny][nx][:3]):
                    visited[ny][nx] = True
                    q.append((nx, ny))
    for y in range(h):
        for x in range(w):
            r, g, b, a = grid[y][x]
            if a and is_magenta(r, g, b, strict=True):
                grid[y][x] = [0, 0, 0, 0]
    for _ in range(2):
        to_clear, to_despill = [], []
        for y in range(h):
            for x in range(w):
                r, g, b, a = grid[y][x]
                if not a:
                    continue
                near_bg = any(
                    0 <= x + dx < w and 0 <= y + dy < h and grid[y + dy][x + dx][3] == 0
                    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1))
                )
                if not near_bg:
                    continue
                excess = min(r, b) - g
                if excess > 22 and (r + b) > 150:
                    to_clear.append((x, y))
                elif excess > 14:
                    v = max(0, min(255, int(g)))
                    to_despill.append((x, y, [v, v, v, 255]))
        for x, y in to_clear:
            grid[y][x] = [0, 0, 0, 0]
        for x, y, val in to_despill:
            grid[y][x] = val
    # Final global dark-purple outline despill (character has zero purple pixels).
    for y in range(h):
        for x in range(w):
            r, g, b, a = grid[y][x]
            if a and min(r, b) - g > 20 and g < 95 and abs(r - b) < 70:
                grid[y][x] = [g, g, g, 255]
    return grid


def normalize_frame(grid, target_h, foot_y):
    h, w = len(grid), len(grid[0])
    minx, miny, maxx, maxy = w, h, -1, -1
    for y in range(h):
        for x in range(w):
            if grid[y][x][3] > 0:
                if x < minx: minx = x
                if x > maxx: maxx = x
                if y < miny: miny = y
                if y > maxy: maxy = y
    if maxx < 0:
        raise ValueError('Empty frame after chroma-key')
    cw, ch = maxx - minx + 1, maxy - miny + 1
    scale = target_h / ch
    nw, nh = max(1, round(cw * scale)), target_h
    if nw > 480:
        scale = 480 / cw
        nw, nh = 480, max(1, round(ch * scale))
    ox = (512 - nw) // 2
    oy = max(4, foot_y - nh)
    rows = [bytearray(512 * 4) for _ in range(512)]
    for dy in range(nh):
        sy = miny + min(ch - 1, int((dy + 0.5) * ch / nh))
        dst = rows[oy + dy]
        for dx in range(nw):
            sx = minx + min(cw - 1, int((dx + 0.5) * cw / nw))
            px = grid[sy][sx]
            if px[3]:
                o = (ox + dx) * 4
                dst[o:o + 4] = bytes(px)
    return rows


def main():
    imaging = Imaging()
    sheets_dir = ROOT / 'assets/sheets'
    sheets_dir.mkdir(parents=True, exist_ok=True)
    try:
        for action, (src_path, target_h, foot_y) in SOURCES.items():
            sw, sh, data = imaging.decode(src_path)
            full = bgra_to_rgba_grid(sw, sh, data)
            write_png(sheets_dir / f'{action}-v13.png', sw, sh,
                      [bytes(c for px in row for c in px) for row in full])
            hw, hh = sw // 2, sh // 2
            quads = [
                [row[:hw] for row in full[:hh]],
                [row[hw:] for row in full[:hh]],
                [row[:hw] for row in full[hh:]],
                [row[hw:] for row in full[hh:]],
            ]
            out_dir = ROOT / 'assets' / action
            out_dir.mkdir(parents=True, exist_ok=True)
            for idx, quad in enumerate(quads, 1):
                cleaned = clean_cell(quad)
                rows = normalize_frame(cleaned, target_h, foot_y)
                write_png(out_dir / f'{action}_{idx:02d}.png', 512, 512, rows)
            print(f'Imported {action}: 4 clean 512x512 RGBA PNGs -> {out_dir}')
    finally:
        imaging.close()


if __name__ == '__main__':
    main()
