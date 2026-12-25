"""Planted rows for the checker, run as the readers run it: check_rows.py copied into a folder with one PDF.

The PDF is generated here, so no paper is stored in the repository. Cases follow the station's test_check_rows.py.
"""
import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pymupdf
import pytest

import parallax.rows

PAPER = "Test_2001_Planted_orthophosphates"
QUOTE = "in going from ScPO4 (-209.8 ± 1.0 kJ/mol) to LuPO4"
# A cycle-table line whose label cell the text layer gives apart from the reaction (rule 172).
CYCLE = "CaCO3 (xl, 298 K) = CaO (sol, 975 K) + CO2 (g, 975 K)"
FILLER = ("The enthalpies of formation of the rare earth orthophosphates were measured by high temperature oxide melt "
          "solution calorimetry in sodium molybdate at 975 K. ")


def reader_folder(d, texts):
    """A plain extraction folder with the test paper, one page per text (an empty text is a page with no text layer)."""
    (d / "papers").mkdir()
    (d / "output").mkdir()
    doc = pymupdf.open()
    for text in texts:
        page = doc.new_page()
        if text:
            page.insert_textbox(pymupdf.Rect(50, 50, 550, 800), text, fontsize=10)
    doc.save(d / "papers" / f"{PAPER}.pdf")
    with (d / "paper_list.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["order", "ledger_id", "set", "file", "doi", "pages", "title", "remark"])
        w.writerow([1, "T001", "test", f"{PAPER}.pdf", "10.0000/test", len(texts), "planted", ""])
    shutil.copy2(Path(parallax.rows.__file__), d / "check_rows.py")
    return d


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    return reader_folder(tmp_path_factory.mktemp("reader"), [
        FILLER + "The trend is regular " + QUOTE + ". " + FILLER + "Table 2. " + CYCLE + " Label dH(4) = dH_DS(CaCO3). "
        + FILLER])


# A publisher's line over every page of a scan, its only text (O099).
BANNER = ("15512916, 1996, 7, Downloaded from https://example.org/doi/10.0000/test by A University Library on "
          "[30/11/2026]. See the Terms and Conditions (https://example.org/terms) on the Online Library for rules "
          "of use; OA articles are governed by the applicable Creative Commons License")


@pytest.fixture(scope="module")
def scan_folder(tmp_path_factory):
    """p.1 an OCR text layer that prints 800 °C as 8OO0C (O098), p.2 no text layer (O012), p.3 to p.5 only a banner."""
    p1 = (FILLER + "The trend is regular " + QUOTE + ". The mean specific heat is 0.0817 cal. per gm. between 0\" "
          "and 8OO0C. ")
    return reader_folder(tmp_path_factory.mktemp("scan"), [p1 + FILLER, "", BANNER, BANNER, BANNER])


def row(n=1, **kw):
    base = {"paper": PAPER, "ledger_id": "T001", "doi": "10.0000/test", "row": n, "system": "O-P-Sc",
            "value_type": "measured", "topic": "enthalpy_of_formation", "quantity": "enthalpy of formation from oxides",
            "phases": ["ScPO4"], "value": "-209.8", "unit": "kJ/mol", "uncertainty": "1.0",
            "uncertainty_meaning": "not stated", "location": "p.1, Sec. 3", "quote": QUOTE, "value_printed": "-209.8",
            "uncertainty_printed": "1.0", "image_checked": "p.1", "source": "this work"}
    base.update(kw)
    return base


def run(folder, rows=None, misprint=None) -> str:
    out = folder / "output" / f"T001_{PAPER}.jsonl"
    out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in (rows or [row()])) + "\n", encoding="utf-8")
    (folder / "misprints.jsonl").write_text(json.dumps(misprint, ensure_ascii=False) + "\n" if misprint else "",
                                            encoding="utf-8")
    res = subprocess.run([sys.executable, "-E", "check_rows.py"], capture_output=True, text=True, encoding="utf-8",
                         cwd=folder)
    assert res.returncode in (0, 1), res.stderr
    return res.stdout


