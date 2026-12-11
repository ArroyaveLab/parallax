"""The discovery pass end to end through the MCP tools: first pass, two sealed scouts, match, settle, rules, user."""
import json

import pytest
from test_mcp import FILLER, QUOTE, SECOND, brief, call, second_pdf
from test_mcp import project as project  # noqa: PLC0414  (the planted one-page project fixture)

from parallax.state import Kind, Ledger, LedgerError

CALORIMETRY = "measured by high temperature oxide melt solution calorimetry in sodium molybdate at 975 K"
assert CALORIMETRY in FILLER


def srow(n, material, prop, value, unit, quote, **kw):
    base = {"paper": "Test_2001_Planted", "ledger_id": "T001", "row": n, "material": material, "property": prop,
            "value_printed": value, "unit": unit, "source": "this work", "location": "p.1, text", "quote": quote,
            "image_checked": "p.1", "note": ""}
    return base | kw


def orchid_file(tmp_path, cp="107.1"):
    """ORCHID literature records of the planted paper: the enthalpy right, the heat capacity read as cp (a planted
    misreading by default), and a temperature no scout lists."""
    def rec(i, prop, printed, quote, phases):
        return {"id": f"ORC-T{i}", "paper": "doi:10.0000/test", "record_kind": "running_text", "property": prop,
                "locator": {"artifact": "text_passage", "label": "page 1", "page": 1}, "quote": quote,
                "quote_page": 1, "value_printed": printed, "phases": [{"label": p} for p in phases]}
    path = tmp_path / "orchid_T001.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in [
        rec(1, "HM_FORM", "-209.8", QUOTE, ["ScPO4"]),
        rec(2, "CPM", cp, SECOND, ["LuPO4"]),
        rec(3, "OTHER", "298", SECOND, ["LuPO4"])]), encoding="utf-8")
    return path


S1_ROWS = [srow(1, "ScPO4", "enthalpy of formation difference", "-209.8", "kJ/mol", QUOTE),
           srow(2, "LuPO4", "heat capacity at 298 K", "101.7", "J/(mol K)", SECOND),
           srow(3, "orthophosphates", "calorimeter temperature", "975", "K", CALORIMETRY)]
S2_ROWS = S1_ROWS[:2]


def scouts(paper="T001", s1=S1_ROWS, s2=S2_ROWS):
    keys, _ = call("pack_scouts", paper=paper)
    assert "error" not in keys, keys
    for k, rows in ((keys["key_S1"], s1), (keys["key_S2"], s2)):
        call("reader_write_rows", key=k, rows=[r | {"ledger_id": paper} for r in rows])
        done, _ = call("reader_finish", key=k, status="done")
        assert done.get("errors") == 0, done
    return keys


def matched(tmp_path, **kw):
    out, _ = call("import_first_pass", paper="T001", path=str(orchid_file(tmp_path, **kw)), by="test")
    assert out["rows"] == 3, out
    scouts()
    m, _ = call("match", paper="T001")
    assert "error" not in m, m
    return m


def test_a_new_paper_starts_with_the_first_pass_and_two_scouts(project):
    st, _ = call("status")
    assert st["rows"][0]["next"] == "import the first pass (import_first_pass) and pack the two scouts (pack_scouts)"


def test_scouts_are_sealed_from_each_other_and_from_the_first_pass(project, tmp_path):
    call("import_first_pass", paper="T001", path=str(orchid_file(tmp_path)), by="test")
    keys, _ = call("pack_scouts", paper="T001")
    b1, b2 = brief(keys["key_S1"]), brief(keys["key_S2"])
    # Each brief is the scouts' prompt, not the project's, and holds nothing of the first pass.
    for b in (b1, b2):
        assert "one of two scouts" in b["prompt"] and "Copy exactly" not in b["prompt"]
        assert "107.1" not in json.dumps(b) and "ORC-T" not in json.dumps(b)
    # Each key reaches its own packet only; a packet folder holds no first-pass file.
    call("reader_write_rows", key=keys["key_S1"], rows=[S1_ROWS[0]])
    assert call("reader_read_rows", key=keys["key_S2"])[0]["rows"] == []
    for s in ("S1", "S2"):
        folder = project / "packets" / "T001" / s
        assert not any("first_pass" in str(x) or "orchid" in x.name for x in folder.rglob("*"))
    assert keys["key_S1"] != keys["key_S2"]


