"""The three-way match: each sorting rule, and a planted wrong case for each check it must raise."""
from parallax import discovery as dv
from parallax import first_pass as fp

Q_SC = "in going from ScPO4 (-209.8 ± 1.0 kJ/mol) to LuPO4"
Q_LU = "The heat capacity of LuPO4 at 298 K is 101.7 J/(mol K), measured by DSC."
Q_T2 = "Table 2 ScPO4 415 ± 5 3.22 ± 0.29 LuPO4 437 ± 4 3.40 ± 0.31"


def s(n, material, prop, value, quote, location="p.1, text", **kw):
    return {"row": n, "material": material, "property": prop, "value_printed": value, "unit": "", "quote": quote,
            "location": location, **kw}


def f(ref, prop, material, printed, quote="", page=1, label="text"):
    return fp._row(ref, fp.ORCHID, page, label, prop, material, printed, quote=quote)


def kinds(res):
    return sorted(c["kind"] for c in res["checks"])


def test_three_readings_that_agree_need_nothing():
    res = dv.match([s(1, "ScPO4", "enthalpy of formation difference", "-209.8", Q_SC)],
                   [s(1, "ScPO4", "formation enthalpy", "-209.8 ± 1.0", Q_SC)],
                   [f("ORC-1", "HM_FORM", "ScPO4", "-209.8", Q_SC)], "T001")
    assert res["counts"]["cross_checked"] == 1 and res["checks"] == [] and res["finds"] == []
    assert res["lines"][0]["first_pass"] == ["ORC-1"] and res["lines"][0]["scouts"] == {"S1": 1, "S2": 1}


def test_a_table_value_without_a_quote_cross_checks_by_page_and_number():
    """An ORCHID table record has no quote; the page and number carry the match."""
    both = s(1, "LuPO4", "temperature", "437 ± 4", Q_T2, "p.1, Table 2")
    res = dv.match([both], [both], [f("t2/r3c2", "T (K)", "LuPO4", "437 ± 4", label="Table 2")], "T001")
    assert res["counts"]["cross_checked"] == 1 and not res["checks"]


def test_planted_wrong_first_pass_value_is_a_conflict():
    """ORCHID read 107.1 where the page prints 101.7: both scouts read 101.7 at the same sentence."""
    lu = s(2, "LuPO4", "heat capacity at 298 K", "101.7", Q_LU)
    res = dv.match([lu], [lu], [f("ORC-2", "CPM (heat capacity)", "LuPO4", "107.1", Q_LU)], "T001")
    (c,) = res["checks"]
    assert c["kind"] == "conflict" and c["value"] == "101.7" and c["other"] == "107.1"
    assert c["note"] == "both scouts read it so" and c["members"]["first_pass"] == ["ORC-2"]
    # The scouts' value is held by the conflict and reaches the user only if both values are printed.
    (n,) = res["finds"]
    assert n["held_by"] == c["id"]


def test_planted_scout_misreading_is_a_scout_conflict():
    """S2 reads 473 for the 437 of Table 2: same line, same property, another value."""
    a = s(1, "LuPO4", "temperature", "437 ± 4", Q_T2, "p.1, Table 2")
    b = s(1, "LuPO4", "temperature", "473 ± 4", Q_T2, "p.1, Table 2")
    res = dv.match([a], [b], [f("ORC-3", "TRANSITION_TEMPERATURE", "LuPO4", "437", label="Table 2")], "T001")
    (c,) = res["checks"]
    assert c["kind"] == "scout_conflict" and (c["value"], c["other"]) == ("437 ± 4", "473 ± 4")
    assert "the first pass holds 437" in c["note"]
    assert res["counts"]["cross_checked"] == 1 and res["finds"] == []   # the first pass agrees with S1


def test_planted_value_only_one_scout_lists_is_settled_before_the_user_sees_it():
    """S1 lists a value that is nowhere in the first pass and S2 did not list: a single_scout check holds it."""
    t = s(3, "orthophosphates", "calorimeter temperature", "975", "sodium molybdate at 975 K")
    res = dv.match([t], [], [], "T001")
    (c,) = res["checks"]
    (n,) = res["finds"]
    assert c["kind"] == "single_scout" and "listed by S1 only" in c["note"] and n["held_by"] == c["id"]
    assert dv.find_shown("single_scout", None) is None        # held until settled
    assert dv.find_shown("single_scout", "present") is True
    assert dv.find_shown("single_scout", "absent") is False   # an invented value never reaches the user


