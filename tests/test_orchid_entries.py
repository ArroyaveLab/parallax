"""The ORCHID-entries protocol: a project started from that profile takes coded printed values only, and a reader
accounts for every page, table and figure it wrote nothing for."""
import json
from pathlib import Path

import pytest
from test_figure_finish import figure_pdf, view
from test_mcp import QUOTE, SECOND, call, row

import parallax_mcp.server as srv
from parallax import config
from parallax import rows as checker
from parallax.project import PROFILES, ProjectError, create_project, reader_profiles

STATE = {"temperature_printed": "298 K", "unit_basis": "not stated"}


def new_project(**args):
    """call() takes the tool's name as `name`, which is also this tool's own argument."""
    res = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": "new_project", "arguments": args}})["result"]
    return json.loads(res["content"][0]["text"])


def entry(n=1, **kw):
    return row(n, value="101.7", quote=SECOND, unc="", topic="heat_capacity", phases=["LuPO4"], system="Lu-O-P",
               unit="J/(mol K)", quantity="heat capacity of LuPO4", property_code="CPM", state=STATE, **kw)


@pytest.fixture
def entries_project(tmp_path, monkeypatch):
    monkeypatch.setenv("PARALLAX_CONFIG", str(tmp_path / "settings" / "config.json"))
    monkeypatch.setattr(config, "suggested_location", lambda: tmp_path / "Downloads")
    monkeypatch.setattr(srv, "PROJECT", None)
    monkeypatch.setattr(srv, "CURRENT", None)
    pdf = figure_pdf(tmp_path / "Test_2001_Planted.pdf")
    made = new_project(name="Short", location=str(tmp_path / "Downloads"), profile="orchid_entries")
    assert "error" not in made, made
    assert call("add_paper", paper="T001", pdf=str(pdf), doi="10.0000/test", title="planted")[0]["pages"] == 3
    return tmp_path / "Downloads" / "Short"


def test_the_profile_is_bundled_and_marked():
    assert reader_profiles() == ["orchid_entries", "oxide_thermochemistry"]
    short = (PROFILES / "orchid_entries" / "PROMPT.md").read_text(encoding="utf-8")
    full = (PROFILES / "oxide_thermochemistry" / "PROMPT.md").read_text(encoding="utf-8")
    assert checker.prompt_scope(short) == "orchid_entries" and checker.prompt_scope(full) is None
    assert len(short) < len(full) / 4
    # Every ORCHID code is in the short prompt, and every example row is an entry.
    assert [c for c in checker.PROPERTY_CODES if c != "NONE" and f"`{c}`" not in short] == []
    examples = [json.loads(x) for x in
                (PROFILES / "orchid_entries" / "example_rows.jsonl").read_text(encoding="utf-8").splitlines()]
    assert examples and all(checker.scope_problems(r, "orchid_entries") == [] for r in examples)


def test_an_unknown_profile_and_a_profile_with_a_prompt_file_are_refused(tmp_path):
    with pytest.raises(ProjectError, match="no profile"):
        create_project(tmp_path, "P", profile="nothing")
    with pytest.raises(ProjectError, match="not both"):
        create_project(tmp_path, "P", tmp_path / "x.md", profile="orchid_entries")


def test_the_brief_carries_the_short_prompt_and_its_own_working_note(entries_project):
    k = call("pack", paper="T001")[0]["key_A"]
    first = call("reader_brief", key=k)[0]
    assert "ORCHID-entries protocol" in first["working_note"] and "every drop" not in first["working_note"]
    assert "parallax scope: orchid_entries" in call("reader_brief", key=k, part=2)[0]["text"]


def test_a_row_without_a_code_and_a_stray_none_are_refused(entries_project):
    k = call("pack", paper="T001")[0]["key_A"]
    uncoded = row(2)                                         # the full protocol's row, no property_code
    cycle_line = row(3, quote=QUOTE, property_code="NONE")   # a calorimetric value ORCHID has no code for: kept
    stray = row(4, quote=QUOTE, property_code="NONE", topic="electrical")
    call("reader_write_rows", key=k, rows=[entry(1), uncoded, cycle_line, stray])
    res = call("reader_check", key=k)[0]
    assert res["errors"] == 2, res
    lines = {int(x.split(":")[1].split()[0]): x for x in res["error_lines"]}
    assert "assessment values only" in lines[2] and "NONE is only for" in lines[4]
    assert 1 not in lines and 3 not in lines


def test_done_needs_every_page_viewed_and_every_silent_figure_named(entries_project):
    k = call("pack", paper="T001")[0]["key_A"]
    call("reader_write_rows", key=k, rows=[entry(1)])
    assert call("reader_check", key=k)[0]["errors"] == 0
    view(k, 1)
    err = call("reader_finish", key=k, status="done", note="")[0]["error"]
    assert "never viewed" in err and "p.2, p.3" in err
    assert "Fig. 1" in err and "Fig. 2" not in err          # p.3 only mentions another work's Fig. 2
    view(k, 2, 3)
    err = call("reader_finish", key=k, status="done", note="no figures of interest")[0]["error"]
    assert "never viewed" not in err and "Fig. 1" in err
    done = call("reader_finish", key=k, status="done", note="Fig. 1: schematic of the calorimeter")[0]
    assert done["status"] == "done" and done["errors"] == 0


