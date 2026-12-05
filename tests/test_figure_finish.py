"""A reading is not done while a page holding a figure was never viewed, or a printed figure has no row."""
import json

import pymupdf
import pytest
from test_mcp import FILLER, QUOTE, SECOND, call, row

import parallax_mcp.server as srv
from parallax import figures
from parallax.project import Project

CAPTION = "Fig. 1. Heat capacity of LuPO4 against temperature."
MENTION = "as Fig. 2 of the earlier work shows, the heat capacity of LuPO4 rises with temperature."


def figure_pdf(path):
    """p.1 the planted text, p.2 a drawn plot with its caption, p.3 text that only mentions a figure."""
    doc = pymupdf.open()
    doc.new_page().insert_textbox(pymupdf.Rect(50, 50, 550, 800),
                                  FILLER + "The trend is regular " + QUOTE + ". " + SECOND + " " + FILLER * 2,
                                  fontsize=10)
    pg = doc.new_page()
    pg.draw_rect(pymupdf.Rect(100, 100, 400, 350))
    pg.draw_polyline([(120, 330), (200, 250), (300, 200), (380, 120)])
    pg.insert_text((100, 380), CAPTION, fontsize=10)
    pg.insert_textbox(pymupdf.Rect(50, 420, 550, 800), FILLER * 2, fontsize=10)
    doc.new_page().insert_textbox(pymupdf.Rect(50, 50, 550, 800), MENTION + " " + FILLER * 2, fontsize=10)
    doc.save(path)
    return path


@pytest.fixture
def fig_project(tmp_path, monkeypatch):
    pdf = figure_pdf(tmp_path / "Test_2001_Planted.pdf")
    prompt = tmp_path / "PROMPT.md"
    prompt.write_text("# Prompt\n\n## Rules\n\n1. **Copy exactly.** No rounding.\n", encoding="utf-8")
    Project.create(tmp_path / "proj", prompt)
    monkeypatch.setattr(srv, "PROJECT", tmp_path / "proj")
    assert call("add_paper", paper="T001", pdf=str(pdf), doi="10.0000/test", title="planted")[0]["pages"] == 3
    return tmp_path / "proj"


def figure_only(n=2):
    return row(n, value="figure only", value_printed="figure only", quote=CAPTION, unc="", location="p.2, Fig. 1",
               quantity="Fig. 1, heat capacity of LuPO4 against temperature", topic="heat_capacity",
               phases=["LuPO4"], system="Lu-O-P", unit="", image_checked="p.2")


def view(key, *pages):
    for p in pages:
        assert "error" not in call("reader_page_image", key=key, page=p, zoom=1.0)[0]


def test_the_figures_of_a_paper_are_found_by_caption_image_and_scan(tmp_path):
    captions, holds = figures.figure_pages(figure_pdf(tmp_path / "f.pdf"))
    assert captions == {"1": [2]}                   # the mention on p.3 is not a caption
    assert holds == {2: "Fig. 1"}

    doc = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 60, 60), False)
    pix.clear_with(200)
    photo = doc.new_page()
    photo.insert_text((50, 60), FILLER, fontsize=8)
    photo.insert_image(pymupdf.Rect(100, 100, 400, 400), pixmap=pix)   # a third of the page, no caption
    logo = doc.new_page()
    logo.insert_text((50, 60), FILLER, fontsize=8)
    logo.insert_image(pymupdf.Rect(20, 20, 60, 40), pixmap=pix)        # a publisher's logo
    doc.new_page().insert_image(doc[0].rect, pixmap=pix)               # a scanned page
    doc.save(tmp_path / "g.pdf")
    assert figures.figure_pages(tmp_path / "g.pdf") == ({}, {1: "an image", 3: "no text layer"})


def test_done_is_refused_while_a_figure_page_was_never_viewed(fig_project):
    k = call("pack", paper="T001")[0]["key_A"]
    view(k, 1, 3)
    call("reader_write_rows", key=k, rows=[row(1)])
    assert call("reader_check", key=k)[0]["errors"] == 0
    err = call("reader_finish", key=k, status="done")[0]["error"]
    assert "never viewed" in err and "p.2 (Fig. 1)" in err
    assert "no row citing them" in err and "Fig. 1 (p.2)" in err and "figure only" in err
    assert Project(fig_project).ledger.paper("T001").returned == {}   # nothing was recorded
    # A partial reading still finishes as today; the comparison refuses it.
    assert call("reader_finish", key=k, status="partial", note="p.2 not read")[0]["status"] == "partial"


