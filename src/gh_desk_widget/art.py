"""Smooth shapes and icons. Tk's own shapes have jagged edges, so Pillow draws these."""

from __future__ import annotations

import math

from PIL import Image, ImageDraw

SMOOTH = 4  # drawn this many times larger, then scaled down


def _canvas(width: int, height: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("L", (width * SMOOTH, height * SMOOTH), 0)
    return image, ImageDraw.Draw(image)


def _finish(mask: Image.Image, color: str) -> Image.Image:
    size = (mask.width // SMOOTH, mask.height // SMOOTH)
    image = Image.new("RGBA", size, color)
    image.putalpha(mask.resize(size, Image.Resampling.LANCZOS))
    return image


def rounded(width: int, height: int, radius: int, color: str) -> Image.Image:
    mask, draw = _canvas(width, height)
    draw.rounded_rectangle((0, 0, mask.width - 1, mask.height - 1), radius * SMOOTH, fill=255)
    return _finish(mask, color)


def dot(size: int, color: str) -> Image.Image:
    return rounded(size, size, size // 2 + 1, color)


def commit(size: int, color: str) -> Image.Image:
    """A ring on a line, the usual sign for a commit."""
    mask, draw = _canvas(size, size)
    side = mask.width
    draw.rounded_rectangle((0, side * 0.44, side - 1, side * 0.56), side * 0.06, fill=255)
    draw.ellipse((side * 0.22, side * 0.22, side * 0.78, side * 0.78), fill=255)
    draw.ellipse((side * 0.35, side * 0.35, side * 0.65, side * 0.65), fill=0)
    return _finish(mask, color)


def refresh(size: int, color: str) -> Image.Image:
    """Most of a circle, with an arrowhead on its open end."""
    mask, draw = _canvas(size, size)
    side = mask.width
    middle, radius, half = side / 2, side * 0.34, side * 0.045
    points = [(middle + radius * math.cos(a), middle + radius * math.sin(a))
              for a in (math.radians(degrees) for degrees in range(30, 316, 5))]
    draw.line(points, fill=255, width=round(half * 2), joint="curve")
    for x, y in (points[0], points[-1]):
        draw.ellipse((x - half, y - half, x + half, y + half), fill=255)
    x, y = points[-1]
    draw.polygon([(x + side * 0.13, y - side * 0.17), (x + side * 0.13, y + side * 0.13), (x - side * 0.17, y + side * 0.13)],
                 fill=255)
    return _finish(mask, color)
