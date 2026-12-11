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


def alloy(**kw):
    base = row(system="Fe-Mn", property_code="TRANSITION_TEMPERATURE", topic="phase_boundary", unit="K",
               value="1030.4", value_printed="1030.4", uncertainty_printed="", phases=["alpha", "gamma"],
               location="p.6, Table III", quote="1030.4",
               state={"composition": {"basis": "atomic_percent", "values": {"Mn": 0.95},
                                      "printed": "Fe-0.95 at. pct Mn"},
                      "reaction": {"printed": "alpha to gamma", "type": "polymorphic"}})
    return base | kw


def test_the_unprinted_element_of_a_binary_is_the_balance():
    rep = ox.export_rows([alloy()], WHO)
    rec = rep.records[0]
    assert rec["system"] == "FE-MN"
    assert rec["state"]["overall_composition"] == {"MN": pytest.approx(0.0095), "FE": pytest.approx(0.9905)}
    assert any("FE is the balance" in w["text"] for w in rep.warnings)


def test_an_element_printed_as_zero_is_not_in_the_state():
    r = alloy(state={"composition": {"basis": "atomic_percent", "values": {"Mn": 28.4, "Co": 0},
                                     "printed": "28.4 %at. Mn, 0.0 %at. Co"},
                     "reaction": {"printed": "Neel", "type": "magnetic"}})
    rec = ox.export_rows([r], WHO).records[0]
    assert rec["system"] == "FE-MN" and set(rec["state"]["overall_composition"]) == {"FE", "MN"}


def test_no_balance_when_two_elements_are_unprinted():
    r = alloy(system="Fe-Mn-Co")
    rec = ox.export_rows([r], WHO).records[0]
    assert rec["state"]["overall_composition"] == {"MN": pytest.approx(0.0095)}


def test_elements_named_as_phases_of_a_transition_are_a_gap():
    rep = ox.export_rows([alloy(phases=["Fe", "Mn"])], WHO)
    assert rep.skipped[0]["reasons"][0]["code"] == "phases_are_elements"


