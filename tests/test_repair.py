"""Fixing rows by line number, reopening a finished reading before the comparison, and the report page."""
import json
import shutil

from test_mcp import PROMPT, SECOND, brief, call, read_and_settle, row

from parallax.project import Project
from parallax.state import Ledger, Reader


def sec_row(n=2):
    return row(n, value="101.7", quote=SECOND, unc="", uncertainty_printed="", topic="heat_capacity",
               unit="J/(mol K)", phases=["LuPO4"], system="Lu-O-P")


def rows_of(project, reader):
    pk = Project(project).packet("T001", reader)
    return [json.loads(x) for x in pk.output.read_text(encoding="utf-8").splitlines() if x.strip()]


def test_fix_rows_by_line_number(project):
    k = call("pack", paper="T001")[0]["key_A"]
    # Line 1 has a retyped value (an error); line 2 duplicates line 3 (which the reader sees, not the checker).
    call("reader_write_rows", key=k, rows=[row(1, value_printed="-209.81"), sec_row(2), sec_row(3)])
    assert call("reader_check", key=k)[0]["error_lines"][0].startswith("ERROR T001_Test_2001_Planted.jsonl:1 ")

    before = rows_of(project, "A")
    for bad in ({"delete": [4]}, {"delete": [2, 2]}, {"replace": [{"line": 2, "row": sec_row()}], "delete": [2]},
                {"replace": [{"line": 1}]}, {}):
        assert "error" in call("reader_fix_rows", key=k, **bad)[0], bad
    assert rows_of(project, "A") == before  # a refused fix changes nothing

    out = call("reader_fix_rows", key=k, replace=[{"line": 1, "row": row(1)}], delete=[2])[0]
    assert out == {"rows_in_file": 2, "replaced": 1, "deleted": 1, "renumbered": 1}
    assert [r["row"] for r in rows_of(project, "A")] == [1, 2]
    assert call("reader_check", key=k)[0]["errors"] == 0
    call("reader_finish", key=k, status="done")
    assert "finished" in call("reader_fix_rows", key=k, delete=[1])[0]["error"]