def test_the_three_way_match_sorts_the_paper(project, tmp_path):
    m = matched(tmp_path)
    assert m["cross_checked"] == 1 and m["by_kind"] == {"conflict": 1, "single_scout": 1, "first_pass_only": 1}, m
    ch, _ = call("checks", paper="T001")
    by_kind = {c["kind"]: c for c in ch["checks"]}
    assert by_kind["conflict"]["value"].startswith("101.7") and by_kind["conflict"]["other"] == "107.1"
    assert ch["stage"] == "settling" and ch["next"] == "settle 3 checks on the page image"
    shown, _ = call("show_check", check=by_kind["conflict"]["id"])
    assert shown["scouts"]["S1"]["value_printed"] == "101.7" and shown["first_pass"][0]["ref"] == "ORC-T2"
    # The user sees no find while every one is held by a check.
    fs, _ = call("finds", paper="T001")
    assert fs["groups"] == [] and fs["held_by_checks"] == 2


def test_a_finding_the_kind_does_not_allow_is_refused(project, tmp_path):
    matched(tmp_path)
    ch, _ = call("checks", paper="T001")
    conflict = next(c["id"] for c in ch["checks"] if c["kind"] == "conflict")
    bad, _ = call("settle_checks", checks=[conflict], finding="present", cause="reader_slip", basis="p.1", by="t")
    assert "its finding is one of first_pass, scout, both, neither" in bad["error"]


def settle_all(single="present", cause="reader_slip"):
    ch, _ = call("checks", paper="T001")
    ids = {c["kind"]: c["id"] for c in ch["checks"]}
    for kind, finding, why in (("conflict", "scout", "reader_slip"), ("single_scout", single, cause),
                               ("first_pass_only", "present", "reader_slip")):
        out, _ = call("settle_checks", checks=[ids[kind]], finding=finding, cause=why, basis="p.1 image", by="t")
        assert "error" not in out, out
    return ids


