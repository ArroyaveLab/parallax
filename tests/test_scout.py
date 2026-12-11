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


def test_a_scan_row_needs_no_quote_when_it_says_why(project):
    """F047: a scan's text layer holds only the journal header, so every scout row failed "missing quote"."""
    ks, _ = call("pack_scout", paper="T001")
    k = ks["key_S"]
    why = "the page is a scan; its text layer holds only the journal header"
    rows = [srow(1, "LuPO4", "heat capacity", "101.7", "J/(mol K)", "") | {"quote_unusable": why},
            srow(2, "LuPO4", "heat capacity", "101.7", "J/(mol K)", "")]
    call("reader_write_rows", key=k, rows=rows)
    chk, _ = call("reader_check", key=k)
    assert chk["errors"] == 1 and "missing quote" in " ".join(chk["error_lines"]), chk
    assert not any(":1 " in x for x in chk["error_lines"])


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
    assert out == {"paper": "T001", "candidates": 3, "covered": 1, "open": 2,
                   "covered_by_kind": {"by_quote_and_number": 1}}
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
    """F034, the first real paper: the scout quotes whole text-layer lines, a reader quotes the cell. None linked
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
    """F066: the scout's line ends where the reader's quote begins; three words in a row around the value agree."""
    from parallax import scout as sc
    assert sc.quotes_agree("about 63 nm. The inset shows the particle-size histogram with",
                           "average particle size is\nabout 63 nm", "63")
    assert sc.quotes_agree("patterns recorded at 723 K (tetragonal structure) and 873 K",
                           "and 873 K\n(hexagonal structure)", "873")
    # Three shared words that do not hold the value are not enough.
    assert not sc.quotes_agree("the sample at 873 K was cooled", "the sample at 723 K", "873")


def _digitised(y_pixel, figure="Fig. 1", x_pixel=300):
    from parallax import figures
    p = figures.digitise(1, 2.0, None, [[100, 300], [500, 500]], [[400, 0], [100, 30]], [[x_pixel, y_pixel]],
                         figure=figure, x_label="T")[0]
    return p["y"], {**p["figure_for_y"], "at": p["figure_for_y"]["at"] + " K"}


def test_the_scout_reads_figures_and_is_told_to(project):
    ks, _ = call("pack_scout", paper="T001")
    prompt = brief(ks["key_S"])["prompt"]
    assert "Do not read numbers off a plot" not in prompt
    assert "reader_digitise" in prompt and "every data marker" in prompt


def test_a_figure_candidate_is_checked_against_its_calibration(project):
    ks, _ = call("pack_scout", paper="T001")
    k = ks["key_S"]
    y, fig = _digitised(250)
    good = srow(1, "LuPO4", "heat capacity", "", "J/(mol K)", SECOND, figure=fig,
                location="p.1, Fig. 1, LuPO4") | {"value": y}
    off = good | {"row": 2, "value": "17.5"}
    printed = good | {"row": 3, "value_printed": "15"}
    stray = srow(4, "LuPO4", "heat capacity", "101.7", "J/(mol K)", SECOND) | {"value": "101.7"}
    call("reader_write_rows", key=k, rows=[good, off, printed, stray])
    chk, _ = call("reader_check", key=k)
    lines = chk["error_lines"]
    assert chk["errors"] == 3, chk
    assert not any(":1 " in x for x in lines)
    assert "not what the calibration gives" in " ".join(lines)
    assert "value_printed empty" in " ".join(lines)
    assert "value is only for a value read off a figure" in " ".join(lines)


def test_a_figure_candidate_is_covered_only_by_the_same_point():
    from parallax import scout as sc
    y, fig = _digitised(250)                      # T = 400 K, y = 15.00 +/- 0.87
    far, fig_far = _digitised(220)                # y = 18.0, outside the two uncertainties
    _, fig_other = _digitised(250, figure="Fig. 2")
    _, fig_elsewhere = _digitised(250, x_pixel=420)   # same y, T = 460 K

    def r(n, value, f, loc="p.1, Fig. 1, LuPO4"):
        return {"row": n, "value_printed": "", "value": value, "location": loc, "quote": "caption", "figure": f}

    cand = r(1, y, fig)
    rows_a = [r(5, "15.4", fig), r(6, far, fig_far), r(7, y, fig_other, "p.1, Fig. 2, LuPO4"), r(8, y, fig_elsewhere),
              r(9, y, fig, "p.2, Fig. 1, LuPO4")]
    rows_b = [{"row": 3, "value_printed": "15", "value": "15", "location": "p.1, Fig. 1", "quote": "caption"}]
    assert sc.match([cand], rows_a, rows_b)[0]["covered_by"] == ["A:5"]
    assert "read off Fig. 1" in sc.shown_value(cand)


def test_a_partial_scout_is_reopened_with_its_rows_and_its_task(project):
    ks = three_readers(project)
    assert call("reader_finish", key=ks, status="partial", note="p.1 left after the second sentence")[0]["errors"] == 0
    assert call("status")[0]["rows"][0]["next"].endswith("; reopen the scout (partial reading; no volume limit, it "
                                                         "reads to the end)")
    call("compare", paper="T001")
    assert call("status")[0]["rows"][0]["next"].startswith("reopen the scout (partial")
    assert "the scout of T001 finished partial" in call("filter_candidates", paper="T001")[0]["error"]

    reason = "the pair has more on p.1"   # for the ledger only
    task = "Read p.1 to its last line."
    out = call("reopen_reading", paper="T001", reader="S", reason=reason, by="Opus", task=task)[0]
    k2 = out["key_S"]
    assert k2 != ks and out["stage"] == "scouting"
    assert "no packet opens" in call("reader_brief", key=ks)[0]["error"]
    b = brief(k2)
    assert b["task"] == task and b["rows_in_file"] == 3 and b["finished"] is None
    assert b["your_earlier_note"] == "p.1 left after the second sentence" and reason not in json.dumps(b)
    assert "scout" in b["prompt"].lower()                               # still the scout's own prompt
    lg = Ledger(project / "ledger.jsonl")                               # replayed from the file alone
    assert lg.paper("T001").reopen_task == {"S": task} and lg.paper("T001").scout_returned is None
    assert call("status")[0]["rows"][0]["next"] == "waiting for the scout"

    call("reader_finish", key=k2, status="done")
    assert call("filter_candidates", paper="T001")[0]["candidates"] == 3   # the rows were kept
    events = [json.loads(x) for x in (project / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    (ev,) = [e for e in events if e["kind"] == "reading_reopened"]
    assert ev["reader"] == "S" and ev["task"] == task and ev["reason"] == reason


def test_a_scout_that_stopped_unfinished_resumes_by_page(project):
    ks = three_readers(project)    # the scout wrote its rows and never finished
    k2 = call("reopen_reading", paper="T001", reader="S", reason="its session ended", by="Opus")[0]["key_S"]
    b = brief(k2)
    assert "Rows by page: p.1 (3)" in b["your_earlier_note"] and "task" not in b
    assert call("reader_read_rows", key=k2)[0]["total"] == 3 and ks != k2


def test_the_scout_is_reopened_after_filtering_only_until_a_decision(project):
    ks = three_readers(project)
    call("compare", paper="T001")
    call("reader_finish", key=ks, status="done")
    call("filter_candidates", paper="T001")
    k2 = call("reopen_reading", paper="T001", reader="S", reason="read the figures", by="Opus")[0]["key_S"]
    assert Ledger(project / "ledger.jsonl").paper("T001").candidates is None   # filtered again when it is done
    assert "0 errors" in call("filter_candidates", paper="T001")[0]["error"]
    call("reader_finish", key=k2, status="done")
    assert call("filter_candidates", paper="T001")[0]["candidates"] == 3

    call("decide_candidates", candidates=["T001-S2"], decision="relevant", user_words="yes", by="Opus")
    refused = call("reopen_reading", paper="T001", reader="S", reason="again", by="Opus")[0]["error"]
    assert "the user decided" in refused
    assert call("reader_brief", key=k2)[0]["finished"] == "done"   # the refusal changed nothing


def test_the_scout_cannot_be_reopened_before_it_is_packed(project):
    call("pack", paper="T001")
    assert "not packed" in call("reopen_reading", paper="T001", reader="S", reason="r", by="Opus")[0]["error"]


def test_the_volume_rule_defers_to_the_trend_line_rule(project):
    """Scouts read the no-volume-limit line as every marker of every figure and skipped the trend-line rule (46 extra
    candidates on one paper); the line now keeps the limit for tables and markers read one by one."""
    from pathlib import Path
    ks, _ = call("pack_scout", paper="T001")
    prompt = " ".join(brief(ks["key_S"])["prompt"].split())
    assert "There is no volume limit" in prompt and "read as a trend line" in prompt
    assert "every marker of every figure is its own row" not in prompt
    assert "a series read as a trend line is read as the figures paragraph above says" in prompt
    agents = Path(__file__).resolve().parents[1] / ".claude" / "agents"
    for name in ("parallax-scout.md", "parallax-reader.md"):
        text = " ".join((agents / name).read_text(encoding="utf-8").split())
        assert "every data marker of every series is its own row" not in text, name
        assert "every data marker of a series read marker by marker is its own row" in text, name


# ---------------------------------------------------------------- linking by page and numbers when no quote agrees
CAPTION = "Transformation temperatures determined from DSC curves."
NO_TEXT = "text layer of Table 2 lacks the numbers; only caption text present, values read from image"


def _cand(n, vp, quote=CAPTION, page="p.4, Table 2", **kw):
    return {"row": n, "material": kw.pop("material", ""), "property": kw.pop("prop", ""), "value_printed": vp,
            "location": page, "quote": quote, **kw}


def _pair(n, vp, page="p.4, Table 2", quote="", value=None, **kw):
    return {"row": n, "value_printed": vp, "value": vp if value is None else value, "location": page,
            "quote": quote, **kw}


def _link(cands, rows_a, rows_b=()):
    from parallax import scout as sc
    return {c["row"]: (sorted(c["covered_by"]), c["match_kind"]) for c in sc.match(cands, list(rows_a), list(rows_b))}


def test_a_table_with_no_text_layer_links_by_page_and_number():
    """F014 Table 2: no cell is in the text layer, so neither quote can agree; page, number and alloy do."""
    state = lambda x: {"composition": {"basis": "atomic_percent", "values": {"Mn": x}, "printed": f"{x} at.% Mn"}}  # noqa: E731
    rows_a = [_pair(181, "921", conditions="alloy 95.1 at.% Mn", state=state(95.1),
                    quote_unusable="Table 2 cells are not in the text layer"),
              _pair(190, "921", conditions="alloy 89.6 at.% Mn", state=state(89.6))]   # another alloy, same number
    rows_b = [_pair(204, "921", conditions="alloy 95.1 at.% Mn; betaMn -> betaMn + gammaMn", state=state(95.1))]
    cands = [_cand(63, "921", material="Mn-Ga alloy 95.1 at.% Mn", quote_unusable=NO_TEXT),
             _cand(64, "934", material="Mn-Ga alloy 95.1 at.% Mn", quote_unusable=NO_TEXT),     # nobody read 934
             _cand(65, "921", material="Mn-Ga alloy 72.4 at.% Mn", quote_unusable=NO_TEXT)]     # no such alloy row
    assert _link(cands, rows_a, rows_b) == {63: (["A:181", "B:204"], "by_page_and_numbers"), 64: ([], ""),
                                            65: ([], "")}


def test_one_number_per_cell_links_to_a_row_per_table_line_and_back():
    """P004 Table 4: the pair wrote "45 | 31 | 24" or "45, 31, 24" for a line, the scout one candidate per element."""
    rows_a = [_pair(437, "45 | 31 | 24", page="p.8, Table 4, reaction 1, phase L"),
              _pair(438, "~34 | ~63 | <3", page="p.8, Table 4, reaction 1, phase TiB2")]
    rows_b = [_pair(315, "45, 31, 24", page="p.8, Table 4, e2(max), L", value="Ti 45, B 31, C 24")]
    garbled = "Table 4 \nComparison \nof Experimental \nwith Calculated \nData"
    cands = [_cand(236, "45", garbled, "p.8, Table 4", material="L in e2(max) L <-> TiB2 + TiC1-x"),
             _cand(238, "24", garbled, "p.8, Table 4", material="L in e2(max) L <-> TiB2 + TiC1-x"),
             _cand(244, "~34", garbled, "p.8, Table 4", material="TiB2 in e2(max)"),
             _cand(245, "34", garbled, "p.8, Table 4", material="TiB2 in e2(max)"),     # "~34" is printed, not 34
             _cand(246, "<3", garbled, "p.8, Table 4", material="TiB2 in e2(max)")]
    assert _link(cands, rows_a, rows_b) == {236: (["A:437", "B:315"], "by_page_and_numbers"),
                                            238: (["A:437", "B:315"], "by_page_and_numbers"),
                                            244: (["A:438"], "by_page_and_numbers"), 245: ([], ""),
                                            246: (["A:438"], "by_page_and_numbers")}
    # The reverse: the scout wrote the line, the pair one row per element.
    per_cell = [_pair(1, "29"), _pair(2, "37"), _pair(3, "34")]
    assert _link([_cand(9, "29 | 37 | 34")], per_cell) == {9: (["A:1", "A:2", "A:3"], "by_page_and_numbers")}


def test_two_readings_of_one_line_that_disagree_stay_open():
    """A row that shares the line's numbers but holds one the candidate lacks is the same line read otherwise."""
    rows = [_pair(1, "29 | 37 | 35"), _pair(2, "34", page="p.4, Table 3")]
    assert _link([_cand(9, "29 | 37 | 34")], rows) == {9: ([], "")}