def test_done_after_viewing_the_figure_page_and_writing_a_figure_only_row(fig_project):
    k = call("pack", paper="T001")[0]["key_A"]
    view(k, 1, 3)
    call("reader_write_rows", key=k, rows=[row(1), figure_only()])
    assert call("reader_check", key=k)[0]["errors"] == 0
    err = call("reader_finish", key=k, status="done")[0]["error"]
    assert "p.2 (Fig. 1)" in err and "no row citing" not in err      # the row is there, the page was not viewed
    view(k, 2)
    assert call("reader_finish", key=k, status="done")[0]["status"] == "done"
    views = (fig_project / "packets" / "T001" / "A" / "views.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(v)["page"] for v in views] == [1, 3, 2]


def test_a_figure_read_off_counts_as_its_row(fig_project):
    k = call("pack", paper="T001")[0]["key_A"]
    view(k, 1, 2, 3)
    call("reader_write_rows", key=k, rows=[row(1)])
    assert "Fig. 1 (p.2)" in call("reader_finish", key=k, status="done")[0]["error"]
    call("reader_write_rows", key=k, rows=[figure_only(2) | {"location": "p.2, Fig. 1a, LuPO4"}])
    assert call("reader_finish", key=k, status="done")[0]["status"] == "done"   # a panel letter names Fig. 1


def test_views_of_earlier_passes_count_after_a_reopening(fig_project):
    k = call("pack", paper="T001")[0]["key_A"]
    view(k, 1, 2, 3)
    call("reader_write_rows", key=k, rows=[row(1)])
    call("reader_finish", key=k, status="partial", note="Fig. 1 not read")
    k2 = call("reopen_reading", paper="T001", reader="A", reason="read Fig. 1", by="Opus")[0]["key_A"]
    call("reader_write_rows", key=k2, rows=[figure_only()])
    assert call("reader_finish", key=k2, status="done")[0]["status"] == "done"   # no page viewed again


def test_a_reading_packed_before_views_were_recorded_is_not_asked_for_them(fig_project):
    ex = Project(fig_project)
    k = ex.pack("T001", "A")
    pk = ex.packet("T001", "A")
    del pk.meta["views_recorded"]   # as a packet made before this change
    pk.save_meta()
    call("reader_write_rows", key=k, rows=[row(1)])
    err = call("reader_finish", key=k, status="done")[0]["error"]
    assert "never viewed" not in err and "Fig. 1 (p.2)" in err        # its views are unknown; its rows are not
    call("reader_write_rows", key=k, rows=[figure_only()])
    assert call("reader_finish", key=k, status="done")[0]["status"] == "done"


def test_the_scout_is_held_to_the_same_and_its_figure_only_row_is_no_candidate(fig_project):
    keys = call("pack", paper="T001")[0]
    ks = call("pack_scout", paper="T001")[0]["key_S"]
    base = {"paper": "Test_2001_Planted", "ledger_id": "T001", "source": "this work", "image_checked": "p.1"}
    value = base | {"row": 1, "material": "LuPO4", "property": "heat capacity at 298 K", "value_printed": "101.7",
                    "unit": "J/(mol K)", "location": "p.1, text", "quote": SECOND}
    seen = base | {"row": 2, "material": "LuPO4", "property": "heat capacity against temperature",
                   "value_printed": "figure only", "unit": "", "location": "p.2, Fig. 1", "quote": CAPTION,
                   "note": "no markers, a drawn line", "image_checked": "p.2"}
    view(ks, 1, 3)
    call("reader_write_rows", key=ks, rows=[value])
    err = call("reader_finish", key=ks, status="done")[0]["error"]
    assert "p.2 (Fig. 1)" in err and "Fig. 1 (p.2)" in err
    view(ks, 2)
    call("reader_write_rows", key=ks, rows=[seen | {"location": "p.2"}])
    assert "names the figure in location" in call("reader_check", key=ks)[0]["error_lines"][0]
    call("reader_fix_rows", key=ks, replace=[{"line": 2, "row": seen}])
    assert call("reader_check", key=ks)[0]["errors"] == 0
    assert call("reader_finish", key=ks, status="done")[0]["status"] == "done"

    for k in (keys["key_A"], keys["key_B"]):
        view(k, 1, 2, 3)
        call("reader_write_rows", key=k, rows=[row(1), figure_only()])
        assert call("reader_finish", key=k, status="done")[0]["status"] == "done"
    call("compare", paper="T001")
    assert call("filter_candidates", paper="T001")[0]["candidates"] == 1   # the figure only row is not a value
