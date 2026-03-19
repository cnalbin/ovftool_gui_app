#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成 app_icon.ico —— ESXi 服务器风格多分辨率图标
包含 16 / 32 / 48 / 256 px 四种尺寸，纯标准库实现，无需 Pillow。
"""

import struct
import zlib
from pathlib import Path


# ── 颜色常量（RGBA tuple）──────────────────────────────────────────
C_BDR   = (20, 150, 207, 255)   # VMware 蓝  #1496CF
C_BDR2  = (14, 105, 152, 255)   # 次级蓝边
C_INN   = (15,  30,  46, 255)   # 内部背景
C_RCK   = (22,  52,  80, 255)   # 机架主体
C_RHL   = (34,  78, 114, 255)   # 机架高亮
C_SLT   = (13,  36,  58, 255)   # 驱动器槽
C_LED_A = (20, 150, 207, 255)   # 在线 LED
C_LED_G = (16, 185,  90, 220)   # 在线 LED2（绿，用于大尺寸第二灯）
C_LED_D = (14,  72, 108, 255)   # 离线 LED
C_GLOW  = (20, 150, 207,  60)   # LED 光晕（半透明）
C_STRIP = (20, 120, 175, 200)   # 左侧竖条


def _lerp(a: int, b: int, t: float) -> int:
    return int(a + (b - a) * t)


def _lerp_c(c1, c2, t):
    return tuple(_lerp(c1[i], c2[i], t) for i in range(4))


def _box(px, W, H, x0, y0, x1, y1, c):
    for y in range(max(0, y0), min(H, y1)):
        for x in range(max(0, x0), min(W, x1)):
            px[y][x] = c


def _blend(base, over):
    """Porter-Duff alpha 合成（over 叠加 base）"""
    a = over[3] / 255.0
    return (
        int(base[0] * (1 - a) + over[0] * a),
        int(base[1] * (1 - a) + over[1] * a),
        int(base[2] * (1 - a) + over[2] * a),
        min(255, base[3] + over[3]),
    )


def _make_png(pixels, W, H) -> bytes:
    def chunk(tag, data):
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', crc)

    raw = b''.join(
        b'\x00' + b''.join(bytes(px) for px in row)
        for row in pixels
    )
    return (
        b'\x89PNG\r\n\x1a\n'
        + chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 6, 0, 0, 0))
        + chunk(b'IDAT', zlib.compress(raw, 9))
        + chunk(b'IEND', b'')
    )


# ── 各尺寸绘制参数 ─────────────────────────────────────────────────
_PARAMS = {
    16:  dict(bdr=1, stripe=1, racks=2, pad_x=2, rack_h=3,  gap=1, slots=0, led_w=2),
    32:  dict(bdr=1, stripe=2, racks=3, pad_x=3, rack_h=5,  gap=2, slots=2, led_w=3),
    48:  dict(bdr=1, stripe=3, racks=3, pad_x=4, rack_h=8,  gap=3, slots=3, led_w=5),
    256: dict(bdr=4, stripe=8, racks=4, pad_x=18, rack_h=38, gap=10, slots=5, led_w=16),
}


def _draw(size: int) -> bytes:
    W = H = size
    p = _PARAMS[size]
    bdr, stripe = p['bdr'], p['stripe']
    n_racks, pad_x, rack_h, gap = p['racks'], p['pad_x'], p['rack_h'], p['gap']
    slots, led_w = p['slots'], p['led_w']

    # ── 渐变背景 ──────────────────────────────────────────────────
    top = (11, 20, 32, 255)
    bot = (17, 42, 64, 255)
    px = [[_lerp_c(top, bot, y / (H - 1)) for _ in range(W)] for y in range(H)]

    # ── 外边框（多层，营造发光感）──────────────────────────────────
    if size >= 48:
        # 最外层光晕
        for i in range(W):
            px[0][i] = _blend(px[0][i], C_GLOW)
            px[H-1][i] = _blend(px[H-1][i], C_GLOW)
        for j in range(H):
            px[j][0] = _blend(px[j][0], C_GLOW)
            px[j][W-1] = _blend(px[j][W-1], C_GLOW)

    # 实线边框
    for i in range(bdr):
        for x in range(W):
            px[i][x] = C_BDR
            px[H-1-i][x] = C_BDR
        for y in range(H):
            px[y][i] = C_BDR
            px[y][W-1-i] = C_BDR

    # 顶部亮度提升线
    top_line_h = max(1, size // 40)
    _box(px, W, H, bdr, bdr, W - bdr, bdr + top_line_h, (26, 115, 168, 210))

    # ── 左侧蓝色竖条 ───────────────────────────────────────────────
    _box(px, W, H, bdr, bdr, bdr + stripe, H - bdr, C_STRIP)

    # ── 计算机架区域 ───────────────────────────────────────────────
    x0_rack = pad_x + bdr + stripe
    x1_rack = W - pad_x - bdr
    total_h = n_racks * rack_h + (n_racks - 1) * gap
    y_start = (H - total_h) // 2

    for i in range(n_racks):
        ry0 = y_start + i * (rack_h + gap)
        ry1 = ry0 + rack_h
        # 机架主体
        _box(px, W, H, x0_rack, ry0, x1_rack, ry1, C_RCK)
        # 顶部高亮
        _box(px, W, H, x0_rack, ry0, x1_rack, ry0 + max(1, rack_h // 4), C_RHL)
        # 底部阴影
        _box(px, W, H, x0_rack, ry1 - 1, x1_rack, ry1, (11, 32, 52, 255))

        if slots > 0:
            # 驱动器槽
            slot_area = x1_rack - led_w - 4 - x0_rack - 2
            slot_w = max(2, slot_area // (slots + 1) - 1)
            for s in range(slots):
                sx = x0_rack + 2 + s * (slot_w + 2)
                _box(px, W, H, sx, ry0 + 2, sx + slot_w, ry1 - 2, C_SLT)
                # 槽顶高亮
                _box(px, W, H, sx, ry0 + 2, sx + slot_w, ry0 + 3, (20, 55, 82, 255))

        # LED 指示灯
        led_x0 = x1_rack - led_w - 2
        led_x1 = x1_rack - 2
        led_y0 = ry0 + max(1, rack_h // 4)
        led_y1 = ry1 - max(1, rack_h // 4)
        led_c = C_LED_D if i == n_racks - 1 else C_LED_A

        if size >= 256 and i == 1:
            led_c = C_LED_G  # 第二个灯用绿色，点缀层次感

        _box(px, W, H, led_x0, led_y0, led_x1, led_y1, led_c)

        # LED 光晕（大尺寸）
        if size >= 48 and led_c != C_LED_D:
            glow = (led_c[0], led_c[1], led_c[2], 40)
            _box(px, W, H, led_x0 - 1, led_y0 - 1, led_x1 + 1, led_y1 + 1, glow)

    # ── 256px 专属：底部品牌条 ──────────────────────────────────────
    if size == 256:
        bar_y = H - bdr - 28
        _box(px, W, H, bdr, bar_y, W - bdr, H - bdr, (12, 28, 44, 255))
        _box(px, W, H, bdr, bar_y, W - bdr, bar_y + 2, C_BDR)
        # 三个装饰点
        dot_y = bar_y + 10
        for di, dc in enumerate([C_LED_A, C_LED_G, C_LED_D]):
            dx = bdr + 14 + di * 18
            _box(px, W, H, dx, dot_y, dx + 8, dot_y + 8, dc)

    return _make_png(px, W, H)


# ── 打包为 ICO ──────────────────────────────────────────────────────
def build_ico(sizes=(16, 32, 48, 256)) -> bytes:
    images = [_draw(s) for s in sizes]
    n = len(images)

    # 计算偏移（6 字节头 + n × 16 字节目录）
    offset = 6 + 16 * n
    dirs = b''
    for size, img in zip(sizes, images):
        w = h = 0 if size >= 256 else size
        dirs += struct.pack('<BBBBHHII', w, h, 0, 0, 1, 32, len(img), offset)
        offset += len(img)

    header = struct.pack('<HHH', 0, 1, n)
    return header + dirs + b''.join(images)


if __name__ == '__main__':
    out = Path(__file__).parent / 'app_icon.ico'
    data = build_ico()
    out.write_bytes(data)
    print(f'[OK] {out.name}  {len(data):,} bytes  (16/32/48/256 px)')