def test_a_value_printed_twice_is_one_record_and_the_table_row_is_kept():
    text = alloy(row=1, location="p.5, Sec. III")
    table = alloy(row=2, location="p.6, Table III")
    other = alloy(row=3, value="1148", value_printed="1148")
    rep = ox.export_rows([text, table, other], WHO)
    assert [r["value"] for r in rep.records] == [1030.4, 1148.0]
    assert rep.records[0]["provenance"]["table"] == "III"
    assert [(s["row"], s["reasons"][0]["code"]) for s in rep.skipped] == [(1, "same_datum")]
    assert "row 2" in rep.skipped[0]["reasons"][0]["text"]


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
    # --data is the folder holding contributions/data: pointed at the orchid-data checkout itself, the validator
    # converts nothing and reports 0 errors for any file
    res = subprocess.run([sys.executable, str(TOOL), "validate", out["records"], "--data", str(tmp_path),
                          "--release-data", str(ORCHID_DATA)],
                         capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "0 error(s)" in res.stdout and "2 contributed value(s) converted" in res.stdout, res.stdout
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

    # A filed paper replaced by a better copy of the article leaves every export; its rows file stays.
    from test_mcp import second_pdf
    call("add_paper", paper="T002", pdf=str(second_pdf(tmp_path)), doi="10.0000/test", title="publisher copy")
    out, _ = call("withdraw", paper="T001", replaced_by="T002", reason="publisher copy", by="Michael")
    assert out["stage"] == "dropped" and out["replaced_by"] == "T002", out
    assert "no filed paper" in call("export_orchid", contributor_name="Test Contributor",
                                    output_dir=str(tmp_path / "out2"))[0]["error"]
    assert settled.exists()


@pytest.mark.parametrize("printed, kj, amount, per_kelvin", [
    ("kJ mol^-1", 1.0, "mol", False), ("J mol^-1", 1e-3, "mol", False), ("kJ/mol", 1.0, "mol", False),
    ("kcal/mole", 4.184, "mol", False), ("kJ/g-atom", 1.0, "atom", False), ("kJ/mol of atoms", 1.0, "atom", False),
    ("eV/atom", ox.EV_KJ_PER_MOL, "atom", False), ("kJ/mol f.u.", 1.0, "fu", False),
    ("J mol-1 K-1", 1e-3, "mol", True), ("J/(mol K)", 1e-3, "mol", True), ("J/K mol", 1e-3, "mol", True),
    ("cal/deg. mol.", 4.184e-3, "mol", True), ("cal/mol. deg.", 4.184e-3, "mol", True),
    ("J/g-atom K", 1e-3, "atom", True), ("Jmol-1K-1", 1e-3, "mol", True),
])
def test_printed_energy_and_entropy_units(printed, kj, amount, per_kelvin):
    eu = ox.parse_energy_unit(printed)
    assert eu is not None, printed
    assert eu.kj == pytest.approx(kj) and eu.amount == amount and eu.per_kelvin == per_kelvin


@pytest.mark.parametrize("printed", ["mV s mol^-1 x 10^-6", "eV", "eV/mol", "kJ", "kJ/mol/mol", "furlongs/mol"])
def test_what_is_not_an_energy_unit(printed):
    assert ox.parse_energy_unit(printed) is None


def test_an_entropy_unit_is_refused_for_an_enthalpy():
    rep = ox.export_rows([row(unit="J/mol K")], WHO)
    assert rep.skipped[0]["reasons"][0]["code"] == "unit_unrecognised"


def test_a_partial_enthalpy_in_kj_per_mole():
    st = {"temperature_printed": "1705 K", "reference_state": {"Fe": "liquid", "Mn": "liquid"},
          "composition": {"basis": "mole_fraction", "values": {"Mn": 0.2, "Fe": 0.8}}}
    r = alloy(property_code="PARTIAL_ENTHALPY", value="-3.5", value_printed="-3.5", unit="kJ mol^-1",
              phases=["liquid Fe-Mn"], state=st)
    rec = ox.export_rows([r], WHO).records[0]
    assert rec["value"] == -3.5 and rec["unit"] == "kJ/mol"
    assert rec["state"]["reference_state"] == {"FE": {"phase": "LIQUID"}, "MN": {"phase": "LIQUID"}}


def test_the_celsius_sign_as_one_character():
    assert ox.parse_temperature("650 \u2103") == pytest.approx(923.15)
    r = alloy(value="650", value_printed="650", unit="\u2103")
    assert ox.export_rows([r], WHO).records[0]["value"] == pytest.approx(923.15)


def test_a_pure_element_needs_no_stated_basis():
    st = {"temperature_printed": "1409 K", "unit_basis": "not stated", "reference_state": {"Fe": "bcc"}}
    r = row(system="Fe", property_code="HM_FORM", phases=["Fe"], unit="J mol^-1", value="13800",
            value_printed="13800", uncertainty_printed="", state=st)
    rec = ox.export_rows([r], WHO).records[0]
    assert rec["value"] == pytest.approx(13.8)
    alloy_row = {**r, "system": "Fe-Mn", "phases": ["liquid Fe-Mn"],
                 "state": {**st, "reference_state": {"Fe": "liquid", "Mn": "liquid"},
                           "composition": {"basis": "mole_fraction", "values": {"Fe": 0.5, "Mn": 0.5}}}}
    assert ox.export_rows([alloy_row], WHO).skipped[0]["reasons"][0]["code"] == "unit_basis_unstated"


def test_a_thousands_comma_only_in_a_paper_that_prints_decimal_points():
    st = {"temperature_printed": "298 K", "unit_basis": "per mole of atoms",
          "reference_state": {"C": "graphite", "Ta": "bcc"}}
    big = row(row=2, value="-1,971", value_printed="-1,971", unit="J/mol", state=st, uncertainty_printed="")
    rep = ox.export_rows([row(), big], WHO)   # row() prints 27.1, so this paper uses a decimal point
    assert [r["value"] for r in rep.records][1] == pytest.approx(-1.971)
    alone = ox.export_rows([big], WHO)
    assert alone.skipped[0]["reasons"][0]["code"] == "value_not_a_number"
    assert "decimal or a thousands comma" in alone.skipped[0]["reasons"][0]["text"]
    with pytest.raises(ox.Gap):
        ox.parse_value("2,5", True)


def test_a_composition_written_as_the_phase_is_a_gap():
    for label in ("Fe-0.95 at. pct Mn", "28.4 %at. Mn", "Fe-30 wt.% Ga"):
        rep = ox.export_rows([alloy(phases=[label, "gamma"])], WHO)
        assert rep.skipped[0]["reasons"][0]["code"] == "phase_is_a_composition", label
    assert ox.export_rows([alloy(phases=["\u03b3-Fe0.70Mn0.30", "alpha"])], WHO).records


def test_a_transition_of_one_substance_names_both_states():
    r = alloy(phases=["Mn3Ga"], system="Mn-Ga", state={"reaction": {"printed": "Curie", "type": "magnetic"}})
    rep = ox.export_rows([r], WHO)
    assert rep.skipped[0]["reasons"][0]["code"] == "reaction_phases"
    both = {**r, "phases": ["Mn3Ga (ferromagnetic)", "Mn3Ga (paramagnetic)"]}
    assert ox.export_rows([both], WHO).records


def fake_registry(root):
    d = root / "phases" / "systems"
    d.mkdir(parents=True)

    def model(name, comp=None):
        return {"phase_name": name, "stoichiometric": comp is not None, "composition": comp}

    phases = [{"models": [model("BCC_A2")]}, {"models": [model("FCC_A1"), model("A1_FCC")]},
              {"models": [model("LIQUID")]}, {"models": [model("FE3GA", {"FE": 3, "GA": 1})]},
              {"models": [model("FEGA3", {"FE": 1, "GA": 3})]}]
    (d / "FE-GA.json").write_text(json.dumps({"system": "FE-GA", "phases": phases}), encoding="utf-8")
    return root


def test_phase_labels_get_the_model_phase_orchid_would_give(tmp_path):
    reg = ox.PhaseRegistry(fake_registry(tmp_path), {"fe-ga": {"\u03b1": {"model_phase": "BCC_A2", "by": "Michael"},
                                                               "\u03b2": "SIGMA"}})

    def m(label):
        return reg.map("FE-GA", label)

    assert m("bcc") == "BCC_A2" and m("(fcc)") == "FCC_A1" and m("A1_FCC") == "A1_FCC" and m("fcc_a1") == "FCC_A1"
    assert m("liquid Fe-Ga") == "LIQUID" and m("L") == "LIQUID" and m("liquidus") is None
    assert m("Fe3Ga") == "FE3GA" and m("FeGa3") == "FEGA3" and m("Fe2Ga") is None
    assert m("\u03b1") == "BCC_A2"            # the user's decision
    assert m("\u03b2") is None                # a decision naming no phase of the registry maps nothing
    assert m("\u03b3") is None
    assert reg.map("GA-MN", "bcc") is None and reg.system("GA-MN") is None


def test_the_export_maps_phases_and_counts_what_is_left(tmp_path):
    reg = ox.PhaseRegistry(fake_registry(tmp_path))
    r = alloy(system="Fe-Ga", phases=["bcc", "\u03b3"],
              state={"composition": {"basis": "atomic_percent", "values": {"Ga": 10}, "printed": "Fe-10 Ga"},
                     "reaction": {"printed": "bcc to gamma", "type": "polymorphic"}})
    rep = ox.export_rows([r, alloy(system="Mn-Ga", row=2, phases=["\u03b2", "\u03b3"], state={
        "composition": {"basis": "atomic_percent", "values": {"Ga": 30}, "printed": "Mn-30 Ga"}})], WHO, reg)
    assert rep.records[0]["state"]["phases"] == [{"label": "bcc", "model_phase": "BCC_A2"}, {"label": "\u03b3"}]
    s = rep.summary()
    assert s["phase_labels_mapped"] == "1 of 4" and s["unmapped_phase_labels"] == {"FE-GA": {"\u03b3": 1}}
    assert s["systems_without_registry"] == ["GA-MN"]


def test_a_figure_value_is_held_apart_and_a_cited_one_goes_to_its_source(tmp_path):
    fig = {"figure": "Fig. 6", "at": "x = 0.25", "reading_uncertainty": 5, "how": "digitised"}
    measured = alloy(figure=fig, value="1150", value_printed="")
    cited = alloy(row=2, figure=fig, value="1160", value_printed="", value_type="cited", source="Smith 1990 [4]")
    rep = ox.export_rows([measured, cited], WHO)
    assert rep.records == [] and rep.summary()["figure_values_held"] == 1
    assert rep.figure_values[0]["record"]["value"] == 1150.0 and rep.figure_values[0]["figure"] == fig
    assert rep.skipped[0]["reasons"][0]["code"] == "figure_value_cited"
    out = ox.write(rep, tmp_path, "t")
    assert out["figure_values_held"] == 1
    assert json.loads((tmp_path / "t_figure_values.jsonl").read_text(encoding="utf-8"))["row"] == 1
    assert json.loads((tmp_path / "t.json").read_text(encoding="utf-8")) == {"records": []}


def test_phases_looked_for_and_not_found_are_reported(tmp_path):
    r = alloy(state={**alloy()["state"], "phases_not_observed": ["hexagonal phase"], "temperature_printed": "723 K"})
    rep = ox.export_rows([r], WHO)
    assert rep.records and "phases_not_observed" not in rep.records[0]["state"]
    assert rep.not_observed[0]["phases_not_observed"] == ["hexagonal phase"]
    ox.write(rep, tmp_path, "t")
    report = json.loads((tmp_path / "t_report.json").read_text(encoding="utf-8"))
    assert report["rows_with_phases_not_observed"] == 1 and report["phases_not_observed"][0]["row"] == 1


def test_orchid_validator_accepts_mapped_phases(tmp_path):
    if not TOOL.exists():
        pytest.skip("no orchid-data checkout")
    reg = ox.PhaseRegistry(ORCHID_DATA)
    r = alloy(phases=["bcc", "fcc"], quote="1030.4")
    rep = ox.export_rows([r], WHO, reg)
    assert rep.records[0]["state"]["phases"] == [{"label": "bcc", "model_phase": "BCC_A2"},
                                                 {"label": "fcc", "model_phase": "FCC_A1"}]
    out = ox.write(rep, tmp_path / "contributions" / "data", "test-b")
    res = subprocess.run([sys.executable, str(TOOL), "validate", out["records"], "--data", str(tmp_path),
                          "--release-data", str(ORCHID_DATA)],
                         capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert "0 error(s)" in res.stdout and "1 contributed value(s) converted" in res.stdout, res.stdout
    wrong = {"label": "bcc", "model_phase": "NOT_A_PHASE"}
    rec = {**rep.records[0], "state": {**rep.records[0]["state"], "phases": [wrong, {"label": "fcc"}]}}
    (tmp_path / "contributions" / "data" / "test-b.json").write_text(json.dumps({"records": [rec]}), encoding="utf-8")
    res = subprocess.run([sys.executable, str(TOOL), "validate", out["records"], "--data", str(tmp_path),
                          "--release-data", str(ORCHID_DATA)],
                         capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert "model_phase 'NOT_A_PHASE' is not a phase" in res.stdout, res.stdout


def file_one(project, r):
    from test_mcp import call
    keys, _ = call("pack", paper="T001")
    for k in (keys["key_A"], keys["key_B"]):
        assert "error" not in call("reader_write_rows", key=k, rows=[r])[0]
        assert call("reader_check", key=k)[0]["errors"] == 0
        assert call("reader_finish", key=k, status="done")[0]["errors"] == 0
    call("compare", paper="T001")
    settled = project / "settled.jsonl"
    settled.write_text(json.dumps(r) + "\n", encoding="utf-8")
    assert call("file_paper", paper="T001", output=str(settled), by="Opus")[0]["stage"] == "concluded"


def test_phase_labels_and_the_users_mapping_through_the_tools(project, tmp_path):
    from test_mcp import call
    from test_mcp import row as mrow
    reg = tmp_path / "orchid"
    (reg / "phases" / "systems").mkdir(parents=True)
    comp = {"SC": 1, "P": 1, "O": 4}
    phases = [{"models": [{"phase_name": n, "stoichiometric": True, "composition": comp}]}
              for n in ("SCPO4_XENOTIME", "SCPO4_MONAZITE")] + [{"models": [{"phase_name": "LIQUID"}]}]
    (reg / "phases" / "systems" / "O-P-SC.json").write_text(json.dumps({"phases": phases}), encoding="utf-8")
    state = {"temperature_printed": "975 K", "unit_basis": "per mole of formula unit",
             "reference_state": {"O": "gas", "P": "white phosphorus", "Sc": "hcp"}}
    file_one(project, mrow(1, property_code="HM_FORM", state=state, location="p.1 (212), Sec. 3", doi="10.0000/test"))
    out, _ = call("phase_labels", orchid_data=str(reg))
    # two registry compounds share the formula, so the label is the user's to decide
    assert out["unmapped"] == {"O-P-SC": {"labels": {"ScPO4": 1},
                                          "registry_phases": ["LIQUID", "SCPO4_MONAZITE", "SCPO4_XENOTIME"]}}
    bad, _ = call("map_phases", system="Sc-P-O", labels=["ScPO4"], model_phase="ZIRCON", by="Michael", words="x")
    assert "not a phase of the O-P-SC TDB files" in bad["error"]
    nobody, _ = call("map_phases", system="O-P-Sc", labels=["ScPO4"], model_phase="SCPO4_XENOTIME", by="", words="")
    assert "who decided" in nobody["error"]
    ok, _ = call("map_phases", system="O-P-Sc", labels=["ScPO4"], model_phase="scpo4_xenotime", by="Michael",
                 words="ScPO4 here is xenotime")
    assert ok["model_phase"] == "SCPO4_XENOTIME" and ok["labels_decided_in_system"] == 1
    saved = json.loads(Path(ok["file"]).read_text(encoding="utf-8"))["O-P-SC"]["ScPO4"]
    assert saved["by"] == "Michael" and saved["words"] == "ScPO4 here is xenotime"
    # the checkout is kept, so the next calls need no orchid_data
    assert call("phase_labels")[0]["mapped"] == {"O-P-SC": {"ScPO4": "SCPO4_XENOTIME"}}
    exp, _ = call("export_orchid", contributor_name="Test Contributor", output_dir=str(tmp_path / "out"))
    assert exp["phase_labels_mapped"] == "1 of 1" and "phase_mapping" not in exp
    rec = json.loads((tmp_path / "out" / "parallax-orchid-b.json").read_text(encoding="utf-8"))["records"][0]
    assert rec["state"]["phases"] == [{"label": "ScPO4", "model_phase": "SCPO4_XENOTIME"}]


def test_a_state_printed_on_another_page_names_that_page():
    p1 = "Specific heats were measured from 1.2 to 4.5 K in a helium cryostat. " * 4
    p3 = "Table I. Electronic coefficient gamma and Debye temperature of the alloys. " * 4
    paper = {"pages": [p1, "", p3], "raw": ""}
    on = lambda tp: checker.state_problems(row(state={"temperature_printed": tp}), paper, 3, "")  # noqa: E731
    assert on("1.2 to 4.5 K (p.1)") == []
    assert "number 1.2 is neither in the quote nor printed on p.3" in " ".join(on("1.2 to 4.5 K"))
    assert "printed on p.1" in " ".join(on("1.2 to 9.9 K (p.1)"))          # the named page is held to its numbers
    assert "which the paper does not have" in " ".join(on("1.2 to 4.5 K (p.7)"))
    # an increment or parameter row needs its range; "not printed" does not stand in for it
    assert checker.scope_problems({"value_type": "measured", "property_code": "NONE", "topic": "heat_capacity",
                                   "state": {"temperature_printed": "not printed"}}, "orchid_entries") != []
    assert checker.scope_problems({"value_type": "measured", "property_code": "NONE", "topic": "heat_capacity",
                                   "state": {"temperature_printed": "1.2 to 4.5 K (p.1)"}}, "orchid_entries") == []
    assert checker.scope_problems({"value_type": "cited", "property_code": "NONE", "topic": "heat_capacity",
                                   "state": {"temperature_printed": "not printed"}}, "orchid_entries") == []


@pytest.mark.parametrize("value_type, method, expected", [
    ("measured", "solution calorimetry", "experimental"),
    ("calculated", "CALPHAD calculation with Table III parameters", "model"),
    ("calculated", "", "model"),
    ("calculated", "DFT, VASP with PBE", "dft"),
    ("cited", "SGTE unary data", "model"),
    ("cited", "DTA measurements", "experimental"),
    ("cited", "calculated from measured EMF", "unspecified"),
    ("cited", "first-principles calculations", "dft"),
    ("cited", "", "unspecified"),
    ("cited", "not stated", "unspecified"),
])
def test_the_evidence_class_follows_the_value_type_and_method(value_type, method, expected):
    src = {} if value_type == "measured" else {"source": "Smith 1990 [4]"}
    rep = ox.export_rows([row(value_type=value_type, method=method, **src)], WHO)
    assert rep.records[0]["evidence_class"] == expected, rep.skipped


def labelled_registry(root):
    """A registry that files paper labels under its phases, as ORCHID's does (names of namespace "paper")."""
    d = root / "phases" / "systems"
    d.mkdir(parents=True)

    def phase(name, labels):
        return {"preferred_name": name, "models": [{"phase_name": name, "stoichiometric": False}],
                "names": [{"name": f"paper:{doi}:{label}", "namespace": "paper", "label": label}
                          for doi, label in labels]}

    phases = [phase("RHOMBOHEDRAL_A7", [("10.1/a", "(Bi)")]), phase("BINI_B81", [("10.1/b", "BiNi")]),
              phase("FCC_A1", [("10.1/a", "(Ni)"), ("10.1/b", "fcc(Ni)")]),
              phase("BI3NI", [("10.1/a", "\u03b2"), ("10.1/b", "NiBi3")]), phase("LIQUID", [("10.1/b", "\u03b2")])]
    (d / "BI-NI.json").write_text(json.dumps({"system": "BI-NI", "phases": phases}), encoding="utf-8")
    return root


def test_a_label_the_registry_files_under_one_phase_is_mapped(tmp_path):
    reg = ox.PhaseRegistry(labelled_registry(tmp_path))
    assert reg.map("BI-NI", "(Bi)") == "RHOMBOHEDRAL_A7"          # filed from another paper, one phase only
    assert reg.map("BI-NI", "BiNi") == "BINI_B81" and reg.map("BI-NI", "fcc(Ni)") == "FCC_A1"
    assert reg.map("BI-NI", "\u03b2") is None                      # two papers file it under two phases
    assert reg.map("BI-NI", "\u03b2", "10.1/A") == "BI3NI"         # this paper's own label decides
    assert reg.map("BI-NI", "\u03b2", "10.1/b") == "LIQUID"
    assert reg.map("BI-NI", "(Cu)") is None


def test_bi_ni_labels_map_with_orchids_own_registry():
    if not TOOL.exists():
        pytest.skip("no orchid-data checkout")
    reg = ox.PhaseRegistry(ORCHID_DATA)
    got = {label: reg.map("BI-NI", label) for label in ("(Bi)", "BiNi", "fcc(Ni)", "Liquid", "NiBi3")}
    assert got == {"(Bi)": "RHOMBOHEDRAL_A7", "BiNi": "BINI_B81", "fcc(Ni)": "FCC_A1", "Liquid": "LIQUID",
                   "NiBi3": "BI3NI"}


def invariant_composition(**kw):
    return alloy(system="Bi-Ni", property_code="PHASE_COMPOSITION", topic="composition", value="99.6",
                 value_printed="99.6", unit="at.% Bi", phases=["L", "(Bi)", "NiBi3"], location="p.5, Table IV",
                 quote="Eutectic 544.5 99.6", uncertainty_printed="0.1",
                 state={"temperature_printed": "544.5 K",
                        "phase_compositions": [{"phase": "L", "basis": "atomic_percent",
                                                "values": {"Bi": 99.6, "Ni": 0.4}}],
                        "reaction": {"printed": "L = (Bi) + NiBi3", "type": "eutectic"}}) | kw


def test_a_composition_of_an_invariant_point_is_exported_in_its_state():
    rep = ox.export_rows([invariant_composition()], WHO)
    assert rep.summary()["exported"] == 1, rep.skipped
    r = rep.records[0]
    assert "value" not in r and "unit" not in r and r["value_printed"] == "99.6"
    assert r["state"]["phase_compositions"] == [{"phase": "L", "composition": {"BI": 0.996, "NI": 0.004}}]
    assert r["state"]["temperature_K"] == 544.5
    assert "uncertainty" not in r and any("sigma_composition" in w["text"] for w in rep.warnings)
    st = invariant_composition()["state"]
    rep = ox.export_rows([invariant_composition(state={k: v for k, v in st.items() if k != "phase_compositions"})],
                         WHO)
    assert rep.skipped[0]["reasons"][0]["code"] == "composition_missing"


def test_the_cells_of_one_tie_line_are_one_datum():
    line = {"temperature_printed": "773 K",
            "phase_compositions": [{"phase": "αMn", "basis": "atomic_percent", "values": {"Mn": 99.1, "Ga": 0.9}},
                                   {"phase": "βMn", "basis": "atomic_percent", "values": {"Mn": 94.7, "Ga": 5.3}}]}
    cells = [alloy(system="Ga-Mn", property_code="PHASE_COMPOSITION", topic="composition", value=v,
                   value_printed=v, unit="at.% Mn", phases=[p], location="p.2, Table 1", quote=v,
                   uncertainty_printed="not printed", state=line, row=i)
             for i, (p, v) in enumerate((("αMn", "99.1"), ("βMn", "94.7")), 1)]
    rep = ox.export_rows(cells, WHO)
    assert len(rep.records) == 1, rep.skipped
    assert [p["label"] for p in rep.records[0]["state"]["phases"]] == ["αMn", "βMn"]
    assert [s["reasons"][0]["code"] for s in rep.skipped] == ["same_datum"]


def test_a_sentence_repeating_a_table_invariant_is_the_same_datum():
    def inv(**kw):
        return alloy(system="Ga-Mn", property_code="INVARIANT_TEMPERATURE", topic="phase_equilibrium", value="1040",
                     value_printed="1040", unit="°C", phases=["L", "δMn", "ε"], uncertainty_printed="not printed",
                     state={"reaction": {"printed": "L + δMn → ε", "type": "peritectic"}}) | kw
    text = inv(location="p.5", quote="temperature of 1040", row=1)
    table = inv(location="p.6, Table 4", quote="1040", row=2,
                state={"composition": {"basis": "atomic_percent", "values": {"Mn": 75.7, "Ga": 24.3}},
                       "reaction": {"printed": "L + δMn → ε", "type": "peritectic"}})
    other = inv(location="p.6, Table 4", quote="1040", row=3,
                state={"composition": {"basis": "atomic_percent", "values": {"Mn": 77.0, "Ga": 23.0}},
                       "reaction": {"printed": "L + δMn → ε", "type": "peritectic"}})
    rep = ox.export_rows([text, table, other], WHO)
    assert len(rep.records) == 2, rep.skipped
    assert all(r["state"].get("overall_composition") for r in rep.records)
    assert [(s["row"], s["reasons"][0]["code"]) for s in rep.skipped] == [(1, "same_datum")]


def test_orchid_validator_accepts_a_phase_composition(tmp_path):
    if not TOOL.exists():
        pytest.skip("no orchid-data checkout")
    rep = ox.export_rows([invariant_composition(doi="10.1007/s11664-015-4272-9")], WHO, ox.PhaseRegistry(ORCHID_DATA))
    assert len(rep.records) == 1, rep.skipped
    out = ox.write(rep, tmp_path / "contributions" / "data", "test-b")
    res = subprocess.run([sys.executable, str(TOOL), "validate", out["records"], "--data", str(tmp_path),
                          "--release-data", str(ORCHID_DATA)],
                         capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert "0 error(s)" in res.stdout and "1 contributed value(s) converted" in res.stdout, res.stdout