GIBBS = "369 519.198 - 2553.9505 T + 342.059267 T ln(T) + 1.2457117 x 10^-5 T^3 - 67 034 516 T^-1"


def test_a_whole_function_links_to_one_row_per_coefficient():
    """Rule 10: the pair writes each coefficient of a Gibbs function as its own row, the scout the function."""
    coefficients = [_pair(1, "369519.198", page="p.9, Table 6"), _pair(2, "-2553.9505", page="p.9, Table 6"),
                    _pair(3, "342.059267", page="p.9, Table 6"),
                    _pair(4, "1.2457117 x 10^-5", page="p.9, Table 6", value="1.2457117E-05"),
                    _pair(5, "-67 034 516", page="p.9, Table 6", value="-67034516")]
    linked = _link([_cand(482, GIBBS, "Table 6 \nThermodynamic Data", "p.9, Table 6")], coefficients)
    assert linked == {482: (["A:1", "A:2", "A:3", "A:4", "A:5"], "by_page_and_numbers")}
    # P004 S498: a reader also wrote the whole function, without carets; the same line, not a disagreement.
    whole = _pair(6, GIBBS.replace("^", ""), page="p.9, Table 6")
    assert _link([_cand(482, GIBBS, "Table 6", "p.9, Table 6")], [whole]) == {482: (["A:6"], "by_page_and_numbers")}
    # One coefficient not read by the pair leaves the function open.
    assert _link([_cand(482, GIBBS, "Table 6", "p.9, Table 6")], coefficients[:2] + coefficients[3:]) == \
        {482: ([], "")}


