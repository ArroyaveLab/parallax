"""The first pass: ORCHID literature records read into rows, never changed, tied to their paper."""
import gzip
import hashlib
import json
import os
from pathlib import Path

import pytest

from parallax import first_pass as fp

DOI = "10.0000/test"
ORCHID_DATA = Path(os.environ.get("ORCHID_DATA", "orchid-data"))   # read at import, since conftest unsets it per test
RELEASE = ORCHID_DATA / "literature" / "orchid-literature.jsonl.gz"


def literature_record(**kw):
    """One record shaped as orchid-data's literature release prints it (see literature/SCHEMA.md)."""
    base = {"id": "ORC-TEST000001", "paper": f"doi:{DOI}", "paper_id": f"doi:{DOI}", "record_kind": "invariant_table",
            "locator": {"artifact": "table", "label": "3", "page": 4, "row": 1, "asset": f"doi:{DOI}/p4/tab-3"},
            "property": "INVARIANT_TEMPERATURE", "temperature_printed": "1 053 K", "temperature_K": 1053,
            "phases": [{"label": "(Ag)"}, {"label": "L"}], "system": "AG-AL",
            "phase_compositions": [{"phase": "(Ag)", "composition": {"AL": 0.178}, "composition_source": "printed"},
                                   {"phase": "L", "composition": {"AL": 0.212}, "composition_source": "printed"}]}
    return base | kw


def test_an_orchid_record_gives_its_printed_value_and_each_printed_composition():
    rows = fp.from_orchid([literature_record()], DOI)
    assert [r["property"] for r in rows] == ["INVARIANT_TEMPERATURE", "PHASE_COMPOSITION", "PHASE_COMPOSITION"]
    t = rows[0]
    assert t["page"] == 4 and t["location"] == "p.4, Table 3" and t["value_printed"] == "1 053 K"
    assert "1053" in t["numbers"], t["numbers"]            # the spaced thousands are read as one number
    assert t["material"] == "(Ag), L"
    # A table prints at.% where ORCHID stores the mole fraction; both spellings are kept.
    assert {"0.178", "17.8"} <= set(rows[1]["numbers"]), rows[1]["numbers"]


def test_a_running_text_record_keeps_its_quote_and_its_printed_value():
    r = literature_record(record_kind="running_text", property="OTHER", property_printed="transformation enthalpy",
                          locator={"artifact": "text_passage", "label": "page 10, passage 28", "page": 10},
                          quote="obtained from the evaluation for an alloy is 1 008J/g-atom.", value=1008.0,
                          unit="J/g-atom", phase_compositions=[], temperature_printed="875 K")
    (row,) = fp.from_orchid([r], DOI)
    assert row["location"] == "p.10, text" and row["quote"].startswith("obtained from")
    assert row["value_printed"] == "1008" and "transformation enthalpy" in row["property"]


def test_records_of_another_paper_are_refused_not_filtered_to_nothing():
    with pytest.raises(fp.FirstPassError, match="no ORCHID record of doi:10.9999/other"):
        fp.from_orchid([literature_record()], "10.9999/other")
    with pytest.raises(fp.FirstPassError, match="no DOI"):
        fp.from_orchid([literature_record()], "")


def test_a_systems_file_resolves_its_shared_artifacts():
    rec = literature_record(locator={"ref": "a1", "row": 2})
    obj = {"system": "AG-AL", "records": [rec], "artifacts": {"a1": {"artifact": "table", "label": "3", "page": 4}}}
    assert fp.kind_of(obj) == fp.ORCHID
    assert fp.from_orchid(obj, DOI)[0]["location"] == "p.4, Table 3"


def test_a_gzipped_jsonl_is_read_as_orchid_ships_it(tmp_path):
    path = tmp_path / "orchid-literature.jsonl.gz"
    with gzip.open(path, "wt", encoding="utf-8") as f:
        f.write(json.dumps(literature_record()) + "\n" + json.dumps(literature_record(paper="doi:10.1/x")) + "\n")
    kind, rows = fp.import_rows(path, DOI, "")
    assert kind == fp.ORCHID and len(rows) == 3


@pytest.mark.skipif(not RELEASE.exists(), reason="needs an orchid-data checkout (ORCHID_DATA)")
def test_real_orchid_release_records_import_for_one_paper():
    """Every record of one paper of the real release becomes rows, each on a page."""
    dump = RELEASE
    doi = "10.1016/j.calphad.2014.06.006"
    kind, rows = fp.import_rows(dump, doi, "")
    with gzip.open(dump, "rt", encoding="utf-8") as f:
        n = sum(1 for line in f if f'"doi:{doi}"' in line)
    assert kind == fp.ORCHID and len(rows) >= n > 0
    assert all(isinstance(r["page"], int) and r["page"] > 0 and r["numbers"] for r in rows if not r.get("figure"))


def test_an_unknown_file_is_refused(tmp_path):
    path = tmp_path / "x.json"
    path.write_text(json.dumps({"hello": 1}), encoding="utf-8")
    with pytest.raises(fp.FirstPassError, match="not an ORCHID record file"):
        fp.import_rows(path, DOI, "")


def test_the_input_file_is_never_changed(tmp_path):
    path = tmp_path / "records.jsonl"
    path.write_text(json.dumps(literature_record()) + "\n", encoding="utf-8")
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    fp.import_rows(path, DOI, "")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
