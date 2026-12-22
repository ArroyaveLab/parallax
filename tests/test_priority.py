"""The order of work: every row has a priority, and the values an assessment needs are settled before the rest."""
import pytest
from test_mcp import FILLER, SECOND, call, project, row  # noqa: F401  (project is the fixture)

from parallax import rows as checker

SETTING = "in sodium molybdate at 975 K"
assert SETTING in FILLER


@pytest.mark.parametrize("fields, want", [
    ({"property_code": "HM_FORM", "topic": "enthalpy_of_formation"}, 1),
    ({"property_code": "TRANSITION_TEMPERATURE", "topic": "transformation"}, 1),
    ({"property_code": "NONE", "topic": "solution_enthalpy"}, 1),          # drop solution: the measurement itself
    ({"property_code": "NONE", "topic": "surface_energetics"}, 1),         # a nanophase's surface enthalpy
    ({"topic": "enthalpy_of_formation"}, 1),                               # a settled row from before the codes
    ({"topic": "gibbs_energy", "value_type": "assessed_parameter"}, 1),
    ({"property_code": "LATTICE_A", "topic": "lattice_parameter"}, 2),
    ({"property_code": "BULK_MODULUS", "topic": "mechanical"}, 2),
    ({"topic": "thermal_expansion"}, 2),
    ({"topic": "density_or_microstructure", "quantity": "density of TaC"}, 2),
    ({"topic": "density_or_microstructure", "quantity": "mean grain size"}, 3),
    ({"topic": "mechanical", "quantity": "Vickers hardness"}, 3),
    ({"topic": "electrical"}, 3),
    ({"topic": "synthesis"}, 3),
    ({"topic": "enthalpy_of_formation", "value_type": "method_detail"}, 3),  # a calorimeter setting, not a value
    ({"property_code": "CPM", "topic": "heat_capacity", "value_type": "sample"}, 3),
    ({}, 3),
])
def test_the_priority_of_a_row(fields, want):
    assert checker.priority({"value_type": "measured", **fields}) == want


def test_priority_one_is_listed_and_settled_first(project):  # noqa: F811
    keys = call("pack", paper="T001")[0]
    # Planted so that priority 1 is not first in the comparison's own order (by page, then printed number):
    # -209.8 as a resistivity (3), 101.7 the heat capacity (1), 975 a calorimeter setting (3).
    resistivity = row(1, topic="electrical", quantity="planted as a resistivity")
    heat_capacity = row(2, value="101.7", quote=SECOND, unc="", topic="heat_capacity", unit="J/(mol K)",
                        phases=["LuPO4"], system="Lu-O-P", quantity="heat capacity")
    setting = row(1, value="975", quote=SETTING, unc="", topic="method", value_type="method_detail", unit="K",
                  quantity="calorimeter temperature")
    for k, rows in ((keys["key_A"], [resistivity, heat_capacity]), (keys["key_B"], [setting])):
        call("reader_write_rows", key=k, rows=rows)
        assert call("reader_finish", key=k, status="done")[0].get("errors") == 0
    compared = call("compare", paper="T001")[0]
    assert compared["by_priority"] == {"1": 1, "2": 0, "3": 2}, compared
    listed = call("items", paper="T001")[0]
    assert listed["open_by_priority"] == {"1": 1, "2": 0, "3": 2}
    assert [(i["priority"], i["value"]) for i in listed["items"]] == [(1, "101.7"), (3, "-209.8"), (3, "975")]
    first, later, last = (i["id"] for i in listed["items"])
    assert sorted([first, later, last]) != [first, later, last]      # the listing reordered them

    settle = dict(verdict="A", cause="reader_slip", basis="p.1 crop", by="Opus")
    refused = call("settle", item=later, **settle)[0]["error"]
    assert "priority 1 disagreements first" in refused and first in refused
    assert "priority 1 disagreements first" in call("settle_many", items=[later, last], **settle)[0]["error"]
    assert call("items", paper="T001")[0]["open_by_priority"]["3"] == 2          # nothing was recorded
    # Together with the priority 1 item, or after it, the others go through.
    assert call("settle_many", items=[first, later], **settle)[0]["settled"] == 2
    assert "error" not in call("settle", item=last, **settle)[0]
    # A second look at a settled item is never held back, even while a priority 1 item is open again.
    call("reopen", item=first, reason="look again", by="Opus")
    assert call("items", paper="T001")[0]["open_by_priority"]["1"] == 1
    assert "error" not in call("settle", item=later, **dict(settle, verdict="B"))[0]