def test_a_held_find_waits_for_its_check_then_the_users_words(project, tmp_path):
    matched(tmp_path)
    fs, _ = call("finds", paper="T001")
    ledger = Ledger(project / "ledger.jsonl")
    held = next(f for f in ledger.paper("T001").discovery.finds.values() if f.value == "975 K")
    early, _ = call("decide_finds", finds=[held.id], decision="keep", user_words="keep it", by="t")
    assert "waits for check" in early["error"]
    settle_all()
    fs, _ = call("finds", paper="T001")
    assert [f["id"] for g in fs["groups"] for f in g["finds"]] == [held.id] and fs["stage"] == "deciding"
    nowords, _ = call("decide_finds", finds=[held.id], decision="keep", user_words=" ", by="t")
    assert "user's own words" in nowords["error"]
    noreason, _ = call("decide_finds", finds=[held.id], decision="not_relevant", user_words="no", by="t")
    assert "needs reason" in noreason["error"]
    ok, _ = call("decide_finds", finds=[held.id], decision="second_pass", user_words="read it again", by="t")
    assert ok["stages"]["T001"] == "concluded"
    out = [json.loads(x) for x in (project / "discovery" / "T001.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {x["line"] for x in out} == {"cross_checked", "conflict", "new", "first_pass_only"}
    assert next(x for x in out if x.get("find", {}).get("id") == held.id)["find"]["decision"] == "second_pass"


def test_a_value_settled_absent_never_reaches_the_user(project, tmp_path):
    matched(tmp_path)
    settle_all(single="absent")
    fs, _ = call("finds", paper="T001")
    assert fs["groups"] == [] and fs["stage"] == "concluded"
    ledger = Ledger(project / "ledger.jsonl")
    closed = next(f for f in ledger.paper("T001").discovery.finds.values() if f.value == "975 K")
    refused, _ = call("decide_finds", finds=[closed.id], decision="keep", user_words="keep", by="t")
    assert "was closed by check" in refused["error"]


def test_rule_unclear_becomes_a_scout_rule_before_the_next_paper(project, tmp_path):
    matched(tmp_path)
    ids = settle_all(cause="rule_unclear")
    call("add_paper", paper="T002", pdf=str(second_pdf(tmp_path)), doi="10.0000/test2", title="planted")
    blocked, _ = call("pack_scouts", paper="T002")
    assert "write the scout rules from the last paper" in blocked["error"] and "T001 (1 checks)" in blocked["error"]
    before = call("get_scouts_prompt")[0]
    rule, _ = call("add_scout_rule", title="Calorimeter settings.", by="t", checks=[ids["single_scout"]],
                   text="A calorimeter temperature is a condition of the value it belongs to, not a row of its own.")
    assert rule["rule"] == 7 and rule["version_before"] == before["scouts_prompt_version"]
    after = call("get_scouts_prompt")[0]
    assert "7. **Calorimeter settings.**" in after["prompt"]
    assert after["loop_rules"][0]["checks"] == [ids["single_scout"]]
    assert (project / "prompt" / "history" / f"scouts-{before['scouts_prompt_version']}.md").exists()
    keys, _ = call("pack_scouts", paper="T002")
    assert "error" not in keys and "7. **Calorimeter settings.**" in brief(keys["key_S1"])["prompt"]


def test_a_declined_scout_rule_also_closes_the_loop(project, tmp_path):
    matched(tmp_path)
    ids = settle_all(cause="rule_unclear")
    out, _ = call("scout_rule_declined", check=ids["single_scout"], reason="one paper only", by="t")
    assert out["stages"]["T001"] == "deciding"


def test_a_partial_scout_is_reopened_not_matched(project, tmp_path):
    call("import_first_pass", paper="T001", path=str(orchid_file(tmp_path)), by="test")
    keys, _ = call("pack_scouts", paper="T001")
    call("reader_write_rows", key=keys["key_S1"], rows=S1_ROWS)
    call("reader_finish", key=keys["key_S1"], status="partial", note="stopped at p.1")
    call("reader_write_rows", key=keys["key_S2"], rows=S2_ROWS)
    call("reader_finish", key=keys["key_S2"], status="done")
    st = call("status")[0]["rows"][0]
    assert st["stage"] == "checking" and "reopen scout S1" in st["next"]
    refused, _ = call("match", paper="T001")
    assert "finished partial" in refused["error"]
    re, _ = call("reopen_reading", paper="T001", reader="S1", reason="partial", by="t", task="read p.1 to the end")
    assert "key_S1" in re and brief(re["key_S1"])["task"] == "read p.1 to the end"
    call("reader_finish", key=re["key_S1"], status="done")
    assert "error" not in call("match", paper="T001")[0]


def test_a_scout_with_check_errors_cannot_finish_done(project, tmp_path):
    keys, _ = call("pack_scouts", paper="T001")
    call("reader_write_rows", key=keys["key_S1"], rows=[srow(1, "LuPO4", "heat capacity", "999.9", "J", SECOND)])
    out, _ = call("reader_finish", key=keys["key_S1"], status="done")
    assert "rows with errors" in out["error"]


def test_scouts_note_misprints_for_the_reviewer(project, tmp_path):
    keys, _ = call("pack_scouts", paper="T001")
    bad = {"ledger_id": "T001", "location": "p.1", "quote": "not on the page at all", "what": "planted"}
    call("reader_write_misprints", key=keys["key_S1"], misprints=[bad])
    chk, _ = call("reader_check", key=keys["key_S1"])
    assert any("misprint must be copied from the page" in x for x in chk["error_lines"]), chk
    good = {"ledger_id": "T001", "location": "p.1", "quote": SECOND, "what": "101.7 disagrees with Table 9"}
    call("reader_write_misprints", key=keys["key_S1"], misprints=[good], mode="replace")
    assert call("reader_check", key=keys["key_S1"])[0]["errors"] == 0
    assert call("misprints", paper="T001")[0]["S1"][0]["what"].startswith("101.7")


def test_a_first_pass_of_another_paper_or_page_is_refused(project, tmp_path):
    other = tmp_path / "other.jsonl"
    other.write_text(orchid_file(tmp_path).read_text(encoding="utf-8").replace("10.0000/test", "10.1/other"),
                     encoding="utf-8")
    out, _ = call("import_first_pass", paper="T001", path=str(other), by="t")
    assert "no ORCHID record of doi:10.0000/test" in out["error"]
    far = tmp_path / "far.jsonl"
    far.write_text(orchid_file(tmp_path).read_text(encoding="utf-8").replace('"page": 1', '"page": 9'),
                   encoding="utf-8")
    out, _ = call("import_first_pass", paper="T001", path=str(far), by="t")
    assert "page past the PDF's 1" in out["error"]


def test_the_pair_and_the_discovery_pass_do_not_mix_on_one_paper(project, tmp_path):
    call("import_first_pass", paper="T001", path=str(orchid_file(tmp_path)), by="t")
    out, _ = call("pack", paper="T001")
    assert "read in the discovery pass" in out["error"]
    call("add_paper", paper="T002", pdf=str(second_pdf(tmp_path)), doi="10.0000/test", title="planted")
    call("pack", paper="T002")
    out, _ = call("pack_scouts", paper="T002")
    assert "read by the reader pair" in out["error"]


def test_the_ledger_refuses_discovery_steps_out_of_order(tmp_path):
    lg = Ledger(tmp_path / "ledger.jsonl")
    lg.record(Kind.LISTED, "P1", "t")
    with pytest.raises(LedgerError, match="matched at stage listed"):
        lg.record(Kind.MATCHED, "P1", "t", counts={"x": 1})
    with pytest.raises(LedgerError, match="finished without being packed"):
        lg.record(Kind.SCOUT_FINISHED, "P1", "t", scout="S1", status="done")
    with pytest.raises(LedgerError, match="scout must be one of S1, S2"):
        lg.record(Kind.SCOUTS_PACKED, "P1", "t", scout="S3", prompt_version="v")


def test_a_matched_paper_keeps_its_first_pass_and_scouts(project, tmp_path):
    matched(tmp_path)
    again, _ = call("import_first_pass", paper="T001", path=str(orchid_file(tmp_path)), by="t")
    assert "can no longer be replaced" in again["error"]
    repack, _ = call("pack_scouts", paper="T001")
    assert "can no longer be replaced" in repack["error"]


def test_the_report_and_scoreboard_run_on_a_discovery_paper(project, tmp_path):
    matched(tmp_path)
    settle_all()
    rep, _ = call("report")
    assert "error" not in rep, rep
    assert "error" not in call("scoreboard")[0]


def test_the_agent_definitions_name_only_tools_the_server_has_and_scouts_get_reader_tools_only():
    import re
    from pathlib import Path

    import parallax_mcp.server as srv

    have = {fn.__name__ for fn in srv.TOOLS}
    readers = {fn.__name__ for fn in srv.READER_TOOLS}
    agents = Path(__file__).resolve().parents[1] / ".claude" / "agents"
    for name in ("parallax-discovery-scout", "parallax-discovery-reviewer"):
        head = (agents / f"{name}.md").read_text(encoding="utf-8").split("---")[1]
        tools = re.findall(r"mcp__parallax-mcp__(\w+)", head)
        assert tools and set(tools) <= have, set(tools) - have
        if name.endswith("scout"):
            assert set(tools) <= readers   # a scout reaches its packet and nothing else
        else:
            assert not {"add_scout_rule", "decide_finds", "scout_rule_declined"} & set(tools)
