"""Read a still backdrop from an OurTaikoPlay OTAN v1 stage supplied by the admin.

Only the first frame of the named layers is needed. There is no Unity runtime,
animation cache, filesystem extraction or attempt to load scripts in the pack.
"""

from __future__ import annotations

import math
import struct
import zlib
from io import BytesIO

import numpy as np
from PIL import Image, ImageChops


class Reader:
    def __init__(self, data):
        self.data = memoryview(data)
        self.pos = 0

    def read(self, size):
        self.pos += size
        if self.pos > len(self.data):
            raise ValueError("truncated OTAN")
        return self.data[self.pos - size : self.pos]

    def unpack(self, fmt):
        fmt = "<" + fmt
        return struct.unpack(fmt, self.read(struct.calcsize(fmt)))

    def name(self):
        return bytes(self.read(self.unpack("H")[0])).decode()

    def array(self, dtype, count):
        return np.frombuffer(self.read(count * 2), dtype=dtype)


def _mesh(canvas, texture, uv, points, triangles, blend, color, budget):
    """Rasterise the visible triangles of one tinted part in screen space."""
    width, height = canvas.size
    x0, y0 = np.maximum(0, np.floor(points.min(axis=0))).astype(int)
    x1, y1 = np.minimum(canvas.size, np.ceil(points.max(axis=0))).astype(int)
    if x1 <= x0 or y1 <= y0:
        return
    pixels = np.zeros((y1 - y0, x1 - x0, 4), dtype=np.uint8)
    for indexes in triangles:
        a, b, c = points[indexes]
        ab, ac = b - a, c - a
        det = ab[0] * ac[1] - ab[1] * ac[0]
        if abs(det) < 0.01:
            continue
        left = max(0, math.floor(min(a[0], b[0], c[0])))
        right = min(width, math.ceil(max(a[0], b[0], c[0])))
        top = max(0, math.floor(min(a[1], b[1], c[1])))
        bottom = min(height, math.ceil(max(a[1], b[1], c[1])))
        if right <= left or bottom <= top:
            continue
        budget.charge((right - left) * (bottom - top))
        u, v, w = uv[indexes]
        dx = np.arange(left, right) + 0.5 - a[0]
        for row in range(top, bottom, 64):
            end = min(bottom, row + 64)
            dy = np.arange(row, end)[:, None] + 0.5 - a[1]
            s = (dx * ac[1] - dy * ac[0]) / det
            t = (dy * ab[0] - dx * ab[1]) / det
            mask = (s >= -1e-6) & (t >= -1e-6) & (s + t <= 1.000001)
            coords = u + s[mask, None] * (v - u) + t[mask, None] * (w - u)
            x, y = np.minimum(
                coords.astype(int), (texture.shape[1] - 1, texture.shape[0] - 1)
            ).T
            pixels[row - y0 : end - y0, left - x0 : right - x0][mask] = texture[y, x]
    tile = Image.fromarray(pixels)
    if color != (255, 255, 255, 255):
        tile = ImageChops.multiply(tile, Image.new("RGBA", tile.size, color))
    if blend:
        background = canvas.crop((x0, y0, x1, y1))
        mix = (None, ImageChops.add, ImageChops.multiply, ImageChops.screen)[blend]
        canvas.paste(mix(background, tile), (x0, y0), tile)
    else:
        canvas.alpha_composite(tile, (x0, y0))


class Budget:
    # Bound work independently of the compressed file size.
    def __init__(self):
        self.remaining = 32_000_000

    def charge(self, amount):
        self.remaining -= amount
        if self.remaining < 0:
            raise ValueError("OTAN layer budget")


def backdrop(data, size, prefixes=("normal", "top")):
    src = Reader(data)
    magic, version, flags = src.unpack("4sHH")
    if magic != b"OTAN" or version != 1:
        raise ValueError("OTAN v1 required")
    chunks = {}
    for _ in range(128):
        if src.pos == len(data):
            break
        tag, length = src.unpack("4sI")
        chunks.setdefault(tag, []).append(src.read(length))
    info = Reader(chunks[b"INFO"][0])
    left, bottom, right, top, unit, count, clips = info.unpack("5fHH")
    if not (
        0 < count <= 4096
        and 0 < clips == len(chunks[b"CLIP"]) <= 64
        and 0 < unit <= 1024
        and 0.01 <= right - left <= 1e6
        and 0.01 <= top - bottom <= 1e6
    ):
        raise ValueError("invalid OTAN view")
    scale = min(size[0] / (right - left), size[1] / (top - bottom))
    origin = (
        size[0] / 2 - (left + right) * scale / 2,
        size[1] / 2 + (top + bottom) * scale / 2,
    )
    with Image.open(BytesIO(chunks[b"TEXR"][0]), formats=["PNG"]) as png:
        if png.width * png.height > 4096**2:
            raise ValueError("OTAN texture too large")
        # The final band is only 960 px wide. Bound the premultiplied copy
        # and NumPy view even when the source uses a large texture atlas.
        png.thumbnail((2048, 2048), Image.Resampling.BOX)
        rgba = png.convert("RGBA")
    if flags & 1:
        rgba = Image.frombytes("RGBa", rgba.size, rgba.tobytes()).convert("RGBA")
    texture = np.asarray(rgba)
    # Raw DEFLATE. Stop inflating each clip after a bounded prefix since the
    # remaining frames (and their inter-frame deltas) are never displayed.
    parts = []
    table = Reader(zlib.decompressobj(-15).decompress(chunks[b"PART"][0], 4 << 20))
    for _ in range(count):
        table.name()
        blend, vertices, indices = table.unpack("BHH")
        if not 3 <= vertices <= 8192 or indices % 3 or blend > 3:
            raise ValueError("invalid OTAN mesh")
        uv = table.array("<u2", vertices * 2).reshape(-1, 2) / 65535 * rgba.size
        triangles = table.array("<u2", indices).reshape(-1, 3)
        if indices and triangles.max() >= vertices:
            raise ValueError("invalid OTAN vertex")
        parts.append((uv, triangles, blend))
    canvas = Image.new("RGBA", size)
    budget = Budget()
    for payload in chunks[b"CLIP"]:
        buf = zlib.decompressobj(-15).decompress(payload, 1 << 20)
        budget.charge(len(buf))
        clip = Reader(buf)
        name = clip.name()
        if name.split("_", 1)[0] not in prefixes:
            continue
        _, _, frames, _, draws = clip.unpack("fBIIH")
        if not frames or draws > 4096:
            raise ValueError("invalid OTAN frame")
        for _ in range(draws):
            index, delta, *color = clip.unpack("HB4B")
            if index >= count or delta & 1:
                raise ValueError("invalid OTAN part")
            uv, triangles, blend = parts[index]
            raw = clip.array("<i2", len(uv) * 2).reshape(-1, 2)
            if color[3]:
                budget.charge(len(triangles) * 512)
                points = raw * (unit * scale, -unit * scale) + origin
                _mesh(
                    canvas, texture, uv, points, triangles, blend, tuple(color), budget
                )
    if not canvas.getbbox():
        raise ValueError("no visible OTAN layers")
    return canvas
