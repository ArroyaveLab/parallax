"""Reading values off a figure: a pixel grid over the page image, and the digitising that turns pixels into values.

A reader marks two ticks of each axis and the points in pixels of one rendered image (one page, zoom and clip), and
the values follow by straight-line interpolation, or in log10 for a logarithmic axis. The reading uncertainty is the
pixel uncertainty carried through the slope, counted three times over (the point and the two ticks), so a reading
from a small figure or a coarse zoom gets the larger uncertainty it deserves. Five pixels is the default: read by eye
against the 50-pixel grid, the markers of Fig. 6 of La Roca et al., J. Alloys Compd. 688 (2016) 594, came within
0.011 J/K mol of the values its Table 1 prints (3 to 7 pixels at zoom 4 and 6). The calibration is kept on the row,
and the checker redoes the value from it (rows.digitised).
"""
from __future__ import annotations

import math

import pymupdf

from .rows import digitised

GRID_PX = 50


def grid_png(pdf, page: int, zoom: float, clip: list[float] | None) -> bytes:
    """The page image with a pixel ruler: a line every 50 pixels, numbered along the top and left edges, in the
    pixels of this very image (same zoom and clip), so a point can be given as [x, y]. The PDF is not changed."""
    with pymupdf.open(pdf) as doc:
        pg = doc[page - 1]
        w, h = pg.rect.width, pg.rect.height
        rect = pymupdf.Rect(clip[0] * w, clip[1] * h, clip[2] * w, clip[3] * h) if clip else pg.rect
        shape = pg.new_shape()
        size = 8 / zoom
        k = 0
        while rect.x0 + k * GRID_PX / zoom <= rect.x1:
            x = rect.x0 + k * GRID_PX / zoom
            shape.draw_line((x, rect.y0), (x, rect.y1))
            shape.insert_text((x + 1 / zoom, rect.y0 + size), str(k * GRID_PX), fontsize=size, color=(0.8, 0, 0))
            k += 1
        k = 1
        while rect.y0 + k * GRID_PX / zoom <= rect.y1:
            y = rect.y0 + k * GRID_PX / zoom
            shape.draw_line((rect.x0, y), (rect.x1, y))
            shape.insert_text((rect.x0 + 1 / zoom, y - 1 / zoom), str(k * GRID_PX), fontsize=size, color=(0.8, 0, 0))
            k += 1
        shape.finish(color=(0.85, 0.2, 0.2), width=0.4 / zoom, stroke_opacity=0.5)
        shape.commit()
        return pg.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=rect if clip else None).tobytes("png")


def _check_axis(name: str, ticks) -> None:
    ok = (isinstance(ticks, list) and len(ticks) == 2 and all(isinstance(t, list) and len(t) == 2 for t in ticks)
          and all(isinstance(v, (int, float)) for t in ticks for v in t))
    if not ok:
        raise ValueError(f"{name} is two ticks, each [pixel, value as printed on the axis]")
    if ticks[0][0] == ticks[1][0]:
        raise ValueError(f"the two ticks of {name} are at one pixel")


def _uncertainty(cal: dict, axis: str, value: float, pixel_uncertainty: float) -> float:
    (p1, v1), (p2, v2) = cal[f"{axis}_axis"]
    if cal.get(f"log_{axis}"):
        slope = value * math.log(10) * abs((math.log10(v2) - math.log10(v1)) / (p2 - p1))
    else:
        slope = abs((v2 - v1) / (p2 - p1))
    return slope * pixel_uncertainty * math.sqrt(3)


def rounded(value: float, u: float) -> tuple[str, float]:
    """The value to the digit of the uncertainty's second significant figure, and the uncertainty to two figures."""
    if u <= 0 or not math.isfinite(u):
        return f"{value:.6g}", u
    d = max(0, 1 - math.floor(math.log10(u)))
    return f"{round(value, d):.{d}f}", float(f"{u:.2g}")


def digitise(page: int, zoom: float, clip: list[float] | None, x_axis: list, y_axis: list, points: list,
             log_x: bool = False, log_y: bool = False, pixel_uncertainty: float = 5.0, figure: str = "",
             x_label: str = "", y_label: str = "") -> list[dict]:
    """Each point as x and y values with their reading uncertainties, and the `figure` field of a row whose value is
    the point's y (the usual case: a property against temperature or composition) or its x."""
    _check_axis("x_axis", x_axis)
    _check_axis("y_axis", y_axis)
    for name, ticks, log in (("x_axis", x_axis, log_x), ("y_axis", y_axis, log_y)):
        if log and min(v for _, v in ticks) <= 0:
            raise ValueError(f"a logarithmic {name} has positive tick values")
    if pixel_uncertainty <= 0:
        raise ValueError("pixel_uncertainty is a positive number of pixels")
    out = []
    for pt in points:
        if not (isinstance(pt, list) and len(pt) == 2 and all(isinstance(v, (int, float)) for v in pt)):
            raise ValueError("each point is [x pixel, y pixel] in the image the ticks were read on")
        cal = {"page": page, "zoom": zoom, "clip": clip, "x_axis": x_axis, "y_axis": y_axis, "log_x": log_x,
               "log_y": log_y, "pixel": pt}
        x, y = digitised({**cal, "axis": "x"}), digitised({**cal, "axis": "y"})
        xs, ux = rounded(x, _uncertainty(cal, "x", x, pixel_uncertainty))
        ys, uy = rounded(y, _uncertainty(cal, "y", y, pixel_uncertainty))
        at_y = f"{x_label} = {xs}".strip(" =") if x_label else xs
        at_x = f"{y_label} = {ys}".strip(" =") if y_label else ys
        out.append({
            "pixel": pt, "x": xs, "y": ys, "u_x": ux, "u_y": uy,
            "figure_for_y": {"figure": figure, "at": at_y, "how": "digitised", "reading_uncertainty": uy,
                             "calibration": {**cal, "axis": "y"}},
            "figure_for_x": {"figure": figure, "at": at_x, "how": "digitised", "reading_uncertainty": ux,
                             "calibration": {**cal, "axis": "x"}}})
    return out