def test_a_function_beside_a_segment_sharing_its_coefficients_links_to_its_own_row():
    """P004 S494: the next temperature segment of beta-B repeats three coefficients; it is another line, not a reading
    of this one, so the row holding the whole function links it."""
    seg1 = "-7735.284 + 107.111864 T - 15.6641 T ln(T) - 0.006864515 T^2 + 6.18878 x 10^-7 T^3 + 370 843 T^-1"
    seg2 = "40 723.275 + 86 843839 T - 15.6641 T ln(T) - 0.006864515 T^2 + 6.18878 x 10^-7 T^3 + 370 843 T^-1"
    rows = [_pair(552, seg2, page="p.9, Table 6"), _pair(551, seg1, page="p.9, Table 6")]
    linked = _link([_cand(494, seg1, "Table 6", "p.9, Table 6")], rows)
    assert linked == {494: (["A:551", "A:552"], "by_page_and_numbers")}
    # Without the row of the whole function, numbers gathered from rows beside a disagreeing line stay open.
    parts = [_pair(1, "-7735.284", page="p.9, Table 6"), _pair(2, "107.111864", page="p.9, Table 6")]
    assert _link([_cand(494, seg1, "Table 6", "p.9, Table 6")], [rows[0]] + parts) == {494: ([], "")}


