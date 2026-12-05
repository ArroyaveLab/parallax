"""Rendering a page, or part of one, to PNG within the size an image can travel back to a reader.

A zoom is points to pixels, so a scan whose page is several times A4 (Jonsson 1996 p.2 is 2365 x 3421 pt, a 72 dpi
colour JPEG) comes out at 4730 x 6842 px and 34 MB at zoom 2, and the image never reaches the reader. The zoom is
therefore lowered until the longest side is at most MAX_SIDE_PX and the PNG at most MAX_PNG_BYTES. 2576 px is the
longest side Claude's vision keeps (2026 docs, high-resolution tier; anything larger is shrunk on arrival, so the cap
costs the reader nothing) and is under the 3000 px allowed once a request holds more than 20 images. The longest
ordinary page among 1265 reference PDFs is about 940 pt, 1880 px at the default zoom 2, so every ordinary page at zoom 2
renders as before; a whole letter page keeps its zoom up to 3.25, and a clip up to 429 pt long keeps zoom 6. 3.5 MB
of PNG is 4.7 MB in base64, under the 5 MB per image of the strictest platform.

Every pixel position a reader gives is in the image as rendered, so the zoom used, not the zoom asked, is what maps a
pixel back to the page (page x = clip x0 + pixel x / zoom used). A page view is fitted with its grid drawn
(figures.fit), so the plain and the ruled image of one page, zoom and clip share one zoom.
"""
from __future__ import annotations

import math

import pymupdf

MAX_SIDE_PX = 2576
MAX_PNG_BYTES = 3_500_000


def side_zoom(rect: pymupdf.Rect, zoom: float) -> float:
    return min(zoom, MAX_SIDE_PX / max(rect.width, rect.height))


def fitted(rect: pymupdf.Rect, zoom: float, draw) -> tuple[bytes, float]:
    """draw(z) -> PNG bytes at zoom z, lowered from zoom until it fits; the bytes and the zoom."""
    z = side_zoom(rect, zoom)
    while True:
        data = draw(z)
        if len(data) <= MAX_PNG_BYTES:
            return data, z
        # PNG size goes roughly with pixel count; the margin keeps this to one or two more renders
        z *= 0.95 * math.sqrt(MAX_PNG_BYTES / len(data))


def png(pg: pymupdf.Page, zoom: float, rect: pymupdf.Rect | None = None) -> tuple[bytes, float]:
    """The PNG of rect (the whole page when None) and the zoom it was rendered at."""
    return fitted(rect if rect is not None else pg.rect, zoom,
                  lambda z: pg.get_pixmap(matrix=pymupdf.Matrix(z, z), clip=rect).tobytes("png"))


def clip_rect(pg: pymupdf.Page, clip: list[float] | None) -> pymupdf.Rect | None:
    if not clip:
        return None
    w, h = pg.rect.width, pg.rect.height
    return pymupdf.Rect(clip[0] * w, clip[1] * h, clip[2] * w, clip[3] * h)
