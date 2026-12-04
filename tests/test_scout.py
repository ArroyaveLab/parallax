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


def test_the_report_shows_the_scout_and_the_users_decisions(project):
    def page():
        call("report")
        return (project / "report.html").read_text(encoding="utf-8")

    ks = three_readers(project)
    call("compare", paper="T001")
    assert "waiting for the scout" in page()   # a paper at the scout's stages has a label, no crash

    call("reader_finish", key=ks, status="done")
    call("filter_candidates", paper="T001")
    html = page()
    assert "The scout read 1 paper and listed 3 values: 1 is also in the pair's rows, 0 were decided" in html
    assert "<td>T001-S3</td><td>p.1</td><td>orthophosphates</td><td>calorimeter temperature</td>" in html

    settled = project / "settled.jsonl"
    settled.write_text(json.dumps(row(1)) + "\n", encoding="utf-8")
    call("file_paper", paper="T001", output=str(settled), by="Opus")
    assert "<td>waiting for the user's decisions</td>" in page()
    call("decide_candidates", candidates=["T001-S3"], decision="not_relevant", reason="a method setting",
         user_words="not a <material> property", by="Opus")
    call("decide_candidates", candidates=["T001-S2"], decision="relevant", user_words="yes, keep it", by="Opus")
    rule, _ = call("add_rule", title="Heat capacity in prose is a row.", text="Read it.", by="Opus",
                   candidates=["T001-S2"])
    html = page()
    assert "not a &lt;material&gt; property" in html and "<material>" not in html
    assert f"<td>relevant</td><td>yes, keep it</td><td></td><td>{rule['rule']}</td>" in html
    assert "<td>T001-S2</td>" in html and "2 were decided by the user, 0 wait for a decision" in html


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


def test_a_candidate_links_to_a_short_reader_quote_in_its_text_layer_line():
    """The first real paper: the scout quotes whole text-layer lines, a reader quotes the cell. None linked
    before (the ± read into the number, value_printed and value read as one number, short quotes never matched)."""
    from parallax import scout as sc

    def cand(n, vp, quote, page="p.3, Table 1"):
        return {"row": n, "value_printed": vp, "location": page, "quote": quote}

    def pair(n, vp, value, quote, page="p.3, Table 1, row 28.4, column TN"):
        return {"row": n, "value_printed": vp, "value": value, "location": page, "quote": quote}

    cands = [cand(1, "415 ± 5", "28.4\n0.0\n415 � 5\n3.22 � 0.29"),
             cand(2, "close to 8", "formations close to 8% [1], thus enabling the development of", "p.1, Intro"),
             cand(3, "2.51", "yields. DSmg; fcc\nm\n�48:9Mn� � 2:51 J=K:mol.", "p.3, Sec. 3.1"),
             cand(4, "359 ± 5", "27.3\n9.0\n359 � 5\n1.88 � 0.29")]
    rows_a = [pair(40, "415", "415", "415 ± 5"),
              pair(1, "close to 8", "8", "close to 8% [1]", "p.1, Introduction"),
              pair(16, "2.51", "2.51", "2:51 J=K:mol", "p.3, Sec. 3.1"),
              pair(41, "415", "415", "415 ± 5", "p.4, Table 2")]
    found = {c["row"]: c["covered_by"] for c in sc.match(cands, rows_a, [])}
    assert found == {1: ["A:40"], 2: ["A:1"], 3: ["A:16"], 4: []}


def test_a_short_quote_must_hold_two_words_to_count_as_inside():
    from parallax import scout as sc
    assert sc.value_number("415 ± 5") == "415" and sc.value_number("−2.05") == "-2.05"
    assert not sc.quotes_agree("5", "27.3 9.0 359 � 5 1.88")
    assert not sc.quotes_agree("15 5", "415 5")      # word for word, not a substring of a number


def test_a_one_cell_quote_is_found_in_the_scout_table_line():
    from parallax import scout as sc
    line = "Fe 1.7763 278.672 0.0107 25.826 0.0214 20.067"   # text layer prints each minus as 2
    assert sc.quotes_agree("25.826", line, "-5.826")
    assert sc.quotes_agree("1.7763", line, "1.7763")
    assert not sc.quotes_agree("25.826", line, "5.826")      # a 2 before a positive number is a digit
    assert not sc.quotes_agree("415", "27.3 415 5", "15")
    assert not sc.quotes_agree("0.0107", line, "1.7763")     # the cell must hold the number


def test_a_value_printed_as_a_word_is_a_candidate(project):
    ks, _ = call("pack_scout", paper="T001")
    k = ks["key_S"]
    call("reader_write_rows", key=k, rows=[srow(1, "LuPO4", "heat capacity", "zero", "J/(mol K)", SECOND)])
    lines = " ".join(call("reader_check", key=k)[0]["error_lines"])
    assert "holds no number" not in lines and "word zero of value_printed is not in the quote" in lines


def test_quotes_broken_at_different_lines_agree_around_the_number():
    """The scout's line ends where the reader's quote begins; three words in a row around the value agree."""
    from parallax import scout as sc
    assert sc.quotes_agree("about 63 nm. The inset shows the particle-size histogram with",
                           "average particle size is\nabout 63 nm", "63")
    assert sc.quotes_agree("patterns recorded at 723 K (tetragonal structure) and 873 K",
                           "and 873 K\n(hexagonal structure)", "873")
    # Three shared words that do not hold the value are not enough.
    assert not sc.quotes_agree("the sample at 873 K was cooled", "the sample at 723 K", "873")