def errors(out):
    return [x for x in out.splitlines() if x.startswith("ERROR")]


@pytest.mark.parametrize("name,r,want", [
    ("good row", row(), []),
    ("extra digit", row(value_printed="-209.81"), ["not printed on p.1"]),
    ("value and uncertainty in one cell", row(value_printed="-209.8 ± 1.0", uncertainty_printed=""),
     ["holds an uncertainty"]),
    ("uncertainty left out", row(uncertainty="", uncertainty_printed=""), ["prints an uncertainty right after"]),
    ("retyped quote", row(quote="in going from ScPO4 (-209.8 +/- 1.0 kJ per mole) up to LuPO4 and beyond"),
     ["quote not found"]),
    ("cited without source", row(value_type="cited", source=""), ["cited without the cited work"]),
    ("row numbers skip", row(n=2), ["row should be 1"]),
    ("uncertainty fields left out", {k: v for k, v in row().items() if k not in ("uncertainty", "uncertainty_meaning",
                                     "uncertainty_printed")}, ["missing uncertainty ", "missing uncertainty_meaning",
                                                               "missing uncertainty_printed"]),
    ("uncertainty_printed null", row(uncertainty_printed=None), ["missing uncertainty_printed"]),
    ("cycle line, label cell on the page", row(value_type="method_detail", topic="method", quote=CYCLE,
     value=CYCLE + "; dH(4) = dH_DS(CaCO3)", value_printed=CYCLE + " dH(4) = dH_DS(CaCO3)", uncertainty="not stated",
     uncertainty_printed=""), []),
    ("cycle line, label digit not on the page", row(value_type="method_detail", topic="method", quote=CYCLE,
     value=CYCLE + "; dH(6) = dH_DS(CaCO3)", value_printed=CYCLE, uncertainty="not stated", uncertainty_printed=""),
     ["label number 6 is not printed on p.1"]),
    ("reaction digit still checked against the quote", row(value_type="method_detail", topic="method", quote=CYCLE,
     value=CYCLE.replace("975", "976", 1) + "; dH(4) = dH_DS(CaCO3)", value_printed=CYCLE, uncertainty="not stated",
     uncertainty_printed=""), ["number 976 not in the quote"]),
])
def test_planted_errors(folder, name, r, want):
    got = errors(run(folder, rows=[r]))
    if not want:
        assert got == [], name
    else:
        assert all(any(w in e for e in got) for w in want), (name, got)


@pytest.mark.parametrize("name,r,flat", [
    ("good row", row(), False),
    ("flat unit exponent", row(unit="kJ mol-1"), True),
    ("flat power of ten", row(value="2.1 x 10-4"), True),
    ("caret exponents", row(unit="kJ mol^-1", uncertainty="1.0 x 10^-4"), False),
    ("a range is not an exponent", row(conditions="10-30 %"), False),
    ("a range at the start of value_printed", row(value_printed="10−50° 2θ"), False),
    ("a flat power of ten at the start", row(value="10-4 Pa"), True),
])
def test_flat_exponent_warning(folder, name, r, flat):
    assert ("flat exponent" in run(folder, rows=[r])) == flat, name


@pytest.mark.parametrize("name,checked,warn", [
    ("page named", "p.1", False),
    ("other page named", "p.2", True),
    ("zoom note after the page", "p.1 (2x read at 2.0x zoom)", False),
    ("page range", "pp.1-3", False),
    ("zoom factor is not a page", "p.3 (1x read at 1.0x zoom)", True),
])
def test_unviewed_page_warning(folder, name, checked, warn):
    assert ("not in image_checked" in run(folder, rows=[row(image_checked=checked)])) == warn, name


def test_a_plus_minus_another_row_carries_is_not_asked_for_again(folder):
    run_value = row(2, uncertainty="not stated", uncertainty_printed="", quantity="one run of the same compound")
    assert errors(run(folder, rows=[row(), run_value])) == []
    alone = row(uncertainty="not stated", uncertainty_printed="")
    assert any("prints an uncertainty right after" in e for e in errors(run(folder, rows=[alone])))


