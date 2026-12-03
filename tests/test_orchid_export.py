"""Rows to ORCHID contribution records: conversion, the gaps it reports, and ORCHID's own validator."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import test_mcp  # noqa: E402

from parallax import orchid_export as ox
from parallax import rows as checker

project = test_mcp.project   # the fixture of test_mcp, used here by name
WHO = {"name": "Test Contributor", "orcid": "0009-0009-9001-8151"}
ORCHID_DATA = Path(os.environ.get("ORCHID_DATA", "orchid-data"))   # a checkout of orchid-data, for the validator tests
TOOL = ORCHID_DATA / "contributions" / "tools" / "orchid_contrib.py"


def row(**kw):
    base = {"paper": "Test_1971_TaC", "ledger_id": "T1", "doi": "10.1021/j100798a018", "row": 1, "system": "C-Ta",
            "value_type": "measured", "topic": "enthalpy_of_formation", "property_code": "HM_FORM",
            "quantity": "enthalpy of formation of TaC0.724", "phases": ["TaC0.724"], "value": "-27.1",
            "unit": "kcal/mole", "value_printed": "27.1", "uncertainty_printed": "1.3",
            "uncertainty_meaning": "twice the standard deviation",
            "method": "oxygen bomb combustion calorimetry", "source": "this work", "location": "p.3 (796), Table III",
            "quote": ".724 1498 - .41 27.1 \u00b1 1.3",
            "state": {"temperature_printed": "298.15 K", "unit_basis": "per mole of formula unit",
                      "reference_state": {"C": "graphite", "Ta": "bcc"}}}
    return base | kw


def test_a_formation_enthalpy_becomes_an_orchid_record():
    rep = ox.export_rows([row()], WHO)
    assert rep.summary()["exported"] == 1, rep.skipped
    r = rep.records[0]
    assert r["system"] == "C-TA" and r["property"] == "HM_FORM" and r["unit"] == "kJ/mol-atom"
    # -27.1 kcal per mole of TaC0.724 (1.724 atoms) in kJ per mole of atoms
    assert r["value"] == pytest.approx(-27.1 * 4.184 / 1.724, abs=1e-6)
    assert r["state"]["temperature_K"] == 298.15
    assert r["state"]["reference_state"] == {"C": {"phase": "GRAPHITE_A9"}, "TA": {"phase": "BCC_A2"}}
    assert r["state"]["overall_composition"]["C"] == pytest.approx(0.724 / 1.724, abs=1e-9)
    assert r["provenance"]["page"] == "796" and r["provenance"]["table"] == "III"
    assert r["uncertainty"]["sigma_printed"]["value"] == pytest.approx(1.3 * 4.184 / 1.724, abs=1e-6)
    assert r["evidence_class"] == "experimental"


@pytest.mark.parametrize("change, code", [
    ({"state": {"unit_basis": "per mole of formula unit", "reference_state": {"C": "graphite", "Ta": "bcc"}}},
     "temperature_missing"),
    ({"state": {"temperature_printed": "298.15 K", "unit_basis": "not stated",
                "reference_state": {"C": "graphite", "Ta": "bcc"}}}, "unit_basis_unstated"),
    ({"state": {"temperature_printed": "298.15 K", "unit_basis": "per mole of atoms"}}, "reference_state_missing"),
    ({"state": {"temperature_printed": "298.15 K", "unit_basis": "per mole of atoms",
                "reference_state": {"printed": "the elements"}}}, "reference_state_free_text"),
    ({"state": {"temperature_printed": "about room temperature", "unit_basis": "per mole of atoms"}},
     "temperature_unparsed"),
    ({"state": None}, "no_state"),
    ({"phases": []}, "no_phase"),
    ({"unit": "furlongs"}, "unit_unrecognised"),
    ({"doi": ""}, "doi_missing"),
    ({"system": "C-Ta;Hf-C"}, "several_systems"),
    ({"value_type": "sample"}, "value_type_not_exportable"),
    ({"value": "figure only"}, "value_not_a_number"),
])
def test_what_the_paper_does_not_give_is_a_gap_not_a_default(change, code):
    rep = ox.export_rows([row(**change)], WHO)
    assert rep.records == [] and [r["code"] for r in rep.skipped[0]["reasons"]] == [code], rep.skipped


def test_mass_percent_is_not_converted():
    st = {"temperature_printed": "298 K", "unit_basis": "per mole of atoms",
          "reference_state": {"C": "graphite", "Ta": "bcc"},
          "composition": {"basis": "mass_percent", "values": {"Ta": 94.0, "C": 6.0}}}
    rep = ox.export_rows([row(state=st)], WHO)
    assert rep.skipped[0]["reasons"][0]["code"] == "composition_mass_percent"


def test_celsius_and_standard_temperature():
    assert ox.parse_temperature("25 \u00b0C") == pytest.approx(298.15)
    assert ox.parse_temperature("298 K") == 298.15
    assert ox.parse_temperature("1273 K") == 1273.0
    with pytest.raises(ox.Gap):
        ox.parse_temperature("1273-1373 K")


def test_a_transition_temperature_needs_its_phases_and_carries_the_reaction():
    r = row(property_code="INVARIANT_TEMPERATURE", value="1488", unit="\u00b0C", topic="phase_boundary",
            phases=["L", "TaC", "C"], value_printed="1488", uncertainty_printed="",
            state={"reaction": {"printed": "L = TaC + C", "type": "eutectic"}})
    rec = ox.export_rows([r], WHO).records[0]
    assert rec["value"] == pytest.approx(1761.15) and rec["unit"] == "K"
    assert rec["state"]["temperature_K"] == pytest.approx(1761.15) and rec["state"]["reaction"]["type"] == "eutectic"
    one = ox.export_rows([{**r, "phases": ["L"]}], WHO)
    assert one.skipped[0]["reasons"][0]["code"] == "reaction_phases"


def test_rows_without_a_property_code_are_counted_and_not_listed():
    rep = ox.export_rows([row(property_code=None), row(property_code="NONE"), row()], WHO)
    s = rep.summary()
    assert s["rows_without_property_code"] == 1 and s["rows_not_a_state_value"] == 1 and s["exported"] == 1


def test_long_quote_is_clipped_around_the_value_to_240_characters():
    q = ("word " * 80) + "the enthalpy was -27.1 kcal/mol at 298 K " + ("word " * 80)
    out = ox.clip_quote(q, "27.1")
    assert len(out) <= 240 and "27.1" in out and out in " ".join(q.split())


def test_page_without_a_printed_page_warns():
    rep = ox.export_rows([row(location="p.3, Table III")], WHO)
    assert rep.records[0]["provenance"]["page"] == "3" and "PDF page" in rep.warnings[0]["text"]


def test_the_row_checker_holds_the_state_to_the_page():
    paper = {"pages": ["The heat of formation of TaC0.724 was -27.1 kcal/mole at 298.15 K. " * 6], "raw": ""}
    paper["raw"] = checker.squash(paper["pages"][0])
    bad = row(state={"temperature_printed": "310 K", "unit_basis": "per atom", "extra": 1,
                     "reference_state": {"printed": ""}}, property_code="HM_FOO")
    problems = checker.state_problems(bad, paper, 1, "")
    text = " ".join(problems)
    assert "property_code 'HM_FOO'" in text and "state.temperature_printed number 310" in text
    assert "unknown state field extra" in text and "unit_basis" in text and "reference_state" in text
    ok = row()
    assert checker.state_problems(ok, paper, 1, "27.1 kcal/mole 298.15 K") == []
    assert checker.state_warnings(row(state=None))[0].startswith("property_code HM_FORM without a state")


def test_release_units_match_orchid_when_a_checkout_is_present():
    if not TOOL.exists():
        pytest.skip("no orchid-data checkout")
    sys.path.insert(0, str(TOOL.parent))
    import orchid_contrib  # noqa: PLC0415
    assert {k: v[0] for k, v in orchid_contrib.PROPERTIES.items()} == ox.RELEASE_UNIT
    assert tuple(orchid_contrib.TRANSITION_KINDS) == checker.TRANSITION_KINDS


def test_orchid_validator_accepts_the_records(tmp_path):
    if not TOOL.exists():
        pytest.skip("no orchid-data checkout")
    inv = row(property_code="INVARIANT_TEMPERATURE", value="1488", unit="\u00b0C", topic="phase_boundary",
              phases=["L", "TaC", "C"], value_printed="1488", uncertainty_printed="",
              state={"reaction": {"printed": "L = TaC + C", "type": "eutectic"}}, quote="eutectic at 1488 \u00b0C")
    rep = ox.export_rows([row(), inv], WHO)
    assert len(rep.records) == 2, rep.skipped
    out = ox.write(rep, tmp_path / "contributions" / "data", "test-b")
    res = subprocess.run([sys.executable, str(TOOL), "validate", out["records"], "--data", str(ORCHID_DATA)],
                         capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "0 error(s)" in res.stdout
    report = tmp_path / "contributions" / "data" / "test-b_report.json"
    assert json.loads(report.read_text(encoding="utf-8"))["exported"] == 2


def test_the_tool_exports_a_filed_paper(project, tmp_path):
    from test_mcp import call
    from test_mcp import row as mrow
    state = {"temperature_printed": "975 K", "unit_basis": "per mole of formula unit",
             "reference_state": {"O": "gas", "P": "white phosphorus", "Sc": "hcp"}}
    r = mrow(1, property_code="HM_FORM", state=state, location="p.1 (212), Sec. 3", doi="10.0000/test")
    keys, _ = call("pack", paper="T001")
    for k in (keys["key_A"], keys["key_B"]):
        assert "error" not in call("reader_write_rows", key=k, rows=[r])[0]
        chk = call("reader_check", key=k)[0]
        assert chk["errors"] == 0, chk
        assert call("reader_finish", key=k, status="done")[0]["errors"] == 0
    call("compare", paper="T001")
    settled = project / "settled.jsonl"
    settled.write_text(json.dumps(r) + "\n", encoding="utf-8")
    assert call("file_paper", paper="T001", output=str(settled), by="Opus")[0]["stage"] == "concluded"
    out, _ = call("export_orchid", contributor_name="Test Contributor", output_dir=str(tmp_path / "out"))
    assert out["exported"] == 1 and out["papers"] == ["T001"], out
    rec = json.loads((tmp_path / "out" / "parallax-orchid-b.json").read_text(encoding="utf-8"))["records"][0]
    assert rec["system"] == "O-P-SC" and rec["unit"] == "kJ/mol-atom"
    assert rec["value"] == pytest.approx(-209.8 / 6, abs=1e-6) and rec["provenance"]["page"] == "212"
    assert rec["state"]["temperature_K"] == 975.0