def test_a_garbled_text_layer_links_by_page_and_number():
    """The scout copied the text layer as it is (I0 for 10, a tilde for the minus); the reader wrote the page."""
    rows = [_pair(116, "-70950", page="p.4, Thermodynamic information", quote="ΔH298(NbC) = −70 950 (±4%)",
                  uncertainty_printed="4%")]
    cand = _cand(116, "-70950(±4%)", "~OH298(NbC)= -70950(±4", "p.4, Thermodynamic information")
    garbled_exp = _cand(5, "2.51 x 10^-3", "2:5I x I0~3 J K-I", "p.4, Thermodynamic information")
    rows.append(_pair(7, "2.51 × 10^-3", page="p.4, Thermodynamic information", value="2.51E-3",
                      quote="2.51 × 10−3 J K−1"))
    assert _link([cand, garbled_exp], rows) == {116: (["A:116"], "by_page_and_numbers"),
                                                5: (["A:7"], "by_page_and_numbers")}


def test_rows_holding_more_of_the_value_are_listed_first():
    """P002 S116: the 4 of "(±4%)" is on several rows of the page; the row with -70950 as well comes first."""
    from parallax import scout as sc
    page = "p.4, Thermodynamic information"
    rows = [_pair(101, "4%", page=page, quantity="weight given to the heat content values"),
            _pair(116, "-65000", page=page, uncertainty_printed="4%", quantity="enthalpy of formation of Nb2C"),
            _pair(115, "-70950", page=page, uncertainty_printed="4%", quantity="enthalpy of formation of NbC")]
    cand = _cand(116, "-70950(±4%)", "~OH298(NbC)= -70950(±4", page, material="NbC (stoichiometric)",
                 prop="enthalpy of formation at 298 K")
    assert sc.match([cand], rows, [])[0]["covered_by"] == ["A:115", "A:116", "A:101"]