def test_misprints_must_quote_the_page(folder):
    good = {"ledger_id": "T001", "location": "p.1", "quote": QUOTE, "what": "test"}
    bad = {"ledger_id": "T001", "location": "p.1", "quote": "Nd2Ti2O7 +86.2 3.7 kJ/mol was found", "what": "x"}
    assert errors(run(folder, misprint=good)) == []
    assert any("quote not found" in e for e in errors(run(folder, misprint=bad)))


def test_thin_and_no_break_spaces_inside_a_number_are_closed():
    from parallax.rows import squash, table_numbers
    assert squash("a = 2.812 8 and 2 391.4 kJ") == "a = 2.8128 and 2391.4 kJ"
    assert squash("5 kJ 10 K") == "5 kJ 10 K"   # an ordinary space between numbers stays
    assert table_numbers("I") == ["I", "1"] and table_numbers("4") == ["4", "IV"]
    assert table_numbers("XII") == ["XII", "12"]


def test_space_after_a_decimal_point_is_closed():
    from parallax.rows import squash
    assert squash("a = (6. 571 ± 0.002) and 31. 59") == "a = (6.571 ± 0.002) and 31.59"
    assert squash("in 1985. 3 samples") == "in 1985. 3 samples"   # a year ending a sentence stays apart


@pytest.mark.parametrize("location,warn", [
    ("p.1, Fig. 2", False),
    ("p.1, Fig. 2a", False),     # a panel letter after the number still points at figure 2
    ("p.1, Fig. 12", True),
    ("p.1, Table II", True),
])
def test_figure_coverage(location, warn):
    from parallax.rows import coverage
    paper = {"raw": "Text. Fig. 2. Heat capacity of the sample. More text.", "pages": ["Text. Fig. 2. Heat capacity."]}
    got = coverage([{"location": location, "quantity": ""}], paper, "x")
    assert any("no row points at figure 2" in w for w in got) == warn, (location, got)


def test_a_page_with_a_skipped_table_is_named():
    """A page with a caption row but none of its 40 drop lines (F007 Tables VI-XI) is named; a full one is not."""
    from parallax.rows import coverage
    drops = " ".join(f"{i}.{i % 7}3 {i + 100}.5" for i in range(1, 21))
    paper = {"raw": "Table VI. Drops at 1073 K. " + drops, "pages": ["Table VI. Drops at 1073 K. " + drops]}
    caption = [{"location": "p.1, Table VI", "quantity": "", "quote": "Table VI. Drops at 1073 K."}]
    assert any("most printed decimal numbers have no row" in w for w in coverage(caption, paper, "x"))
    full = caption + [{"location": "p.1, Table VI", "quantity": "", "quote": f"{i}.{i % 7}3 {i + 100}.5"}
                      for i in range(1, 21)]
    assert not any("most printed decimal numbers" in w for w in coverage(full, paper, "x"))


def figure_row(**kw):
    from parallax.figures import digitise
    pt = digitise(1, 2.0, None, [[100, 300], [500, 700]], [[400, 0], [100, 30]], [[300, 250]], figure="Fig. 2",
                  x_label="T (K)")[0]
    base = row(value=pt["y"], value_printed="", uncertainty="not stated", uncertainty_printed="",
               location="p.1, Fig. 2, heating", figure=pt["figure_for_y"])
    base.update(kw)
    return base


def test_a_digitised_value_is_redone_from_its_calibration(folder):
    good = figure_row()
    assert good["value"] == "15.00" and good["figure"]["at"] == "T (K) = 500.0"
    assert errors(run(folder, [good])) == []
    assert "not what the calibration gives" in " ".join(errors(run(folder, [figure_row(value="15.10")])))


@pytest.mark.parametrize("change, want", [
    ({"location": "p.1, Sec. 3"}, "location must name Fig. 2"),
    ({"value_type": "sample"}, "a calculated curve is not read"),
    ({"value": "about 15"}, "value of a figure reading is one number"),
])
def test_what_a_figure_reading_needs(folder, change, want):
    assert want in " ".join(errors(run(folder, [figure_row(**change)])))