def test_a_value_both_scouts_list_and_the_first_pass_lacks_goes_straight_to_the_user():
    t = s(3, "orthophosphates", "calorimeter temperature", "975", "sodium molybdate at 975 K")
    res = dv.match([t], [t], [f("ORC-1", "HM_FORM", "ScPO4", "-209.8", Q_SC)], "T001")
    new = [n for n in res["finds"] if n["held_by"] is None]
    assert [n["value"] for n in new] == ["975"] and new[0]["scouts"] == ["S1", "S2"]


def test_planted_first_pass_value_neither_scout_lists_is_a_check():
    """A first-pass value no scout found is the cross-check failing the other way, so it is settled on the image."""
    res = dv.match([], [], [f("ORC-9", "TRANSITION_TEMPERATURE", "LuPO4", "1298", Q_LU)], "T001")
    (c,) = res["checks"]
    assert c["kind"] == "first_pass_only" and c["members"]["first_pass"] == ["ORC-9"]
    assert res["counts"]["first_pass_unlisted"] == 1


def test_the_same_number_in_another_table_is_not_a_cross_check():
    """Planted case. The first pass holds 437 in Table 3, the scouts read 437 in Table 2 of the same page."""
    a = s(1, "LuPO4", "temperature", "437", Q_T2, "p.1, Table 2")
    res = dv.match([a], [a], [f("ORC-4", "TRANSITION_TEMPERATURE", "LuPO4", "437", label="Table 3")], "T001")
    assert res["counts"]["cross_checked"] == 0
    assert kinds(res) == ["first_pass_only"]


def test_two_materials_of_one_table_are_two_places():
    """Planted case. ScPO4's 415 must not be called a conflict with LuPO4's 437 of the same table."""
    sc_ = s(1, "ScPO4", "temperature", "415", "", "p.1, Table 2")
    res = dv.match([sc_], [sc_], [f("t2/r2c2", "temperature", "LuPO4", "437", label="Table 2")], "T001")
    assert "conflict" not in kinds(res)
    assert sorted(kinds(res)) == ["first_pass_only"]


def test_a_conflict_needs_the_same_property():
    """Same sentence, another property. The 298 K of a heat capacity is not a conflict with its 101.7."""
    lu = s(2, "LuPO4", "heat capacity", "101.7", Q_LU)
    res = dv.match([lu], [lu], [f("ORC-5", "OTHER (measurement temperature)", "LuPO4", "298", Q_LU)], "T001")
    assert sorted(kinds(res)) == ["first_pass_only"] and res["finds"][0]["held_by"] is None


def test_orchid_codes_and_scout_words_name_one_property():
    assert dv.same_property("martensite start temperature", "TRANSITION_TEMPERATURE")
    assert dv.same_property("eutectic", "INVARIANT_TEMPERATURE")
    assert dv.same_property("enthalpy of formation", "HM_FORM")
    assert not dv.same_property("lattice parameter", "HM_FORM")
    assert dv.same_property("anything", "")   # a column with no header names no property


def test_figure_points_cross_check_within_their_reading_uncertainty():
    fig = {"figure": "Fig. 2", "at": "0.25", "reading_uncertainty": 0.3}
    sp = s(4, "Ti-Al", "enthalpy of mixing", "", "Fig. 2 Enthalpy of mixing", "p.1, Fig. 2, this work",
           figure=fig) | {"value": "-12.4"}
    first = fp._row("pt1", fp.ORCHID, 1, "Figure 2", "figure marker", "this work", "")
    first.update(value=-12.5, figure={"figure": "Figure 2", "at": 0.25, "reading_uncertainty": 0.05})
    res = dv.match([sp], [sp], [first], "T001")
    assert res["counts"]["cross_checked"] == 1
    far = dict(first, value=-14.0)                       # planted, another point of the figure
    assert dv.match([sp], [sp], [far], "T001")["counts"]["cross_checked"] == 0


def test_a_figure_only_row_is_not_a_value():
    seen = s(5, "", "", "figure only", "Fig. 1 Micrograph", "p.1, Fig. 1")
    res = dv.match([seen], [seen], [], "T001")
    assert res["lines"] == [] and res["checks"] == []


def test_findings_are_checked_against_the_kind():
    assert dv.finding_allowed("conflict", "first_pass") and not dv.finding_allowed("conflict", "present")
    assert dv.finding_allowed("scout_conflict", "S2") and not dv.finding_allowed("single_scout", "S1")
