"""Digitising: pixels to values, the reading uncertainty, and the grid over the page image."""
import math

import pymupdf
import pytest

from parallax import figures
from parallax.rows import digitised


def test_linear_and_log_axes():
    pts = figures.digitise(2, 3.0, [0.1, 0.2, 0.9, 0.8], [[100, 0.0], [500, 1.0]], [[400, 10.0], [100, 1000.0]],
                           [[300, 250], [100, 400]], log_y=True, figure="Fig. 4", x_label="x(Mn)")
    p = pts[0]
    assert p["x"] == "0.500" and float(p["y"]) == pytest.approx(100.0, rel=1e-3)
    assert p["figure_for_y"]["at"] == "x(Mn) = 0.500"
    assert p["figure_for_y"]["calibration"]["clip"] == [0.1, 0.2, 0.9, 0.8]
    # the log axis: two decades over 300 px, 5 px off, counted for the point and both ticks
    want = 100.0 * math.log(10) * (2 / 300) * 5 * math.sqrt(3)
    assert p["u_y"] == pytest.approx(float(f"{want:.2g}"))
    assert digitised(p["figure_for_y"]["calibration"]) == pytest.approx(100.0)
    assert float(pts[1]["y"]) == pytest.approx(10.0, rel=1e-3) and pts[1]["x"] == "0.000"


@pytest.mark.parametrize("x_axis, y_axis, points, log_y, msg", [
    ([[100, 0]], [[400, 0], [100, 30]], [[1, 1]], False, "two ticks"),
    ([[100, 0], [100, 5]], [[400, 0], [100, 30]], [[1, 1]], False, "at one pixel"),
    ([[100, 0], [500, 1]], [[400, 0], [100, 30]], [[1, 1]], True, "positive tick values"),
    ([[100, 0], [500, 1]], [[400, 0], [100, 30]], [[1]], False, "each point is"),
])
def test_a_bad_calibration_is_refused(x_axis, y_axis, points, log_y, msg):
    with pytest.raises(ValueError, match=msg):
        figures.digitise(1, 2.0, None, x_axis, y_axis, points, log_y=log_y)


def test_rounded_to_the_uncertainty():
    assert figures.rounded(15.04321, 0.83) == ("15.04", 0.83)
    assert figures.rounded(1234.5, 12.3) == ("1234", 12.0)


def test_the_grid_is_drawn_on_the_image_and_not_in_the_pdf(tmp_path):
    pdf = tmp_path / "p.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Fig. 1")
    doc.save(pdf)
    plain = pymupdf.open(pdf)[0].get_pixmap(matrix=pymupdf.Matrix(2, 2)).tobytes("png")
    ruled = figures.grid_png(pdf, 1, 2.0, None)
    assert ruled != plain and ruled.startswith(b"\x89PNG")
    part = figures.grid_png(pdf, 1, 2.0, [0, 0, 0.5, 0.5])
    pix = pymupdf.Pixmap(part)
    assert abs(pix.width - 2 * 0.5 * pymupdf.open(pdf)[0].rect.width) <= 1
    assert pymupdf.open(pdf)[0].get_drawings() == []