def test_a_calculated_marker_is_read_as_calculated_and_names_its_calculation(folder):
    """Calculated markers (a paper's own first-principles points) were filed as measured before."""
    assert errors(run(folder, [figure_row(value_type="calculated", method="DFT, VASP, PBE")])) == []
    msg = " ".join(errors(run(folder, [figure_row(value_type="calculated", method="")])))
    assert "names the calculation in method" in msg


def test_a_figure_point_of_unstated_origin_is_other_with_a_note(folder):
    note = "no legend; p.11 mixes this and earlier work"
    assert errors(run(folder, [figure_row(value_type="other", note=note)])) == []
    assert "says in note why" in " ".join(errors(run(folder, [figure_row(value_type="other", note="")])))


@pytest.mark.parametrize("field, want", [
    ({"at": ""}, "figure.at gives where"),
    ({"reading_uncertainty": 0}, "reading_uncertainty is a positive number"),
    ({"how": "guessed"}, "figure.how is one of"),
    ({"calibration": {}}, "a digitised reading keeps its calibration"),
])
def test_the_figure_field(folder, field, want):
    r = figure_row()
    r["figure"] = {**r["figure"], **field}
    assert want in " ".join(errors(run(folder, [r])))


def test_a_reading_by_eye_needs_no_calibration(folder):
    r = figure_row()
    r["figure"] = {"figure": "Fig. 2", "at": "T = 500 K", "how": "by eye", "reading_uncertainty": 1.0}
    assert errors(run(folder, [r])) == []


SCAN = "the caption of Fig. 2 is a scan with no text layer"


def test_a_figure_on_a_scan_needs_no_value_printed(folder):
    """F043: every figure row of an old scan failed, since rule 198 keeps value_printed empty."""
    r = figure_row(quote="", quote_unusable=SCAN)
    assert errors(run(folder, [r])) == []
    only = row(value="figure only", value_printed="", location="p.1, Fig. 2", quote="", quote_unusable=SCAN)
    assert "without value_printed" not in " ".join(errors(run(folder, [only])))
    table = row(value_printed="", quote="", quote_unusable=SCAN)
    assert "without value_printed" in " ".join(errors(run(folder, [table])))


def test_a_difference_is_not_how_a_figure_is_read(folder):
    r = row(difference={"printed": "-209.8", "kind": "figure_reading", "why": "read off Fig. 2"})
    assert "carries the figure field" in " ".join(errors(run(folder, [r])))


def test_phases_not_observed_is_a_list_of_names(folder):
    ok = row(state={"temperature_printed": "975 K", "phases_not_observed": ["hexagonal phase"]})
    assert errors(run(folder, [ok])) == []
    bad = row(state={"temperature_printed": "975 K", "phases_not_observed": "hexagonal"})
    assert "phases_not_observed is a list" in " ".join(errors(run(folder, [bad])))


def test_phase_warnings():
    from parallax.rows import phase_warnings
    paper = {"raw": "The alloys of Fe and Mn order magnetically; the gamma phase is paramagnetic. " * 10,
             "pages": ["x" * 3000]}
    t = {"property_code": "TRANSITION_TEMPERATURE", "system": "Fe-Mn", "value_type": "measured"}
    rows = [{"row": 1, "phases": ["Fe-0.95 at. pct Mn"], "system": "Fe-Mn"},
            {"row": 2, "phases": ["gamma (paramagnetic)"], **t},
            {"row": 3, "phases": ["gamma (paramagnetic)"], "note": "states not printed", **t},
            {"row": 4, "phases": ["Fe", "Mn"], **t},
            {"row": 5, "phases": ["martensite", "gamma (paramagnetic)"], **t},
            {"row": 6, "phases": [], "system": "Fe-Mn", "property_code": "TRANSITION_TEMPERATURE",
             "value_type": "method_detail"}]
    w = "\n".join(phase_warnings(rows, paper, "x"))
    assert "sample composition, not a phase; name the phase and put the composition in state.composition (rows 1)" in w
    assert "a transition names one phase" in w and "(rows 2)" in w
    assert "the system's elements as its phases (rows 4)" in w
    assert "'martensite' is printed nowhere" in w and "'gamma'" not in w and "'paramagnetic'" not in w
    scan = {"raw": "", "pages": ["", ""]}
    assert not any("printed nowhere" in x for x in phase_warnings(rows, scan, "x"))


