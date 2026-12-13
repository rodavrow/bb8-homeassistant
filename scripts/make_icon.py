"""Generate the 256x256 brand icon: an original, generic rolling-droid glyph.

Standard library only. Deliberately not Star Wars artwork or BB-8's livery.
Run: python scripts/make_icon.py
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

SIZE = 256
OUT = Path(__file__).resolve().parents[1] / "custom_components" / "sphero_bb8_ble" / "brand" / "icon.png"

Pixel = tuple[int, int, int, int]


def blend(under: Pixel, over: Pixel, alpha: float) -> Pixel:
    a = max(0.0, min(1.0, alpha)) * over[3] / 255
    out_a = a + under[3] / 255 * (1 - a)
    if out_a == 0:
        return (0, 0, 0, 0)
    channels = [
        round((over[i] * a + under[i] * under[3] / 255 * (1 - a)) / out_a) for i in range(3)
    ]
    return (channels[0], channels[1], channels[2], round(out_a * 255))


def coverage(distance: float) -> float:
    """Anti-aliased edge: 1 inside, 0 outside, smooth over one pixel."""
    return max(0.0, min(1.0, 0.5 - distance))


def pixel(x: float, y: float) -> Pixel:
    colour: Pixel = (0, 0, 0, 0)
    # Body: a ball with soft shading.
    bx, by, br = 128.0, 160.0, 86.0
    d = math.hypot(x - bx, y - by)
    shade = 1 - 0.25 * max(0.0, (x - bx + y - by) / (2 * br))
    body = (round(236 * shade), round(242 * shade), round(250 * shade), 255)
    colour = blend(colour, body, coverage(d - br))
    # Panel rings on the ball.
    for cx, cy, r in ((128.0, 160.0, 46.0), (86.0, 126.0, 22.0), (172.0, 198.0, 22.0)):
        ring = abs(math.hypot(x - cx, y - cy) - r) - 4.0
        if d < br:
            colour = blend(colour, (30, 110, 220, 255), coverage(ring))
    # Head: a dome sitting on top of the ball.
    hx, hy, hr = 128.0, 70.0, 44.0
    dh = math.hypot(x - hx, (y - hy) * 1.15)
    if y <= hy + 18:
        colour = blend(colour, (225, 232, 245, 255), coverage(dh - hr))
        stripe = abs(y - (hy + 6)) - 4.0
        if dh < hr:
            colour = blend(colour, (30, 110, 220, 255), coverage(stripe))
    # Eye.
    colour = blend(colour, (20, 30, 50, 255), coverage(math.hypot(x - 140, y - 56) - 11))
    colour = blend(colour, (255, 255, 255, 255), coverage(math.hypot(x - 144, y - 52) - 3))
    return colour


def render() -> bytes:
    rows = bytearray()
    for y in range(SIZE):
        rows.append(0)
        for x in range(SIZE):
            rows.extend(pixel(x + 0.5, y + 0.5))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        + chunk(b"IEND", b"")
    )


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(render())
    print(f"Wrote {OUT}")
