"""The scout: a third reader for values nobody asked for, and the user's decision on each one."""
import json

import pytest
import test_mcp
from test_mcp import QUOTE, SECOND, brief, call, row, second_pdf

from parallax.state import Decision, Kind, Ledger, LedgerError

project = test_mcp.project   # the fixture of test_mcp, used here by name

CALORIMETRY = "measured by high temperature oxide melt solution calorimetry in sodium molybdate at 975 K"


def srow(n, material, prop, value, unit, quote, **kw):
    base = {"paper": "Test_2001_Planted", "ledger_id": "T001", "row": n, "material": material, "property": prop,
            "value_printed": value, "unit": unit, "source": "this work", "location": "p.1, text", "quote": quote,
            "image_checked": "p.1", "note": ""}
    return base | kw


def three_readers(project):
    """The pair reads one value; the scout lists that value, one the pair did not read, and one more."""
    keys, _ = call("pack", paper="T001")
    ks, _ = call("pack_scout", paper="T001")
    assert "error" not in ks, ks
    for k in (keys["key_A"], keys["key_B"]):
        call("reader_write_rows", key=k, rows=[row(1)])
        assert call("reader_finish", key=k, status="done")[0]["errors"] == 0
    rows = [srow(1, "ScPO4", "enthalpy of formation difference", "-209.8", "kJ/mol", QUOTE),
            srow(2, "LuPO4", "heat capacity at 298 K", "101.7", "J/(mol K)", SECOND),
            srow(3, "orthophosphates", "calorimeter temperature", "975", "K", CALORIMETRY)]
    call("reader_write_rows", key=ks["key_S"], rows=rows)
    return ks["key_S"]


def test_scout_gets_its_own_prompt_and_never_the_pairs(project):
    ks, _ = call("pack_scout", paper="T001")
    b = brief(ks["key_S"])
    assert "scout" in b["prompt"].lower() and "Copy exactly" not in b["prompt"]
    assert "property of a material" in b["prompt"]


def test_the_check_holds_a_candidate_to_the_page(project):
    ks, _ = call("pack_scout", paper="T001")
    k = ks["key_S"]
    bad = [srow(1, "LuPO4", "heat capacity", "101.7", "J/(mol K)",
                "The heat capacity of LuPO4 is retyped here, not on the page"),
           srow(2, "LuPO4", "heat capacity", "199.9", "J/(mol K)", SECOND),
           srow(3, "LuPO4", "heat capacity", "", "J/(mol K)", SECOND)]
    call("reader_write_rows", key=k, rows=bad)
    chk, _ = call("reader_check", key=k)
    lines = " ".join(chk["error_lines"])
    assert chk["errors"] == 3, chk
    assert "quote not found" in lines and "199.9 of value_printed is not in the quote" in lines
    assert "missing value_printed" in lines
    assert "errors" in call("reader_finish", key=k, status="done")[0]["error"]


def test_a_paper_waits_for_the_scout_then_the_user(project):
    ks = three_readers(project)
    call("compare", paper="T001")
    st = call("status")[0]["rows"][0]
    assert st["stage"] == "scouting" and st["next"] == "waiting for the scout"
    assert "needs both" not in call("filter_candidates", paper="T001")[0].get("error", "")
    assert call("reader_finish", key=ks, status="done")[0]["errors"] == 0
    assert call("status")[0]["rows"][0]["next"].startswith("filter the scout's candidates")

    out, _ = call("filter_candidates", paper="T001")
    assert out == {"paper": "T001", "candidates": 3, "covered": 1, "open": 2}
    groups = call("candidates", paper="T001")[0]
    assert [g["property"] for g in groups["groups"]] == ["calorimeter temperature", "heat capacity at 298 k"]
    assert groups["open"] == 2
    covered = call("candidates", paper="T001", include_covered=True)[0]["groups"]
    linked = [c for g in covered for c in g["candidates"] if c["covered_by"]]
    assert linked[0]["covered_by"] == ["A:1", "B:1"]   # shown to the user, not hidden

    settled = project / "settled.jsonl"
    settled.write_text(json.dumps(row(1)) + "\n", encoding="utf-8")
    assert call("file_paper", paper="T001", output=str(settled), by="Opus")[0]["stage"] == "deciding"
    assert "the user decides 2 scout candidates" in call("status")[0]["rows"][0]["next"]