def test_the_full_protocol_is_untouched_by_the_scope(tmp_path, monkeypatch):
    """The same uncoded row passes in a project on the full prompt, and its finish still asks for the figure row."""
    monkeypatch.setenv("PARALLAX_CONFIG", str(tmp_path / "settings" / "config.json"))
    monkeypatch.setattr(config, "suggested_location", lambda: tmp_path / "Downloads")
    monkeypatch.setattr(srv, "PROJECT", None)
    monkeypatch.setattr(srv, "CURRENT", None)
    pdf = figure_pdf(tmp_path / "Test_2001_Planted.pdf")
    assert "error" not in new_project(name="Full", location=str(tmp_path / "Downloads"))
    call("add_paper", paper="T001", pdf=str(pdf), doi="10.0000/test", title="planted")
    k = call("pack", paper="T001")[0]["key_A"]
    assert "every drop" in call("reader_brief", key=k)[0]["working_note"]
    call("reader_write_rows", key=k, rows=[row(1)])
    assert call("reader_check", key=k)[0]["errors"] == 0
    view(k, 1, 2, 3)
    assert "no row citing them" in call("reader_finish", key=k, status="done")[0]["error"]


def test_surface_energetics_is_kept_with_code_none():
    kept = {"property_code": "NONE", "topic": "surface_energetics", "value_type": "measured"}
    assert checker.scope_problems(kept, "orchid_entries") == []
    assert checker.scope_problems({**kept, "value_type": "sample"}, "orchid_entries")      # a BET setting is not one
    assert checker.scope_problems({**kept, "topic": "electrical"}, "orchid_entries")
    assert checker.scope_problems({**kept, "property_code": ""}, "orchid_entries")
    short = (PROFILES / "orchid_entries" / "PROMPT.md").read_text(encoding="utf-8")
    assert "| `surface_energetics` |" in short


def test_an_enthalpy_increment_from_0_k_is_kept_with_its_range():
    kept = {"property_code": "NONE", "topic": "enthalpy_increment", "value_type": "calculated",
            "state": {"temperature_printed": "0 to 298.15 K"}}
    assert checker.scope_problems(kept, "orchid_entries") == []
    no_range = checker.scope_problems({**kept, "state": {"temperature_printed": "not printed"}}, "orchid_entries")
    assert no_range and "temperature range" in no_range[0]
    short = (PROFILES / "orchid_entries" / "PROMPT.md").read_text(encoding="utf-8")
    assert "| `enthalpy_increment` |" in short and "`mole_percent`" in short


def test_a_dissociation_energy_is_kept_as_a_reaction_enthalpy():
    # O136 of the oxide campaign: rule 149 gave D0 the topic `other`, which this protocol refuses under NONE, so both
    # readers of a paper holding only D0 values could write nothing.
    d0 = {"property_code": "NONE", "topic": "enthalpy_of_formation", "value_type": "measured",
          "quantity": "dissociation energy D0 of YbO(g)"}
    assert checker.scope_problems(d0, "orchid_entries") == []
    assert checker.scope_problems({**d0, "topic": "other"}, "orchid_entries")
    short = (PROFILES / "orchid_entries" / "PROMPT.md").read_text(encoding="utf-8")
    assert "dissociation energy D~0~ of a gaseous molecule" in short
    full = (PROFILES / "oxide_thermochemistry" / "PROMPT.md").read_text(encoding="utf-8")
    assert "two D0 has topic `other`" not in full and "dissociation reaction: topic `enthalpy_of_formation`" in full


def test_a_reaction_entropy_is_kept_with_the_reaction_enthalpies():
    # Rule 149 named the heat and the equilibrium constant of a gas-phase exchange reaction under this protocol but not
    # its entropy, and topic `entropy` is for increments with a range, so a paper printing one could stall like O136.
    ds = {"property_code": "NONE", "topic": "enthalpy_of_formation", "value_type": "calculated",
          "quantity": "entropy of the exchange reaction Ce(g) + LaO(g) = La(g) + CeO(g)"}
    assert checker.scope_problems(ds, "orchid_entries") == []
    short = (PROFILES / "orchid_entries" / "PROMPT.md").read_text(encoding="utf-8")
    assert "the entropy of a reaction (an exchange" in short
    assert "never the entropy of a reaction (that is `enthalpy_of_formation`)" in short
    rules = Path(__file__).resolve().parents[1] / "local" / "rules" / "oxide_rules_verbatim.md"
    for f in (PROFILES / "oxide_thermochemistry" / "PROMPT.md", rules):
        assert "the heat and the entropy of such a\n     reaction have topic `enthalpy_of_formation`" in f.read_text(
            encoding="utf-8").replace("\r\n", "\n")