def test_a_partial_reading_is_reopened_not_thrown_away(project):
    keys = call("pack", paper="T001")[0]
    ka, kb = keys["key_A"], keys["key_B"]
    call("reader_write_rows", key=ka, rows=[row(1, value_printed="-209.81")])
    note = "p.1 heat capacity sentence not read; row 1 value could not be fixed"
    assert call("reader_finish", key=ka, status="partial", note=note)[0]["errors"] == 1
    call("reader_write_rows", key=kb, rows=[row(1), sec_row()])
    call("reader_finish", key=kb, status="done")
    assert "finished partial" in call("compare", paper="T001")[0]["error"]

    reason = "B found the heat capacity; let A finish"  # the kind of leak the reader must never see
    out = call("reopen_reading", paper="T001", reader="A", reason=reason, by="Opus")[0]
    ka2 = out["key_A"]
    assert out["stage"] == "reading" and ka2 != ka
    assert "no packet opens" in call("reader_brief", key=ka)[0]["error"]
    b = brief(ka2)
    assert b["your_earlier_note"] == note and b["rows_in_file"] == 1 and b["finished"] is None
    assert "heat capacity" not in json.dumps({k: v for k, v in b.items() if k != "your_earlier_note"})
    assert reason not in json.dumps(b)

    call("reader_fix_rows", key=ka2, replace=[{"line": 1, "row": row(1)}])
    call("reader_write_rows", key=ka2, rows=[sec_row()])
    assert call("reader_finish", key=ka2, status="done")[0]["errors"] == 0
    assert call("compare", paper="T001")[0]["disagreements"] == 0
    assert "already compared" in call("reopen_reading", paper="T001", reader="A", reason="x", by="Opus")[0]["error"]

    events = [json.loads(x) for x in (project / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    reopened = [e for e in events if e["kind"] == "reading_reopened"]
    assert len(reopened) == 1 and reopened[0]["reason"] == reason and reopened[0]["by"] == "Opus"


def test_a_reopened_reader_is_told_its_task_and_not_the_reason(project):
    keys = call("pack", paper="T001")[0]
    for k in keys.values():
        call("reader_write_rows", key=k, rows=[row(1)])
        call("reader_finish", key=k, status="done", note="all pages read")
    reason = "B has a heat capacity row on p.1 that A lacks"   # for the ledger only
    task = "Read the heat capacity sentence on p.1 and write its value."
    ka = call("reopen_reading", paper="T001", reader="A", reason=reason, by="Opus", task=f"  {task} ")[0]["key_A"]
    b = brief(ka)
    assert b["task"] == task and "task_note" in b
    assert b["your_earlier_note"] == "all pages read" and "reopened" in b   # beside the resume note, not instead
    assert reason not in json.dumps(b)

    # The task is in the ledger event, and a ledger replayed from the file alone gives it back.
    events = [json.loads(x) for x in (project / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    (ev,) = [e for e in events if e["kind"] == "reading_reopened"]
    assert ev["task"] == task and ev["reason"] == reason
    assert Ledger(project / "ledger.jsonl").paper("T001").reopen_task == {Reader.A: task}
    meta = project / "packets" / "T001" / "A" / "meta.json"
    assert task not in meta.read_text(encoding="utf-8")   # the brief below can only have it from the ledger
    assert brief(ka)["task"] == task

    # Reader B, not reopened, is told nothing.
    assert "task" not in brief(keys["key_B"]) and "reopened" not in brief(keys["key_B"])

    # A later reopening without a task does not show the old one again.
    call("reader_write_rows", key=ka, rows=[sec_row()])
    call("reader_finish", key=ka, status="done")
    ka2 = call("reopen_reading", paper="T001", reader="A", reason="check again", by="Opus")[0]["key_A"]
    b2 = brief(ka2)
    assert "task" not in b2 and "task_note" not in b2 and "reopened" in b2


def test_reopening_without_a_task_is_as_before(project):
    keys = call("pack", paper="T001")[0]
    call("reader_write_rows", key=keys["key_A"], rows=[row(1)])
    call("reader_finish", key=keys["key_A"], status="done")
    for n, extra in enumerate(({}, {"task": ""}, {"task": "  "})):
        ka = call("reopen_reading", paper="T001", reader="A", reason="r", by="Opus", **extra)[0]["key_A"]
        b = brief(ka)
        assert "task" not in b and "task_note" not in b
        assert {"reopened", "your_earlier_note", "rows_in_file"} <= set(b)
        events = [json.loads(x) for x in (project / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
        reopened = [e for e in events if e["kind"] == "reading_reopened"]
        assert len(reopened) == n + 1
        assert set(reopened[-1]) == {"time", "kind", "paper", "by", "reader", "reason"}
        call("reader_finish", key=ka, status="done")


def test_packing_again_drops_the_task_of_the_earlier_reading(project):
    keys = call("pack", paper="T001")[0]
    call("reader_write_rows", key=keys["key_A"], rows=[row(1)])
    call("reader_finish", key=keys["key_A"], status="done")
    call("reopen_reading", paper="T001", reader="A", reason="r", by="Opus", task="read p.1 again")
    call("pack", paper="T001")
    assert Ledger(project / "ledger.jsonl").paper("T001").reopen_task == {}


def test_reopen_needs_a_packed_reading_and_a_reason(project):
    assert "error" in call("reopen_reading", paper="T001", reader="A", reason="x", by="Opus")[0]
    call("pack", paper="T001")
    assert "reason" in call("reopen_reading", paper="T001", reader="A", reason="", by="Opus")[0]["error"]


def test_a_reading_that_stopped_unfinished_is_resumed_with_its_rows(project):
    """A reader agent ends with its session before reader_finish; the reading goes on instead of starting over."""
    keys = call("pack", paper="T001")[0]
    ka = keys["key_A"]
    call("reader_write_rows", key=ka, rows=[row(1)])   # then the agent stops: no reader_finish
    reason = "the reader's session ended"
    out = call("reopen_reading", paper="T001", reader="A", reason=reason, by="Opus")[0]
    ka2 = out["key_A"]
    assert "error" not in out and out["stage"] == "reading" and ka2 != ka
    assert "no packet opens" in call("reader_brief", key=ka)[0]["error"]   # the old agent, if alive, is cut off
    b = brief(ka2)
    assert b["rows_in_file"] == 1 and b["finished"] is None and "stopped before you finished" in b["reopened"]
    assert "1 rows written" in b["your_earlier_note"] and "p.1" in b["your_earlier_note"]
    assert "Rows by page: p.1 (1)" in b["your_earlier_note"]
    assert reason not in json.dumps(b)
    call("reader_write_rows", key=ka2, rows=[sec_row()])
    assert call("reader_finish", key=ka2, status="done")[0]["errors"] == 0
    assert len(rows_of(project, "A")) == 2

    # A reader stopped before writing anything starts from the beginning, in the same packet.
    kb2 = call("reopen_reading", paper="T001", reader="B", reason=reason, by="Opus")[0]["key_B"]
    assert "start from the beginning" in brief(kb2)["your_earlier_note"]


def test_reopen_works_while_the_next_round_waits_for_rules(project, tmp_path):
    """Packing a new paper waits for the loop's rules; going on with a reading of this round does not."""
    ka = call("pack", paper="T001")[0]["key_A"]
    call("reader_write_rows", key=ka, rows=[row(1)])
    call("reader_finish", key=ka, status="partial", note="p.1 second sentence left")
    pdf2 = tmp_path / "Test_2009_Planted.pdf"
    shutil.copy(tmp_path / "Test_2001_Planted.pdf", pdf2)
    read_and_settle(project, "T009", pdf2, ["rule_unclear"])  # now T009 waits for its rule
    call("add_paper", paper="T010", pdf=str(shutil.copy(pdf2, tmp_path / "Test_2010_Planted.pdf")))
    assert "write the rules" in call("pack", paper="T010")[0]["error"]
    out = call("reopen_reading", paper="T001", reader="A", reason="finish p.1", by="Opus")[0]
    assert "error" not in out and out["stage"] == "reading"


def test_an_old_packet_keeps_the_prompt_it_was_packed_with(project):
    ex = Project(project)
    k = ex.pack("T001", "A")
    pk = ex.packet("T001", "A")
    v0 = pk.meta["prompt_version"]
    (pk.folder / "PROMPT.md").unlink()  # a packet made before prompts were kept in packets
    call("reader_write_rows", key=k, rows=[row(1)])
    call("reader_finish", key=k, status="partial", note="stopped early")
    pk = ex.packet("T001", "A")
    del pk.meta["note"]  # old packets kept the note only in the ledger
    pk.save_meta()
    prompt = project / "prompt" / "PROMPT.md"
    prompt.write_text(PROMPT + "\n3. **A later rule.** Added after packing.\n", encoding="utf-8")

    assert "not kept" in call("reopen_reading", paper="T001", reader="A", reason="r", by="Opus")[0]["error"]
    assert Project(project).ledger.paper("T001").returned  # the refusal recorded nothing

    (project / "prompt" / "history").mkdir()
    (project / "prompt" / "history" / f"{v0}.md").write_text(PROMPT, encoding="utf-8")
    reason = "reader B read the rest; let A finish"
    k2 = call("reopen_reading", paper="T001", reader="A", reason=reason, by="Opus")[0]["key_A"]
    b = brief(k2)
    assert b["prompt"] == PROMPT and "A later rule" not in b["prompt"]
    assert b["your_earlier_note"] == "stopped early" and reason not in json.dumps(b)


def test_report_page(project, tmp_path):
    pdf2 = shutil.copy(tmp_path / "Test_2001_Planted.pdf", tmp_path / "Test_2002_Planted.pdf")
    items = read_and_settle(project, "T002", pdf2, ["rule_unclear"])
    html = call("report")[0]
    path = project / "report.html"
    assert html["report"] == str(path)
    page = path.read_text(encoding="utf-8")
    assert "T002" in page and "waiting for rules" in page and items[0] in page
    assert "<svg" in page and "Round 1" in page and "No rule added yet." in page

    call("add_rule", title="A <b>sentence</b> value is a row.", text="Even in prose.", items=items, by="Opus")
    call("report")
    page = path.read_text(encoding="utf-8")
    assert "A &lt;b&gt;sentence&lt;/b&gt; value is a row." in page and "<b>sentence" not in page
    assert "concluded" in page and "None." in page


def test_a_rule_goes_right_after_the_last_rule(tmp_path):
    prompt = tmp_path / "PROMPT.md"
    prompt.write_text("# P\n\n## Rules\n\n1. **One.** First\n   line two.\n2. **Two.** Second.\n\n"
                      "Three slips seen in earlier runs: a paragraph after the rules.\n\n## Next\n\n"
                      "1. **Step.** Not a rule.\n", encoding="utf-8")
    ex = Project.create(tmp_path / "p", prompt)
    pdf = tmp_path / "Test_2001_Planted.pdf"
    import pymupdf
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 50), "x")
    doc.save(pdf)
    ex.add_paper("T001", pdf)
    for r in "AB":
        ex.pack("T001", r)
    from parallax.state import Kind
    led = ex.ledger
    for r in "AB":
        led.record(Kind.RETURNED, "T001", "t", reader=r, status="done")
        led.record(Kind.CHECKED, "T001", "t", reader=r, errors=0)
    led.record(Kind.COMPARED, "T001", "t", counts={"agreed": 0, "only_A": 1},
               items=[{"id": "T001-001", "status": "only_A", "page": "1", "value": "1"}])
    led.record(Kind.SETTLED, "T001", "t", item="T001-001", verdict="A", cause="rule_unclear", basis="p.1")
    led.record(Kind.FILED, "T001", "t", output="x")
    ex.add_rule("Three.", "Third rule.", ["T001-001"], by="t")
    text = (tmp_path / "p" / "prompt" / "PROMPT.md").read_text(encoding="utf-8")
    assert "2. **Two.** Second.\n3. **Three.** Third rule.\n\nThree slips" in text


def test_the_crop_finds_the_row_not_the_first_print_of_its_number():
    import pymupdf

    from parallax.project import crop_rect
    doc = pymupdf.open()
    pg = doc.new_page()
    pg.insert_text((50, 100), "The lattice parameter changes by 1.5 pm at the transition.", fontsize=10)
    pg.insert_text((50, 600), "The enthalpy of mixing of the solid solution is 1.5 kJ/mol at 975 K.", fontsize=10)
    second = "enthalpy of mixing of the solid solution is 1.5 kJ/mol"
    assert crop_rect(pg, "1.5").y0 < 200                     # by the number alone: the first print
    assert crop_rect(pg, "1.5", second).y0 > 500             # by the row's quote: its own place
    retyped = "the enthalpy of mixing of the solid solution, 1.5 kJ/mol at 975 K"  # quote not found as a whole
    assert crop_rect(pg, "1.5", retyped).y0 < 200            # falls back to the number
    assert crop_rect(pg, "9.9", "") is None


def test_a_rule_with_a_basis_instead_of_items(project):
    v0 = call("get_prompt")[0]["prompt_version"]
    assert "or its basis" in call("add_rule", title="t", text="x", by="Opus")[0]["error"]
    out = call("add_rule", title="value_type of a derived value.", text="A value computed from measured ones is "
               "derived.", by="Opus", basis="T001 rows 3-9: readers split measured and derived")[0]
    assert out["rule"] == 3 and out["version_before"] == v0
    log = call("get_prompt")[0]["loop_rules"][-1]
    assert log["items"] == [] and log["basis"].startswith("T001 rows 3-9")
    assert (project / "prompt" / "history" / f"{v0}.md").exists()
    assert [e for e in map(json.loads, (project / "ledger.jsonl").read_text(encoding="utf-8").splitlines())
            if e["kind"] == "rule_added"] == []


def test_packing_again_keeps_the_earlier_reading(project):
    ka = call("pack", paper="T001")[0]["key_A"]
    call("reader_write_rows", key=ka, rows=[row(1, value_printed="-209.81")])
    call("reader_finish", key=ka, status="partial", note="stuck on row 1")
    assert Project(project).ledger.paper("T001").returned

    keys = call("pack", paper="T001")[0]
    old = project / "packets" / "T001" / "superseded"
    assert sorted(d.name for d in old.iterdir()) == ["A-1", "B-1"]
    assert "-209.81" in next((old / "A-1" / "output").glob("*.jsonl")).read_text(encoding="utf-8")
    p = Project(project).ledger.paper("T001")
    assert p.stage.value == "reading" and not p.returned and not p.checked  # the new reading starts clean
    assert call("reader_read_rows", key=keys["key_A"])[0]["total"] == 0
    events = [json.loads(x) for x in (project / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [e.get("superseded") for e in events if e["kind"] == "packed"][-2:] == [
        "packets/T001/superseded/A-1", "packets/T001/superseded/B-1"]

    call("pack", paper="T001")
    assert sorted(d.name for d in old.iterdir()) == ["A-1", "A-2", "B-1", "B-2"]
    keys = call("pack", paper="T001")[0]
    for k in ("key_A", "key_B"):
        call("reader_write_rows", key=keys[k], rows=[row(1)])
        call("reader_finish", key=keys[k], status="done")
    call("compare", paper="T001")
    assert "already compared" in call("pack", paper="T001")[0]["error"]


def test_a_long_prompt_comes_in_parts_that_each_fit(project):
    """A tool result over about 50 KB reaches the reader only as a file it cannot open; round 3 stopped on it."""
    rules = "".join(f"{n}. **Rule {n} ± μ.** " + "Copy the printed value exactly, never retype it. " * 9 + "\n"
                    for n in range(3, 400))
    (project / "prompt" / "PROMPT.md").write_text(PROMPT + rules, encoding="utf-8")
    (project / "prompt" / "example_rows.jsonl").write_text(json.dumps(row(1)) + "\n", encoding="utf-8")
    k = call("pack", paper="T001")[0]["key_A"]
    first = call("reader_brief", key=k)[0]
    assert first["parts"] > 3
    for i in range(1, first["parts"] + 1):
        assert len(json.dumps(call("reader_brief", key=k, part=i)[0]).encode("utf-8")) < 40_000, i
    b = brief(k)
    assert b["prompt"] == PROMPT + rules  # the parts join back exactly
    assert b["example_rows"] == json.dumps(row(1)) + "\n"


def test_arguments_sent_as_text_are_converted(project):
    """A client keeps the schema it read at start, so a parameter added later arrives as text ("2", "[...]")."""
    k = call("pack", paper="T001")[0]["key_A"]
    whole = brief(k)
    assert call("reader_brief", key=k, part="2")[0]["text"] == whole["prompt"]
    call("reader_write_rows", key=k, rows=json.dumps([row(1), sec_row(2), sec_row(3)]))
    out = call("reader_fix_rows", key=k, delete="[3]")[0]
    assert out["deleted"] == 1 and out["rows_in_file"] == 2
    assert call("status", include_closed="true")[0]["papers"] == 1
    from parallax_mcp.server import handle_request
    for bad in ({"key": k, "part": "two"}, {"include_closed": "maybe"}):
        name = "reader_brief" if "key" in bad else "status"
        res = handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": name, "arguments": bad}})["result"]
        assert res["isError"] and "bad arguments" in res["content"][0]["text"], bad


def test_a_partial_reading_without_errors_is_not_compared(project):
    """No volume limit: a reader that stops by choice is reopened, never compared (F007, 2026-12-03)."""
    keys = call("pack", paper="T001")[0]
    call("reader_write_rows", key=keys["key_A"], rows=[row(1)])
    call("reader_finish", key=keys["key_A"], status="partial", note="table I left for its size")
    call("reader_write_rows", key=keys["key_B"], rows=[row(1)])
    call("reader_finish", key=keys["key_B"], status="done")
    assert "reader A of T001 finished partial" in call("compare", paper="T001")[0]["error"]
    st = [r for r in call("status")[0]["rows"] if r["paper"] == "T001"][0]
    assert st["next"].startswith("reopen reader A")
    ka = call("reopen_reading", paper="T001", reader="A", reason="read to the end", by="test")[0]["key_A"]
    call("reader_finish", key=ka, status="done")
    assert "counts" in call("compare", paper="T001")[0]


def test_a_compared_reading_takes_added_rows_only(project):
    keys = call("pack", paper="T001")[0]
    call("reader_write_rows", key=keys["key_A"], rows=[row(1), sec_row(2)])
    call("reader_write_rows", key=keys["key_B"], rows=[row(1)])
    for k in keys.values():
        call("reader_finish", key=k, status="done")
    assert "not compared" in call("extend_reading", paper="T001", reader="A", task="x", by="Opus")[0]["error"]
    call("compare", paper="T001")
    (first,) = call("items", paper="T001")[0]["items"]
    call("settle", item=first["id"], verdict="A", cause="reader_slip", basis="p.1 crop", by="Opus")
    assert "say what" in call("extend_reading", paper="T001", reader="B", task=" ", by="Opus")[0]["error"]

    task = "every heat capacity printed on p.1"
    out = call("extend_reading", paper="T001", reader="B", task=task, by="Opus")[0]
    kb = out["key_B"]
    assert out["stage"] == "reading"
    call("reader_write_rows", key=kb, rows=[sec_row(2)])
    # The agent stopped before finishing (F018, F041): extending again hands out a new key, keeps the added row and
    # still counts from the rows the comparison saw.
    kb = call("extend_reading", paper="T001", reader="B", task=task, by="Opus")[0]["key_B"]
    assert "error" in call("reader_read_rows", key=out["key_B"])[0]
    assert rows_of(project, "B") == [row(1), sec_row(2)]
    call("reader_fix_rows", key=kb, delete=[2])
    b = brief(kb)
    assert b["task"] == task and b["rows_in_file"] == 1 and "your_earlier_note" not in b
    assert "compared" in call("reader_fix_rows", key=kb, delete=[1])[0]["error"]
    assert "compared" in call("reader_write_rows", key=kb, rows=[row(1)], mode="replace")[0]["error"]
    assert "error" in call("compare", paper="T001")[0]                 # B has not finished
    call("reader_write_rows", key=kb, rows=[sec_row(2), sec_row(3)])    # the value, and one row too many
    call("reader_fix_rows", key=kb, delete=[3])
    assert call("reader_finish", key=kb, status="done")[0]["errors"] == 0
    assert rows_of(project, "B")[0] == row(1)

    out = call("compare", paper="T001")[0]
    assert out["added"] and out["disagreements"] == 0 and out["places_with_added_rows"] == 1
    its = call("items", paper="T001", include_settled=True)[0]["items"]
    assert [i["id"] for i in its] == [first["id"]] and its[0]["verdict"] == "A"   # the earlier verdict stays
    assert call("status")[0]["rows"][0]["stage"] != "settling"


def test_added_rows_that_disagree_become_new_items(project):
    keys = call("pack", paper="T001")[0]
    call("reader_write_rows", key=keys["key_A"], rows=[row(1)])
    call("reader_write_rows", key=keys["key_B"], rows=[row(1)])
    for k in keys.values():
        call("reader_finish", key=k, status="done")
    call("compare", paper="T001")
    assert call("items", paper="T001")[0]["items"] == []
    ka = call("extend_reading", paper="T001", reader="A", task="every heat capacity", by="Opus")[0]["key_A"]
    call("reader_write_rows", key=ka, rows=[sec_row(2)])
    call("reader_finish", key=ka, status="done")
    out = call("compare", paper="T001")[0]
    assert out["disagreements"] == 1
    (it,) = call("items", paper="T001")[0]["items"]
    assert it["status"] == "only_A" and it["value"] == "101.7"
    events = [json.loads(x) for x in (project / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    ext = [e for e in events if e["kind"] == "reading_extended"]
    assert len(ext) == 1 and ext[0]["rows_before"] == 1 and ext[0]["task"] == "every heat capacity"


def test_an_earlier_verdict_does_not_cover_a_row_added_at_its_place(project):
    keys = call("pack", paper="T001")[0]
    call("reader_write_rows", key=keys["key_A"], rows=[row(1), sec_row(2)])
    call("reader_write_rows", key=keys["key_B"], rows=[row(1)])
    for k in keys.values():
        call("reader_finish", key=k, status="done")
    call("compare", paper="T001")
    (first,) = call("items", paper="T001")[0]["items"]
    call("settle", item=first["id"], verdict="A", cause="reader_slip", basis="p.1 crop", by="Opus")
    ka = call("extend_reading", paper="T001", reader="A", task="every heat capacity", by="Opus")[0]["key_A"]
    call("reader_write_rows", key=ka, rows=[sec_row(3)])   # a second row at the place the verdict judged
    call("reader_finish", key=ka, status="done")
    assert call("compare", paper="T001")[0]["disagreements"] == 2
    assert len(call("items", paper="T001")[0]["items"]) == 2   # both lines there are new; the old verdict stays


def test_a_filed_paper_is_extended_and_filed_again(project):
    """Fe-Mn-Ga 2026-12-08: scout candidates the user decided relevant are read by both readers after filing."""
    keys = call("pack", paper="T001")[0]
    for k in keys.values():
        call("reader_write_rows", key=k, rows=[row(1)])
        call("reader_finish", key=k, status="done")
    call("compare", paper="T001")
    settled = project / "settled.jsonl"
    settled.write_text(json.dumps(row(1)) + "\n", encoding="utf-8")
    assert call("file_paper", paper="T001", output=str(settled), by="Opus")[0]["stage"] == "concluded"
    task = "every heat capacity printed on p.1"
    for r in "AB":
        out = call("extend_reading", paper="T001", reader=r, task=task, by="Opus")[0]
        assert out["stage"] == "reading", out
        call("reader_write_rows", key=out[f"key_{r}"], rows=[sec_row(2)])
        assert call("reader_finish", key=out[f"key_{r}"], status="done")[0]["errors"] == 0
    st = [r for r in call("status")[0]["rows"] if r["paper"] == "T001"][0]
    assert st["stage"] != "concluded"          # the filed rows lack the added value until it is filed again
    assert call("compare", paper="T001")[0]["disagreements"] == 0
    settled.write_text(json.dumps(row(1)) + "\n" + json.dumps(sec_row(2)) + "\n", encoding="utf-8")
    assert call("file_paper", paper="T001", output=str(settled), by="Opus")[0]["stage"] == "concluded"


def test_an_extended_reading_keeps_its_compared_misprints(project):
    keys = call("pack", paper="T001")[0]
    mp = {"ledger_id": "T001", "location": "p.1", "quote": row(1)["quote"], "what": "candidate"}
    call("reader_write_rows", key=keys["key_A"], rows=[row(1)])
    call("reader_write_misprints", key=keys["key_A"], misprints=[mp])
    call("reader_write_rows", key=keys["key_B"], rows=[row(1)])
    for k in keys.values():
        call("reader_finish", key=k, status="done")
    call("compare", paper="T001")
    ext = call("extend_reading", paper="T001", reader="A", task="every heat capacity", by="Opus")[0]
    assert "key_A" in ext, ext
    ka = ext["key_A"]
    out = call("reader_write_misprints", key=ka, misprints=[], mode="replace")[0]
    assert "compared and stay" in json.dumps(out)
    assert call("reader_write_misprints", key=ka, misprints=[mp])[0]["misprints_in_file"] == 2


def test_a_replace_with_nothing_is_refused(project):
    keys = call("pack", paper="T001")[0]
    call("reader_write_rows", key=keys["key_A"], rows=[row(1)])
    out = call("reader_write_rows", key=keys["key_A"], rows=[], mode="replace")[0]
    assert "would empty the file" in json.dumps(out)
    assert len(rows_of(project, "A")) == 1