def misprint(location, **kw):
    return {"ledger_id": "T001", "location": location, "what": "Table 2 and Table 3 print different values", **kw}


@pytest.mark.parametrize("name,m,want", [
    ("image_only on a page without text", misprint("p.2", image_only=True), None),
    ("quote_unusable on a page without text", misprint("p.2", quote="", quote_unusable="scan, no text layer"), None),
    ("image_only on a page with only a banner", misprint("p.3", image_only=True), None),
    ("no quote on a scan names image_only", misprint("p.2", quote=""), 'no quote; p.2 has no text layer (a scan), so '
                                                                       'write "image_only": true'),
    ("quote typed from a banner page's image", misprint("p.3", quote="116.5 ± 8.9"),
     'quote not found on p.3; a misprint must be copied from the page; p.3 has no text layer'),
    ("image_only on a page with text", misprint("p.1", image_only=True),
     "p.1 has text; quote it instead of image_only"),
    ("quote_unusable on a page with text", misprint("p.1", quote="", quote_unusable="garbled"),
     "p.1 has text; quote it instead of quote_unusable"),
    ("a quote not on a page with text gets no scan hint", misprint("p.1", quote="nowhere in this paper at all"),
     "quote not found on p.1; a misprint must be copied from the page"),
])
def test_a_misprint_on_a_scan(scan_folder, name, m, want):
    got = [e for e in errors(run(scan_folder, misprint=m)) if "misprints.jsonl" in e]
    if want is None:
        assert got == [], name
    else:
        assert len(got) == 1 and want in got[0], (name, got)
        if "p.1" in want:
            assert "no text layer" not in got[0], (name, got)


def test_a_zero_printed_as_the_letter_o():
    from parallax.rows import ocr_zeros
    assert ocr_zeros("between 0\" and 8OO0C.") == "between 0\" and 8000C."
    assert ocr_zeros("Al2O3 and Fe2O3 at 1O00 K") == "Al2O3 and Fe2O3 at 1000 K"   # a formula keeps its O
    assert ocr_zeros("CO2 and O2, 10 Oe") == "CO2 and O2, 10 Oe"
    # The degree sign printed as o is not a zero: 25oC is 25 °C, never 250.
    assert ocr_zeros("at 25oC, 300o and 1000oC; 10O kJ") == "at 25oC, 300o and 1000oC; 10O kJ"


@pytest.mark.parametrize("printed,want", [
    ("between 0° and 800°C.", None),
    ("between 0° and 900°C.", "state.temperature_printed number 900 is neither in the quote nor printed on p.1"),
])
def test_a_state_number_the_text_layer_prints_with_letter_o(scan_folder, printed, want):
    got = errors(run(scan_folder, rows=[row(state={"temperature_printed": printed, "unit_basis": "not stated"})]))
    assert got == [] if want is None else any(want in e for e in got), got


def test_a_degree_sign_printed_as_o_does_not_pass_a_tenfold_number(tmp_path):
    d = reader_folder(tmp_path, [FILLER + "The trend is regular " + QUOTE + ". The sample was annealed at 25oC for a week. "
                                 + FILLER])
    assert not errors(run(d, rows=[row(state={"temperature_printed": "25", "unit_basis": "not stated"})]))
    got = errors(run(d, rows=[row(state={"temperature_printed": "250", "unit_basis": "not stated"})]))
    assert any("number 250 is neither in the quote nor printed on p.1" in e for e in got), got