def test_only_the_users_words_decide_and_nothing_drops_without_them(project):
    ks = three_readers(project)
    call("compare", paper="T001")
    call("reader_finish", key=ks, status="done")
    call("filter_candidates", paper="T001")
    settled = project / "settled.jsonl"
    settled.write_text(json.dumps(row(1)) + "\n", encoding="utf-8")
    call("file_paper", paper="T001", output=str(settled), by="Opus")

    no_words = call("decide_candidates", candidates=["T001-S2"], decision="relevant", user_words=" ", by="Opus")[0]
    assert "user's own words" in no_words["error"]
    no_reason = call("decide_candidates", candidates=["T001-S3"], decision="not_relevant",
                     user_words="no, skip it", by="Opus")[0]
    assert "needs reason" in no_reason["error"]
    assert call("status")[0]["rows"][0]["stage"] == "deciding"

    # unsure keeps a candidate open
    call("decide_candidates", candidates=["T001-S3"], decision="unsure", user_words="not sure yet", by="Opus")
    assert call("candidates", paper="T001")[0]["open"] == 2

    call("decide_candidates", candidates=["T001-S3"], decision="not_relevant", reason="a method setting",
         user_words="not a material property, drop it", by="Opus")
    call("decide_candidates", candidates=["T001-S2"], decision="relevant", user_words="yes, heat capacity matters",
         by="Opus")
    st = call("status")[0]["rows"][0]
    assert st["stage"] == "deciding" and "add a rule" in st["next"]

    # a relevant value ends in a rule for the pair, through the refining loop
    rule, _ = call("add_rule", title="Heat capacity printed in prose is a row.", text="Read it even outside a table.",
                   by="Opus", candidates=["T001-S2"])
    assert rule["rule"] >= 3
    assert call("status", include_closed=True)[0]["rows"][0]["stage"] == "concluded"

    # the decisions, the user's words and the rule are on file, and nothing was removed
    written = [json.loads(x) for x in (project / "scout" / "T001.jsonl").read_text(encoding="utf-8").splitlines()]
    by_id = {w["candidate"]: w for w in written}
    assert set(by_id) == {"T001-S1", "T001-S2", "T001-S3"}
    assert by_id["T001-S3"]["decision"] == "not_relevant"
    assert by_id["T001-S3"]["user_words"].startswith("not a material")
    assert by_id["T001-S2"]["rule"] == str(rule["rule"])
    assert by_id["T001-S1"]["covered_by"] == ["A:1", "B:1"]


def test_a_wrong_match_can_be_uncovered_by_the_user(project):
    ks = three_readers(project)
    call("compare", paper="T001")
    call("reader_finish", key=ks, status="done")
    call("filter_candidates", paper="T001")
    assert "nothing to uncover" in call("decide_candidates", candidates=["T001-S2"], decision="not_covered",
                                        user_words="x", by="Opus")[0]["error"]
    call("decide_candidates", candidates=["T001-S1"], decision="not_covered", user_words="that is another value",
         by="Opus")
    assert call("candidates", paper="T001")[0]["open"] == 3


def test_scoreboard_counts_what_the_scout_found(project):
    ks = three_readers(project)
    call("compare", paper="T001")
    call("reader_finish", key=ks, status="done")
    call("filter_candidates", paper="T001")
    call("decide_candidates", candidates=["T001-S2"], decision="relevant", user_words="yes", by="Opus")
    sb = call("scoreboard")[0]["rounds"][0]
    assert sb["scout"]["candidates"] == 3 and sb["scout"]["covered"] == 1
    assert sb["scout"]["relevant"] == 1 and sb["scout"]["undecided"] == 1
    assert sb["scout"]["relevant_share"] == round(1 / sb["lines"], 4)


def test_the_next_paper_waits_for_the_decisions(project, tmp_path):
    ks = three_readers(project)
    call("compare", paper="T001")
    call("reader_finish", key=ks, status="done")
    call("filter_candidates", paper="T001")
    settled = project / "settled.jsonl"
    settled.write_text(json.dumps(row(1)) + "\n", encoding="utf-8")
    call("file_paper", paper="T001", output=str(settled), by="Opus")
    call("add_paper", paper="T002", pdf=str(second_pdf(tmp_path)), doi="10.0000/test", title="planted")
    blocked = call("pack", paper="T002")[0]
    assert "write the rules" in blocked["error"] and "decides 2 scout candidates" in blocked["error"]


def test_papers_without_a_scout_are_unchanged(project):
    keys, _ = call("pack", paper="T001")
    for k in (keys["key_A"], keys["key_B"]):
        call("reader_write_rows", key=k, rows=[row(1)])
        call("reader_finish", key=k, status="done")
    call("compare", paper="T001")
    assert call("status")[0]["rows"][0]["stage"] == "ready_to_file"


def test_ledger_refuses_candidates_out_of_order(tmp_path):
    lg = Ledger(tmp_path / "ledger.jsonl")
    lg.record(Kind.LISTED, "P1", "x")
    with pytest.raises(LedgerError, match="returned without being packed"):
        lg.record(Kind.SCOUT_RETURNED, "P1", "scout", status="done", errors=0)
    lg.record(Kind.SCOUT_PACKED, "P1", "parallax", prompt_version="v")
    with pytest.raises(LedgerError, match="0 errors"):
        lg.record(Kind.CANDIDATES_FILTERED, "P1", "parallax", candidates=[])
    assert Decision("relevant") is Decision.RELEVANT