def test_a_number_not_on_the_page_or_only_on_another_page_stays_open():
    rows = [_pair(1, "415", page="p.3, Table 1"), _pair(2, "359", page="p.5, Table 3"),
            _pair(3, "66", page="p.3, Table 1")]
    cands = [_cand(1, "777", "x", "p.3, Table 1"),          # printed by nobody
             _cand(2, "359", "x", "p.3, Table 1"),          # only on another page
             _cand(3, "66 to 68.5", "x", "p.3, Table 1"),   # one of two numbers missing
             _cand(4, "415 ± 5", "x", "p.3, Table 1"),      # the uncertainty is missing
             _cand(5, "415", "x", "")]                      # no page to hold it to
    assert _link(cands, rows) == {n: ([], "") for n in range(1, 6)}


def test_figure_candidates_and_figure_rows_keep_their_own_rule():
    """A figure reading links only to the same point of the same figure, never by page and number, and a pair's
    figure reading never covers a printed candidate."""
    y, fig = _digitised(250)
    fig_cand = {"row": 1, "value_printed": "", "value": y, "location": "p.1, Fig. 1", "quote": "caption",
                "figure": fig}
    printed_same = _pair(4, y, page="p.1, Fig. 1")
    fig_row = {"row": 5, "value_printed": "", "value": "15", "location": "p.1, Fig. 1", "quote": "caption",
               "figure": {**fig, "figure": "Fig. 9"}}
    assert _link([fig_cand], [printed_same, fig_row]) == {1: ([], "")}
    assert _link([_cand(2, "15", "x", "p.1, Fig. 1")], [fig_row]) == {2: ([], "")}


def test_the_numbers_of_a_value_are_read_as_printed():
    from parallax import scout as sc
    assert sc.printed_numbers("45, 31, 24") == [{"45", "31", "24"}]
    assert sc.printed_numbers("1,826,798") == [{"1826798"}] and sc.printed_numbers("2,5") == [{"2.5"}]
    assert sc.printed_numbers("52 656.13") == [{"52", "656.13"}, {"52656.13"}]
    assert sc.printed_numbers("~34 | >64 | <2") == [{"~34", ">64", "<2"}]
    assert sc.printed_numbers("11.0") == [{"11"}] and sc.printed_numbers("1.06716E-07") == [{"1.06716"}]
    assert sc.printed_numbers("TiB2 in e2(max)") == [set()]
    assert sc.printed_numbers("- 23.9933 T ln(T) x 10^-7 T^3") == [{"23.9933"}]
    # Carets lost: "x 10-4", "x 108", "T-1" are exponents; "T - 24.63" is an operator and its number.
    assert sc.printed_numbers("- 4.723 x 10-4 T2 + 2.643 x 108 T-2 - 24.63") == [{"4.723", "2.643", "24.63"}]
    assert sc.printed_numbers("1.5 x 10") == [{"1.5", "10"}]


def test_the_link_kind_is_recorded_and_shown(project):
    ks = three_readers(project)
    call("compare", paper="T001")
    call("reader_finish", key=ks, status="done")
    out, _ = call("filter_candidates", paper="T001")
    assert out["covered_by_kind"] == {"by_quote_and_number": 1}
    shown = call("candidates", paper="T001", include_covered=True)[0]["groups"]
    kinds = {c["id"]: c["match_kind"] for g in shown for c in g["candidates"]}
    assert kinds == {"T001-S1": "by_quote_and_number", "T001-S2": "", "T001-S3": ""}
    written = [json.loads(x) for x in (project / "scout" / "T001.jsonl").read_text(encoding="utf-8").splitlines()]
    assert written[0]["match_kind"] == "by_quote_and_number"
    # Undone by the user, the link loses its kind with it; the ledger replays the same.
    call("decide_candidates", candidates=["T001-S1"], decision="not_covered", user_words="another value", by="Opus")
    c = Ledger(project / "ledger.jsonl").paper("T001").candidates["T001-S1"]
    assert c.covered_by == [] and c.match_kind == ""


def test_a_candidate_without_a_quote_is_listed(project):
    """P079: a scout row resting on the page image has quote_unusable and no quote key; listing it raised KeyError."""
    keys, _ = call("pack", paper="T001")
    ks, _ = call("pack_scout", paper="T001")
    for k in (keys["key_A"], keys["key_B"]):
        call("reader_write_rows", key=k, rows=[row(1)])
        call("reader_finish", key=k, status="done")
    why = "the text layer shows garbled Cyrillic here; value read from the page image"
    bare = srow(1, "LuPO4", "heat capacity at 298 K", "101.7", "J/(mol K)", "") | {"quote_unusable": why}
    del bare["quote"]
    call("reader_write_rows", key=ks["key_S"], rows=[bare])
    call("compare", paper="T001")
    call("reader_finish", key=ks["key_S"], status="done")
    call("filter_candidates", paper="T001")
    out, _ = call("candidates", paper="T001")
    assert "error" not in out, out
    shown = [c for g in out["groups"] for c in g["candidates"]]
    assert shown and why in shown[0]["quote"]
    one, _ = call("show_candidates", ids=[shown[0]["id"]])
    assert "error" not in one, one
