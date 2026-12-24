"""The local reader against a stand-in model server: cut-off answers, a refused row, a restart."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pymupdf
import pytest
from test_mcp import QUOTE, SECOND, row

from parallax import local_reader as lr
from parallax import project as pj


def second(quote=SECOND):
    return row(0, value="101.7", quote=quote, unc="", uncertainty_printed="", topic="heat_capacity",
               unit="J/(mol K)", phases=["LuPO4"], system="Lu-O-P")


@pytest.fixture
def server():
    """Answers in the order given; keeps every request it got."""
    state = {"replies": [], "requests": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            state["requests"].append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            text, reason = state["replies"].pop(0)
            if isinstance(text, int):  # a refusal: (status, body)
                body = reason.encode()
                self.send_response(text)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            body = json.dumps({"choices": [{"message": {"content": text}, "finish_reason": reason}],
                               "usage": {"prompt_tokens": 100, "completion_tokens": 10}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{httpd.server_port}/v1"
    yield state
    httpd.shutdown()


def job(project, tmp_path, reader="A"):
    return lr.make_job(pj.Extraction(project), "T001", reader, tmp_path / f"job_{reader}")


def test_job_reads_its_own_pdf_copy(project, tmp_path):
    folder = job(project, tmp_path)
    pk = lr.open_job(folder)
    assert pk.pdf == folder / "papers" / "Test_2001_Planted.pdf" and pk.pdf.exists()
    assert "Copy exactly" in (folder / "PROMPT.md").read_text(encoding="utf-8")
    assert QUOTE in " ".join(pj.page_text(pk, 1).split())
    with pytest.raises(pj.ProjectError, match="not empty"):
        lr.make_job(pj.Extraction(project), "T001", "A", folder)


def test_cut_off_answer_refused_row_and_restart(project, tmp_path, server):
    folder = job(project, tmp_path)
    wrong = second(quote="a sentence the page does not print")
    server["replies"] = [
        # cut off in the middle of the second row: the first is kept, the half line dropped
        (json.dumps(row(0)) + "\n" + json.dumps(wrong)[:40], "length"),
        (json.dumps(wrong) + "\nEND OF PAGE\n", "stop"),
        # the checker refuses row 2 (its quote is not on the page); the fix round gets the right one
        (json.dumps({**second(), "row": 2}) + "\nEND OF PAGE", "stop"),
    ]
    out = lr.read_job(folder, lr.Model(server["url"], "stand-in"), complete=False, by_column=False)
    assert out["rows"] == 2 and out["errors"] == 0 and out["pages_not_closed"] == [], out
    assert out["usage"] == {"calls": 3, "prompt_tokens": 300, "completion_tokens": 30}

    pk = lr.open_job(folder)
    rows = pj._jsonl(pk.output)
    assert [r["row"] for r in rows] == [1, 2] and rows[1]["quote"] == SECOND
    assert pj.viewed_pages(pk) == {1}

    first, cont, fix = server["requests"]
    assert first["messages"][0]["role"] == "system" and "Copy exactly" in first["messages"][0]["content"]
    assert first["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    # the continuation shows the model only its whole lines
    assert cont["messages"][2]["content"] == json.dumps(row(0)) + "\n"
    assert "line 2:" in fix["messages"][-1]["content"]

    # a second run finds the page done and asks the model nothing
    again = lr.read_job(folder, lr.Model(server["url"], "stand-in"), complete=False, by_column=False)
    assert again["rows"] == 2 and len(server["requests"]) == 3
    with pytest.raises(pj.ProjectError, match="one reading is one model"):
        lr.read_job(folder, lr.Model(server["url"], "another"), complete=False, by_column=False)


def test_a_job_that_lost_its_empty_output_folder_still_reads(project, tmp_path, server):
    folder = job(project, tmp_path)
    (folder / "output").rmdir()
    server["replies"] = [(json.dumps(row(0)) + "\nEND OF PAGE", "stop")]
    out = lr.read_job(folder, lr.Model(server["url"], "stand-in"), complete=False, by_column=False, fix_rounds=0)
    assert out["rows"] == 1 and out["pages_not_closed"] == [], out
    assert [r["row"] for r in pj._jsonl(lr.open_job(folder).output)] == [1]


def test_row_left_wrong_is_counted_not_hidden(project, tmp_path, server):
    folder = job(project, tmp_path)
    wrong = second(quote="a sentence the page does not print")
    server["replies"] = [(json.dumps(wrong) + "\nnot a row\nEND OF PAGE", "stop"),
                         ("END OF PAGE", "stop")]  # the model offers no correction
    out = lr.read_job(folder, lr.Model(server["url"], "stand-in"), complete=False, by_column=False)
    assert out["rows"] == 1 and out["errors"] == 1 and out["not_json_lines"] == 1
    log = json.loads((folder / "local_reader.json").read_text(encoding="utf-8"))
    assert log["pages"]["1"]["errors_left"] == 1 and log["pages"]["1"]["not_json"] == ["not a row"]


def test_scout_job_gets_the_scout_prompt(project, tmp_path):
    folder = job(project, tmp_path, "S")
    assert (folder / "PROMPT.md").read_bytes() == (pj.SCOUT_PROFILE / "PROMPT.md").read_bytes()
    assert lr.open_job(folder).meta["reader"] == "S"


def test_a_scout_note_is_kept_as_a_row(project, tmp_path, server):
    """Scout notes carry `value_printed`, not `value`; a filter that knew only `value` dropped every one of them."""
    folder = job(project, tmp_path, "S")
    note = {"paper": "T", "ledger_id": "T001", "row": 1, "material": "LuPO4", "property": "heat capacity",
            "value_printed": "101.7", "unit": "J/(mol K)", "source": "this work", "location": "p.1, text",
            "quote": SECOND, "image_checked": "p.1"}
    server["replies"] = [(json.dumps(note) + "\nEND OF PAGE", "stop")]
    out = lr.read_job(folder, lr.Model(server["url"], "stand-in"), complete=False, by_column=False, fix_rounds=0)
    rows = pj._jsonl(lr.open_job(folder).output)
    assert out["rows"] == 1 and [r["value_printed"] for r in rows] == ["101.7"]


def test_check_pass_adds_skipped_rows_once(project, tmp_path, server):
    """The check pass writes a row the first answer left out, and a row already written is not written twice."""
    folder = job(project, tmp_path)
    first = row(0)
    server["replies"] = [(json.dumps(first) + "\nEND OF PAGE", "stop"),
                         (json.dumps(first) + "\n" + json.dumps(second()) + "\nEND OF PAGE", "stop")]
    out = lr.read_job(folder, lr.Model(server["url"], "stand-in"), fix_rounds=0, by_column=False)
    rows = pj._jsonl(lr.open_job(folder).output)
    assert [r["value"] for r in rows] == [first["value"], "101.7"]
    assert "rows you wrote" in server["requests"][1]["messages"][-1]["content"]
    log = json.loads((folder / "local_reader.json").read_text(encoding="utf-8"))
    assert log["pages"]["1"]["added_on_check"] == 1 and out["rows"] == 2


def test_tables_are_read_column_by_column(project, tmp_path, server, monkeypatch):
    """A table's rows come from one request per kept column, added to what the free pass wrote without copies."""
    folder = job(project, tmp_path)
    text = pj.page_text
    monkeypatch.setattr(lr.pj, "page_text", lambda pk, page: text(pk, page) + "\nTable 1. Cp of LuPO4\nTable 2.")
    in_table, outside = row(0, location="p.1, Table 1, line 1"), second()
    listing = '{"table": "Table 1", "lines": 1, "keep": ["Cp"]}\n{"table": "Table 2", "lines": 3, "keep": []}\nEND OF PAGE'
    server["replies"] = [(json.dumps(in_table) + "\n" + json.dumps(outside) + "\nEND OF PAGE", "stop"),
                         (listing, "stop"),
                         (json.dumps(in_table) + "\nEND OF PAGE", "stop"),
                         (json.dumps(outside) + "\nEND OF PAGE", "stop")]
    lr.read_job(folder, lr.Model(server["url"], "stand-in"), fix_rounds=0, complete=False)
    rows = pj._jsonl(lr.open_job(folder).output)
    assert sorted(r["location"] for r in rows) == sorted([in_table["location"], outside["location"]])
    assert 'column "Cp" of Table 1' in server["requests"][2]["messages"][-1]["content"]
    # Table 2 keeps no column, so it is not asked for; the last request is the running text of the page.
    assert len(server["requests"]) == 4
    assert "only the running text" in server["requests"][3]["messages"][-1]["content"]


def test_table_label_does_not_take_a_longer_label():
    assert lr._in_table({"location": "p.4, Table I, row 2"}, "Table I")
    assert not lr._in_table({"location": "p.5, Table II, row 2"}, "Table I")
    assert lr._in_table({"location": "p.3, Table 1."}, "Table 1")
    assert not lr._in_table({"location": "p.3, Table 1.2"}, "Table 1")
    assert not lr._in_table({"location": "p.3, Table 10, line 2"}, "Table 1")


def test_local_rules_join_the_system_prompt(project, tmp_path, server):
    folder = job(project, tmp_path)
    (folder / "LOCAL_RULES.md").write_text("L1. A planted rule.", encoding="utf-8")
    server["replies"] = [("END OF PAGE", "stop")]
    lr.read_job(folder, lr.Model(server["url"], "stand-in"), complete=False, by_column=False)
    assert "L1. A planted rule." in server["requests"][0]["messages"][0]["content"]


def test_figure_values_come_from_digitise(project, tmp_path, server):
    """The model names a figure, gives ticks and markers in 0 to 1000 of the crop, and labels each series; the value
    is the digitised one, with its calibration on the row."""
    folder = job(project, tmp_path)
    record = {"figure_to_read": "Fig. 1", "page": 1, "shows": "Cp against T", "data": "measured", "markers": 2,
              "difficulty": "easy", "why": "clear", "box": [100, 100, 900, 600]}
    axes = {"figure": "Fig. 1", "x_axis": [[0, 0], [1000, 10]], "y_axis": [[1000, 0], [0, 100]], "log_x": False,
            "log_y": False, "points": [{"series": "this work", "at": [500, 250]}, {"series": "this work", "at": [250, 500]}]}
    label = {k: v for k, v in second().items() if k not in ("value", "value_printed", "location", "row")}
    label.update(series="this work", value_axis="y", other_axis="T / K")
    server["replies"] = [(json.dumps(record) + "\nEND OF PAGE", "stop"),
                         ("```json\n" + json.dumps(axes) + "\n```", "stop"),
                         (json.dumps(label) + "\nEND OF PAGE", "stop")]
    lr.read_job(folder, lr.Model(server["url"], "stand-in"), fix_rounds=0, complete=False, by_column=False)
    rows = pj._jsonl(lr.open_job(folder).output)
    assert [round(float(r["value"]), 1) for r in rows] == [75.0, 50.0]
    assert rows[0]["figure"]["calibration"]["axis"] == "y" and rows[0]["figure"]["at"].startswith("T / K = 5")
    assert rows[0]["location"] == "p.1, Fig. 1, this work, marker 1" and rows[0]["value_printed"] == ""
    assert server["requests"][1]["messages"][0]["content"] == lr.FIGURE_SYSTEM
    # vLLM is started with one image per request; a second one is refused with 400.
    for req in server["requests"]:
        parts = [c for m in req["messages"] if isinstance(m["content"], list) for c in m["content"]]
        assert sum(c.get("type") == "image_url" for c in parts) <= 1
    log = json.loads((folder / "local_reader.json").read_text(encoding="utf-8"))
    assert log["pages"]["1"]["figures_read"] == {"Fig. 1": "2 values from 1 series"}


def test_a_tick_given_as_a_point_is_read_on_its_axis(project, tmp_path, server):
    """Gemma gives each tick as the whole point [x, y]; the tick's place is the part along its own axis."""
    folder = job(project, tmp_path)
    record = {"figure_to_read": "Fig. 1", "page": 1, "shows": "Cp against T", "data": "measured", "markers": 2,
              "difficulty": "easy", "why": "clear", "box": [100, 100, 900, 600]}
    axes = {"figure": "Fig. 1", "x_axis": [[[0, 1000], 0], [[1000, 1000], 10]], "y_axis": [[[0, 1000], 0], [[0, 0], 100]],
            "log_x": False, "log_y": False,
            "points": [{"series": "this work", "at": [500, 250]}, {"series": "this work", "at": [250, 500]}]}
    label = {k: v for k, v in second().items() if k not in ("value", "value_printed", "location", "row")}
    label.update(series="this work", value_axis="y", other_axis="T / K")
    server["replies"] = [(json.dumps(record) + "\nEND OF PAGE", "stop"), (json.dumps(axes), "stop"),
                         (json.dumps(label) + "\nEND OF PAGE", "stop")]
    lr.read_job(folder, lr.Model(server["url"], "stand-in"), fix_rounds=0, complete=False, by_column=False)
    rows = pj._jsonl(lr.open_job(folder).output)
    assert [round(float(r["value"]), 1) for r in rows] == [75.0, 50.0]
    assert not (folder / "figure_answers.jsonl").exists()


def test_a_figure_answer_that_gives_nothing_is_kept(project, tmp_path, server):
    folder = job(project, tmp_path)
    record = {"figure_to_read": "Fig. 1", "page": 1, "data": "measured", "markers": 2, "difficulty": "easy",
              "box": [100, 100, 900, 600]}
    server["replies"] = [(json.dumps(record) + "\nEND OF PAGE", "stop"),
                         ('{"figure": "Fig. 1", "x_axis": "left to right", "points": [{"at": [1, 2]}]}', "stop")]
    lr.read_job(folder, lr.Model(server["url"], "stand-in"), fix_rounds=0, complete=False, by_column=False)
    kept = [json.loads(x) for x in (folder / "figure_answers.jsonl").read_text(encoding="utf-8").splitlines()]
    assert kept[0]["figure"] == "Fig. 1" and kept[0]["why"].startswith("axes or markers not usable")
    assert '"left to right"' in kept[0]["answer"]


def test_hard_figure_is_left_flagged_by_default(project, tmp_path, server):
    folder = job(project, tmp_path)
    record = {"figure_to_read": "Fig. 1", "page": 1, "data": "measured", "difficulty": "hard", "box": [0, 0, 500, 500]}
    server["replies"] = [(json.dumps(record) + "\nEND OF PAGE", "stop")]
    lr.read_job(folder, lr.Model(server["url"], "stand-in"), fix_rounds=0, complete=False, by_column=False)
    assert len(server["requests"]) == 1
    flagged = [json.loads(x) for x in (folder / "figures_to_read.jsonl").read_text(encoding="utf-8").splitlines()]
    assert flagged[0]["figure_to_read"] == "Fig. 1" and not flagged[0].get("read_here")


def test_page_note_is_kept_apart_from_rows(project, tmp_path, server):
    """A page note says what was left out and why; it is never a row, and the last note of a page stands."""
    folder = job(project, tmp_path)
    first = {"page_note": 1, "rows_written": 1, "left_out": [{"part": "text", "kind": "method", "holds": "DSC"}]}
    fuller = {"page_note": 1, "rows_written": 1, "left_out": [{"part": "text", "kind": "method", "holds": "DSC"},
                                                              {"part": "Table 1", "kind": "samples", "holds": "masses"}]}
    server["replies"] = [(json.dumps(second()) + "\n" + json.dumps(first) + "\nEND OF PAGE", "stop"),
                         (json.dumps(fuller) + "\nEND OF PAGE", "stop")]
    lr.read_job(folder, lr.Model(server["url"], "stand-in"), fix_rounds=0, by_column=False)
    rows = pj._jsonl(lr.open_job(folder).output)
    assert [r["value"] for r in rows] == ["101.7"]
    notes = [json.loads(x) for x in (folder / "page_notes.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(notes) == 1 and len(notes[0]["left_out"]) == 2 and notes[0]["page_seen"] == 1
    # The header "(location | quantity | value)" and the one row: a listed note would add a third line.
    assert server["requests"][1]["messages"][-1]["content"].count(" | ") == 4


def test_numbers_keep_their_digits():
    rows, bad, ended = lr.parse_reply('{"quantity": "p", "value": 4.10, "uncertainty": 0.050}\nEND OF PAGE')
    assert rows[0]["value"] == "4.10" and rows[0]["uncertainty"] == "0.050" and ended and not bad


def test_room_left_from_the_servers_refusal():
    # vLLM 0.35's wording, renderers/params.py; it refuses only a prompt that alone exceeds the context.
    said = ("This model's maximum context length is 40960 tokens. However, your prompt contains 41200 input tokens, "
            "which exceeds this limit even without any output tokens. Please reduce the length of the input prompt.")
    assert lr._room_left(said) < 0
    assert lr._room_left("Bad Request: unknown field") is None


def test_a_rewritten_row_is_kept_once():
    a = {"location": "p.4, Table I, line 1, column P_LaO", "quantity": "p(LaO)", "value": "4.844"}
    b = {"location": "p.4, Table I, line 2, column P_LaO", "quantity": "p(LaO)", "value": "4.844"}  # another line
    c = {"location": "p.4, Table I, line 1 (2234 K), column P_LaO", "quantity": "partial pressure of LaO", "value": "4.844"}
    d = {"location": "p.4, Table II, line 1, column P_NdO", "quantity": "p(NdO)", "value": "4.844"}
    kept, dropped = lr._drop_repeats([a, dict(a), b, c, d])
    assert kept == [a, b, d] and dropped == [a, c]
    text = {"location": "p.2, Results", "quantity": "dH", "value": "5"}
    assert lr._drop_repeats([text, {**text, "quantity": "dS"}])[0] == [text, {**text, "quantity": "dS"}]


def test_same_digits_in_two_columns_of_a_line_are_two_entries():
    a = {"location": "p.6, Table II, row CuCr2O4, column dHmix cubic-cubic", "quantity": "HM_MIX", "value": "0"}
    b = {"location": "p.6, Table II, row CuCr2O4, column dHmix cubic-tetragonal", "quantity": "HM_MIX", "value": "0"}
    c = {"location": "p.6, Table II, line CuCr2O4, column dHmix cubic-cubic", "quantity": "mixing", "value": "0"}
    assert lr._drop_repeats([a, b, c]) == ([a, b], [c])


def test_only_tables_printed_on_the_page_are_read():
    listed = [{"table": "Table I", "lines": 16, "keep": ["p"]}, {"table": "Table II", "lines": 19, "keep": ["p"]}]
    page = "TABLE II\nVAPOR PRESSURES OVER Nd2O3\nTemp., K ..."
    assert lr._on_page(listed, page) == [listed[1]]
    assert lr._on_page(listed, "Results and discussion, as in Table 1.2 of ref. 4") == []
    # A page that refers to both tables in its text; neither is printed there.
    assert lr._on_page(listed, "a\nratio of 0.058 are shown in Table I for lan-\nthanum oxide and in Table II for") == []
    assert lr._on_page(listed, "   ") == listed


def test_every_column_is_named_with_its_code(server):
    listing = json.dumps({"table": "Table I", "lines": 16, "columns": [
        {"heading": "Temp., K", "code": "state"}, {"heading": "P_LaO, atm x 10^6", "code": "VAPOR_PRESSURE"},
        {"heading": "Rate, g cm-2 s-1", "code": "not_kept"}, {"heading": "-R ln K", "code": "gibbs_energy"},
        {"heading": "dH, kcal/mol", "code": "NONE"}]})
    server["replies"] = [(listing + "\nEND OF PAGE", "stop")]
    got = lr._tables(lr.Model(server["url"], "stand-in"), [{"role": "user", "content": "page"}])
    # NONE is the protocol's code for a kept value without an ORCHID code, so that column is read.
    assert got[0]["keep"] == ["P_LaO, atm x 10^6", "-R ln K", "dH, kcal/mol"]
    assert [c["heading"] for c in got[0]["not_kept"]] == ["Temp., K", "Rate, g cm-2 s-1"]


def test_a_minus_heading_gets_the_sign_rules_quoted(project, tmp_path, server, monkeypatch):
    folder = job(project, tmp_path)
    (folder / "LOCAL_RULES.md").write_text("# Rules\n\n9. **Sign.** heading text nine.\n\n38. **Minus.** value is -76.607.\n\n"
                                           "40. **Other.** not this one.\n", encoding="utf-8")
    server["replies"] = [("END OF PAGE", "stop"), ("END OF PAGE", "stop")]
    tables = [{"table": "Table I", "lines": 2, "keep": ["-R ln K", "P_LaO"]}]
    lr._read_tables(lr.Model(server["url"], "stand-in"), [{"role": "user", "content": "page"}], tables, 3, folder)
    first, second = (r["messages"][-1]["content"] for r in server["requests"])
    assert "38. **Minus.** value is -76.607." in first and "9. **Sign.** heading text nine." in first
    assert "40. **Other.**" not in first and "38. **Minus.**" not in second


def test_a_control_character_copied_from_the_text_layer_is_kept():
    rows, bad, _ = lr.parse_reply('{"quote": "is \x0248.89 6 1.25 kJ/mol", "value": "-48.89"}\nEND OF PAGE')
    assert not bad and rows[0]["quote"] == "is \x0248.89 6 1.25 kJ/mol"


def test_minus_heading_with_an_em_dash():
    assert lr.MINUS_HEADING.match("\u2014 R In K_eq") and lr.MINUS_HEADING.match("- R ln K")
    assert not lr.MINUS_HEADING.match("P_NdO, atm")


def test_a_row_from_another_page_is_moved_aside(project, tmp_path, server, monkeypatch):
    """A row whose digits are not on its page but on another page moves to off_page.jsonl; one whose digits are on
    no page stays, since a text layer can lose digits the image shows."""
    folder = job(project, tmp_path)
    monkeypatch.setattr(lr, "_other_pages_text", lambda pdf, page: "p.2: The heat of reaction is 77.7 kcal/mol.")
    stray, lost = row(0, value="77.7", unc=""), row(0, value="88.8", unc="")
    stray["value_printed"], lost["value_printed"] = "77.7", "88.8"
    server["replies"] = [("\n".join(json.dumps(r) for r in (second(), stray, lost)) + "\nEND OF PAGE", "stop")]
    lr.read_job(folder, lr.Model(server["url"], "stand-in"), fix_rounds=0, complete=False, by_column=False)
    kept = [r["value"] for r in pj._jsonl(lr.open_job(folder).output)]
    moved = [json.loads(x) for x in (folder / "off_page.jsonl").read_text(encoding="utf-8").splitlines()]
    assert kept == ["101.7", "88.8"] and [r["value"] for r in moved] == ["77.7"]
    log = json.loads((folder / "local_reader.json").read_text(encoding="utf-8"))
    assert log["pages"]["1"]["off_page"] == 1


def test_job_with_a_shipped_profile_and_rules(project, tmp_path):
    rules = tmp_path / "rules.md"
    rules.write_text("9. A planted rule.", encoding="utf-8")
    folder = lr.make_job(pj.Extraction(project), "T001", "A", tmp_path / "job", "orchid_entries", rules)
    assert (folder / "PROMPT.md").read_text(encoding="utf-8") == \
        (pj.PROFILES / "orchid_entries" / "PROMPT.md").read_text(encoding="utf-8")
    assert (folder / "LOCAL_RULES.md").read_text(encoding="utf-8") == "9. A planted rule."
    with pytest.raises(pj.ProjectError, match="no profile"):
        lr.make_job(pj.Extraction(project), "T001", "A", tmp_path / "job2", "no_such_profile")


def test_a_refused_request_costs_its_step_not_the_paper(project, tmp_path, server):
    """The server refuses the completeness pass for a reason other than length: the rows of the first pass stay, the
    reason is logged with the page, and the reading goes on."""
    folder = job(project, tmp_path)
    server["replies"] = [(json.dumps(second()) + "\nEND OF PAGE", "stop"),
                         (400, '{"error": {"message": "At most 1 image(s) may be provided in one prompt."}}')]
    lr.read_job(folder, lr.Model(server["url"], "stand-in"), fix_rounds=0, by_column=False)
    assert [r["value"] for r in pj._jsonl(lr.open_job(folder).output)] == ["101.7"]
    log = json.loads((folder / "local_reader.json").read_text(encoding="utf-8"))
    assert "At most 1 image" in log["pages"]["1"]["refused"][0]


def test_reader_b_reads_tables_first_at_another_zoom_with_a_seed(project, tmp_path, server, monkeypatch):
    """A reader B job is read as variant B: the table listing comes first, then the columns, then the free pass;
    the page is sent at zoom 2.5 and every request carries a temperature and a fixed seed."""
    folder = job(project, tmp_path, reader="B")
    text = pj.page_text
    monkeypatch.setattr(lr.pj, "page_text", lambda pk, page: text(pk, page) + "\nTable 1. Cp of LuPO4")
    in_table, outside = row(0, location="p.1, Table 1, line 1"), second()
    listing = '{"table": "Table 1", "lines": 1, "keep": ["Cp"]}\nEND OF PAGE'
    server["replies"] = [(listing, "stop"),
                         (json.dumps(in_table) + "\nEND OF PAGE", "stop"),
                         (json.dumps(in_table) + "\n" + json.dumps(outside) + "\nEND OF PAGE", "stop"),
                         ("END OF PAGE", "stop")]
    lr.read_job(folder, lr.Model(server["url"], "stand-in"), fix_rounds=0, complete=False)
    rows = pj._jsonl(lr.open_job(folder).output)
    assert sorted(r["location"] for r in rows) == sorted([in_table["location"], outside["location"]])
    assert 'column "Cp" of Table 1' in server["requests"][1]["messages"][-1]["content"]
    assert all(r["temperature"] == 0.3 and r["seed"] == 7 for r in server["requests"])
    log = json.loads((folder / "local_reader.json").read_text(encoding="utf-8"))
    assert log["variant"] == "B"
    assert json.loads((folder / "views.jsonl").read_text(encoding="utf-8").splitlines()[0])["zoom"] == 2.5
    with pytest.raises(pj.ProjectError, match="one reading is one variant"):
        lr.read_job(folder, lr.Model(server["url"], "stand-in"), variant="A")


def test_reader_a_is_greedy_and_sends_no_seed(project, tmp_path, server):
    folder = job(project, tmp_path)
    server["replies"] = [("END OF PAGE", "stop")]
    lr.read_job(folder, lr.Model(server["url"], "stand-in"), fix_rounds=0, complete=False, by_column=False)
    assert server["requests"][0]["temperature"] == 0.0 and "seed" not in server["requests"][0]


@pytest.mark.parametrize("name", ["Qwen3.8-27B", "deepseek-ai/DeepSeek-V4", "zai-org/GLM-4.6V", "moonshotai/Kimi-VL",
                                  "OpenGVLab/InternVL3-38B", "baidu/ERNIE-4.5-VL", "PaddlePaddle/PaddleOCR-VL"])
def test_a_model_from_a_listed_developer_is_refused(name):
    with pytest.raises(pj.ProjectError, match="prohibited technologies list"):
        lr.Model("http://localhost:1/v1", name)


@pytest.mark.parametrize("name", ["gemma-4-31B-it", "google/gemma-3-27b-it", "mistralai/Mistral-Small-3.2-24B-Instruct-2506",
                                  "meta-llama/Llama-4-Scout-17B-16E-Instruct", "stand-in"])
def test_a_model_from_elsewhere_is_allowed(name):
    lr.Model("http://localhost:1/v1", name)


def test_a_fine_tune_of_a_listed_model_is_refused_by_its_folder(tmp_path):
    from parallax import prohibited
    tuned = tmp_path / "Molmo-8B"
    tuned.mkdir()
    (tuned / "config.json").write_text('{"text_config": {"model_type": "qwen3"}}', encoding="utf-8")
    with pytest.raises(prohibited.ProhibitedModel, match="Alibaba"):
        prohibited.check(str(tuned))
    clean = tmp_path / "gemma-4-31B-it"
    clean.mkdir()
    (clean / "config.json").write_text('{"model_type": "gemma4"}', encoding="utf-8")
    # A card that compares itself with Qwen in its tables is not a model built on Qwen.
    (clean / "README.md").write_text("---\nlicense: apache-2.0\nbase_model: google/gemma-4-31B\n---\n| Qwen3 | 71.2 |\n",
                                     encoding="utf-8")
    prohibited.check(str(clean))
    assert prohibited.main([str(tuned)]) == 1 and prohibited.main([str(clean)]) == 0


def _cell(col, n, value):
    return {"location": f"p.1, Table 1, line {n}, column {col}", "quantity": col, "value": value}


def test_a_column_is_asked_for_by_its_place_and_a_twin_is_read_again(server):
    """A reading wrote the drop solution enthalpies a second time under the heading beside them. A column that gives
    back another column's values is asked for again with its place named, and the new reading replaces it."""
    t = {"table": "Table 1", "lines": 3, "keep": ["a", "b"], "order": ["phase", "a", "b"]}
    col = lambda name, vals: "\n".join(json.dumps(_cell(name, n, v)) for n, v in enumerate(vals, 1)) + "\nEND OF PAGE"  # noqa: E731
    # Both twins are read again: "a" gives the same values back, "b" gives its own.
    server["replies"] = [(col("a", ["1.1", "2.2", "3.3"]), "stop"), (col("b", ["1.1", "2.2", "3.3"]), "stop"),
                         (col("a", ["1.1", "2.2", "3.3"]), "stop"), (col("b", ["4.4", "5.5", "6.6"]), "stop")]
    rows = lr._read_tables(lr.Model(server["url"], "stand-in"), [{"role": "user", "content": "page"}], [t], 5)
    assert [r["value"] for r in rows] == ["1.1", "2.2", "3.3", "4.4", "5.5", "6.6"]
    asks = [req["messages"][-1]["content"] for req in server["requests"]]
    assert 'column 2 of 3 counted from the left: right of "phase", left of "b"' in asks[0]
    assert "the last column" in asks[1] and "same values" not in asks[1]
    assert asks[2].startswith('Your rows for "a"') and asks[3].startswith('Your rows for "b"') and len(asks) == 4


def test_sub_columns_are_listed_one_by_one(server):
    server["replies"] = [('{"table": "Table 1", "lines": 2, "columns": [{"heading": "phase", "code": "state"}, '
                          '{"heading": "x, equilibrium", "code": "NONE"}, {"heading": "x, chemisorbed", "code": "NONE"}]}'
                          "\nEND OF PAGE", "stop")]
    got = lr._tables(lr.Model(server["url"], "stand-in"), [{"role": "user", "content": "page"}])
    assert "sub-column" in server["requests"][0]["messages"][-1]["content"]
    assert got[0]["order"] == ["phase", "x, equilibrium", "x, chemisorbed"]
    assert got[0]["keep"] == ["x, equilibrium", "x, chemisorbed"]


def test_a_row_with_no_value_is_set_aside():
    keep, out = lr._split_non_values([
        {"value": "not printed", "quantity": "x"}, {"value": "R-AlOOH", "material": "R-AlOOH", "quantity": "material"},
        {"value": "gamma-Al2O3", "phases": ["gamma-Al2O3"]}, {"value": "zero", "quantity": "magnetic moment"},
        {"value": "0.00"}, {"value": "<29"}, {"value_printed": "figure only", "property": "Cp"}])
    assert [r.get("value", r.get("value_printed")) for r in keep] == ["zero", "0.00", "<29", "figure only"]
    assert [r["value"] for r in out] == ["not printed", "R-AlOOH", "gamma-Al2O3"]


def test_a_blank_cell_row_is_kept_apart_on_the_page(project, tmp_path, server):
    folder = job(project, tmp_path)
    server["replies"] = [(json.dumps(second()) + "\n" + json.dumps(row(0, value="not printed")) + "\nEND OF PAGE", "stop")]
    lr.read_job(folder, lr.Model(server["url"], "stand-in"), fix_rounds=0, complete=False, by_column=False)
    assert [r["value"] for r in pj._jsonl(lr.open_job(folder).output)] == ["101.7"]
    assert json.loads((folder / "not_values.jsonl").read_text(encoding="utf-8"))["value"] == "not printed"


def test_the_text_is_asked_for_on_a_page_without_a_table(project, tmp_path, server):
    folder = job(project, tmp_path)
    server["replies"] = [("END OF PAGE", "stop"), (json.dumps(second()) + "\nEND OF PAGE", "stop")]
    lr.read_job(folder, lr.Model(server["url"], "stand-in"), fix_rounds=0, complete=False, by_column=False,
                text_every_page=True)
    assert [r["value"] for r in pj._jsonl(lr.open_job(folder).output)] == ["101.7"]
    assert "paragraph by paragraph" in server["requests"][1]["messages"][-1]["content"]


def test_a_caption_with_no_figure_record_is_asked_for(project, tmp_path, server, monkeypatch):
    folder = job(project, tmp_path)
    text = pj.page_text
    monkeypatch.setattr(lr.pj, "page_text", lambda pk, page: text(pk, page) + "\nFigure 2. Cp of LuPO4 against T.")
    record = {"figure_to_read": "Fig. 2", "page": 1, "data": "measured", "markers": 8, "difficulty": "hard",
              "box": [100, 100, 900, 600]}
    server["replies"] = [("END OF PAGE", "stop"), (json.dumps(record) + "\nEND OF PAGE", "stop")]
    lr.read_job(folder, lr.Model(server["url"], "stand-in"), fix_rounds=0, complete=False, by_column=False,
                figures_from_captions=True)
    assert "caption of Figure 2" in server["requests"][1]["messages"][-1]["content"]
    flagged = [json.loads(x) for x in (folder / "figures_to_read.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [f["figure_to_read"] for f in flagged] == ["Fig. 2"]


def _figure_label(series):
    label = {k: v for k, v in second().items() if k not in ("value", "value_printed", "location", "row")}
    label.update(series=series, value_axis="y", other_axis="T / K")
    return json.dumps(label)


def test_a_series_given_as_a_list_of_markers_is_read(project, tmp_path, server):
    folder = job(project, tmp_path)
    record = {"figure_to_read": "Fig. 1", "page": 1, "data": "measured", "markers": 2, "difficulty": "easy",
              "box": [100, 100, 900, 600]}
    axes = {"x_axis": [[0, 0], [1000, 10]], "y_axis": [[1000, 0], [0, 100]],
            "points": [{"series": "this work", "at": [[500, 250], [250, 500]]}]}
    server["replies"] = [(json.dumps(record) + "\nEND OF PAGE", "stop"), (json.dumps(axes), "stop"),
                         (_figure_label("this work") + "\nEND OF PAGE", "stop")]
    lr.read_job(folder, lr.Model(server["url"], "stand-in"), fix_rounds=0, complete=False, by_column=False)
    assert [round(float(r["value"]), 1) for r in pj._jsonl(lr.open_job(folder).output)] == [75.0, 50.0]
    assert "Never fill in an even spacing" in server["requests"][1]["messages"][-1]["content"][1]["text"]


def test_a_figure_of_panels_is_read_one_panel_at_a_time(project, tmp_path, server):
    folder = job(project, tmp_path)
    record = {"figure_to_read": "Fig. 4", "page": 1, "data": "measured", "markers": 2, "difficulty": "easy",
              "box": [100, 100, 900, 600]}
    panels = {"panels": [{"panel": "77 m2/g", "box": [0, 0, 500, 1000]}, {"panel": "166 m2/g", "box": [500, 0, 1000, 1000]}]}
    axes = {"x_axis": [[0, 0], [1000, 10]], "y_axis": [[1000, 0], [0, 100]],
            "points": [{"series": "this work", "at": [500, 250]}]}
    server["replies"] = [(json.dumps(record) + "\nEND OF PAGE", "stop"), (json.dumps(panels), "stop"),
                         (json.dumps(axes), "stop"), (json.dumps(axes), "stop"),
                         (_figure_label("77 m2/g: this work") + "\n" + _figure_label("166 m2/g: this work") +
                          "\nEND OF PAGE", "stop")]
    lr.read_job(folder, lr.Model(server["url"], "stand-in"), fix_rounds=0, complete=False, by_column=False,
                split_panels=True)
    rows = pj._jsonl(lr.open_job(folder).output)
    assert [r["location"] for r in rows] == ["p.1, Fig. 4, 77 m2/g: this work, marker 1",
                                             "p.1, Fig. 4, 166 m2/g: this work, marker 1"]
    assert 'the panel "166 m2/g" of Fig. 4' in server["requests"][3]["messages"][-1]["content"][1]["text"]
    # Each panel is cut from its own half of the figure, closer up than the whole figure.
    views = [json.loads(x) for x in (folder / "views.jsonl").read_text(encoding="utf-8").splitlines()]
    clips = [v.get("clip") for v in views if v.get("clip")]
    assert len(clips) == 3 and clips[1][2] < clips[2][2]


def test_chat_template_settings_go_with_every_request(project, tmp_path, server):
    """vLLM 0.35 has no server-wide default for them, so the reasoning effort travels with each request."""
    folder = job(project, tmp_path)
    server["replies"] = [("END OF PAGE", "stop")]
    model = lr.Model(server["url"], "stand-in", template_kwargs={"reasoning_effort": "medium"})
    lr.read_job(folder, model, fix_rounds=0, complete=False, by_column=False)
    assert server["requests"][0]["chat_template_kwargs"] == {"reasoning_effort": "medium"}
    plain = lr.Model(server["url"], "stand-in")
    server["replies"] = [("x", "stop")]
    plain.ask([{"role": "user", "content": "hi"}])
    assert "chat_template_kwargs" not in server["requests"][1]


def test_an_answer_that_was_all_thinking_is_asked_again_with_less_effort(project, tmp_path, server):
    folder = job(project, tmp_path)
    server["replies"] = [("", "length"), (json.dumps(row(1)) + "\nEND OF PAGE", "stop")]
    model = lr.Model(server["url"], "stand-in", template_kwargs={"reasoning_effort": "medium"},
                     retry_kwargs={"reasoning_effort": "low"})
    out = lr.read_job(folder, model, fix_rounds=0, complete=False, by_column=False)
    assert [r["chat_template_kwargs"]["reasoning_effort"] for r in server["requests"]] == ["medium", "low"]
    assert out["rows"] == 1 and out["pages_not_closed"] == []
    assert out["usage"]["no_answer"] == 1 and out["usage"]["answered_on_retry"] == 1


def test_a_partly_written_answer_goes_on_and_is_not_asked_again(server):
    model = lr.Model(server["url"], "stand-in", retry_kwargs={"reasoning_effort": "low"})
    server["replies"] = [("a line\nhalf a li", "length")]
    assert model.ask([{"role": "user", "content": "hi"}]) == ("a line\nhalf a li", True)
    assert len(server["requests"]) == 1


def test_a_footnote_letter_is_set_aside():
    keep, out = lr._split_non_values([{"value": "e", "quantity": "heat content"}, {"value": "5", "quantity": "x"}])
    assert [r["value"] for r in keep] == ["5"] and [r["value"] for r in out] == ["e"]


def test_temperature_and_seed_reach_the_server(project, tmp_path, server):
    folder = job(project, tmp_path)
    server["replies"] = [("END OF PAGE", "stop")] * 20
    args = ["read", str(folder), "--url", server["url"], "--model", "stand-in", "--temperature", "1.0", "--seed", "3"]
    assert lr.main(args) == 0
    assert server["requests"][0]["temperature"] == 1.0 and server["requests"][0]["seed"] == 3


def _text_row(value, printed, quote, location="p.4, Sec. 3.3", phases=("nano sphalerite",), **more):
    return {"location": location, "value": value, "value_printed": printed, "quote": quote, "phases": list(phases),
            "unit": "nm", "property_code": "NONE", "value_type": "measured", **more}


@pytest.mark.parametrize("value, printed, quote, want", [
    ("-20", "< 20", "coverage < 20 H2O/nm2", "<20"),          # a limit read as a minus
    ("10", "below 10", "stable below 10 nm", "<10"),
    ("216", "at least 216", "would have to be at least 216 kJ/mol", ">=216"),
    ("9", "≤ 9", "a diameter ≤ 9 nm", "<=9"),
    ("1", "1", "R-Al2O3(<1 m2/g, 298 K)", "<1"),                # the sign only in the quote
    ("below 923", "below 923", "prepared at temperatures below 923 K", "<923"),
    ("<-5", "< −5", "x < −5", "<-5"),
])
def test_a_printed_limit_is_put_back(value, printed, quote, want):
    r = _text_row(value, printed, quote)
    lr._keep_limits([r])
    assert r["value"] == want


@pytest.mark.parametrize("value, printed, quote", [
    ("12.2", "12.2 mol.% Cd", "sphalerite forms below 12.2 mol.% Cd"),  # the words belong to the quantity
    ("0.3", "0.3", "for 0.05 < x < 0.3"),                                # the end of an interval
    ("3", "3–9", "particle size (3–9 nm)"),
    ("850", "around 850", "transforms to wurtzite around 850 C"),
])
def test_no_limit_is_made_up(value, printed, quote):
    r = _text_row(value, printed, quote)
    assert lr._keep_limits([r]) == 0 and r["value"] == value


def test_a_scout_note_gets_its_limit_as_printed():
    note = {"location": "p.4", "value_printed": "20", "quote": "coverage < 20 H2O/nm2", "material": "nano sphalerite"}
    lr._keep_limits([note])
    assert note["value_printed"] == "<20"


PAGE = ("The ratio changed from 50:50 and 18 and 8 nm to 80:20 and 25 and 10 nm, respectively. Increasing the "
        "temperature to 300 C resulted in 50% sphalerite with particle size of 20 nm. The value is 1.3 J/m2 for both\n"
        "nano sphalerite and bulk sphalerite.")


def test_one_printed_number_written_twice_is_kept_once():
    first = _text_row("50", "50%", "resulted in 50% sphalerite", "p.4, Sec. 3.4", ("sphalerite",), unit="%")
    again = _text_row("50", "50%", "300 C resulted in 50% sphalerite", "p.4, paragraph 4", ("sphalerite (SP2)",),
                      unit="%")
    kept, dropped = lr._drop_same_spot([first, again], PAGE)
    assert kept == [first] and dropped == [again]


def test_the_copy_that_kept_the_printed_digits_stays():
    ratio = _text_row("0.5", "50:50", "changed from 50:50", "p.4, paragraph 4", ("sphalerite", "wurtzite"), unit="")
    printed = _text_row("50:50", "50:50", "The ratio changed from 50:50", "p.4, Sec. 3.4", ("sphalerite", "wurtzite"),
                        unit="")
    kept, dropped = lr._drop_same_spot([ratio, printed], PAGE)
    assert kept == [printed] and dropped == [ratio]


def test_one_number_for_two_phases_or_another_spot_stays_twice():
    nano = _text_row("1.3", "1.3", "The value is 1.3 J/m2 for both", phases=("nano sphalerite",), unit="J/m2")
    bulk = _text_row("1.3", "1.3", "The value is 1.3 J/m2 for both", phases=("bulk sphalerite",), unit="J/m2")
    size = _text_row("10", "10", "25 and 10 nm, respectively", "p.4, Sec. 3.4", ("nano wurtzite",))
    other = _text_row("10", "10", "a quote that is not on the page 10 nm", "p.4", ("nano wurtzite",))
    kept, dropped = lr._drop_same_spot([nano, bulk, size, other], PAGE)
    assert kept == [nano, bulk, size, other] and dropped == []


def test_table_rows_are_left_to_the_place_check():
    a = _text_row("50", "50%", "resulted in 50% sphalerite", "p.4, Table 2, line 3, column x")
    b = _text_row("50", "50%", "resulted in 50% sphalerite", "p.4, Table 2, line 3, column y")
    assert lr._drop_same_spot([a, b], PAGE) == ([a, b], [])


def test_the_end_of_the_page_before_is_its_last_running_text(tmp_path):
    pdf = tmp_path / "two.pdf"
    doc = pymupdf.open()
    p = doc.new_page(width=600, height=800)
    p.insert_text((40, 40), "Journal of Tests 1 (2001) 1-9")                      # header
    p.insert_textbox(pymupdf.Rect(40, 100, 290, 700), "Left column text that ends early.")
    p.insert_textbox(pymupdf.Rect(310, 100, 560, 600), "Right column. The transition enthalpy between bulk spha-")
    p.insert_textbox(pymupdf.Rect(310, 650, 560, 700), "Fig. 2. A caption under the column.")
    p.insert_text((295, 780), "102")                                             # page number
    doc.new_page(width=600, height=800).insert_textbox(pymupdf.Rect(40, 100, 560, 700),
                                                         "lerite and bulk wurtzite is 3.61 kJ/mol.")
    doc.save(pdf)
    assert lr._page_end(pdf, 1).endswith("The transition enthalpy between bulk spha-")
    assert lr._page_end(pdf, 2).endswith("3.61 kJ/mol.")


def test_page_two_is_sent_with_the_end_of_page_one(project, tmp_path, monkeypatch):
    folder = job(project, tmp_path)
    pk = lr.open_job(folder)
    monkeypatch.setattr(lr, "_page_end", lambda pdf, page: "between bulk spha-")
    monkeypatch.setattr(pj, "page_text", lambda pk, page: "lerite and bulk wurtzite is 3.61")
    monkeypatch.setattr(pj, "page_png", lambda pk, page, zoom: ("", zoom))
    monkeypatch.setattr(pj, "record_view", lambda *a: None)
    two = lr._page_message(pk, 2, 2, 2.0)["content"][0]["text"]
    one = lr._page_message(pk, 1, 2, 2.0)["content"][0]["text"]
    assert "ends with this text:\n\nbetween bulk spha-" in two and "write no row for them" in two
    assert "ends with this text" not in one


class _Answers:
    def __init__(self, text):
        self.text, self.asked = text, []

    def ask(self, messages, max_tokens=None):
        self.asked.append(messages[-1]["content"])
        return self.text, False


def test_an_unreadable_sign_is_read_off_the_image():
    le = _text_row("9", "\x04 9", "a diameter \x04 9 nm will start converting", "p.5, Sec. 4.1")
    neg = _text_row("44.0", "\x0344.0", "bulk water condensation (\x0344.0 kJ/mol)", "p.4, Sec. 3.3")
    plain = _text_row("9.8", "9.8", "at a particle size of 9.8 nm", "p.5, Sec. 4.1")
    model = _Answers('{"n": 1, "sign": "≤"}\n{"n": 2, "sign": "−"}\nEND OF PAGE')
    out = lr._ask_signs(model, [], [le, neg, plain])
    assert le["value"] == "<=9" and neg["value"] == "44.0" and plain["value"] == "9.8"
    assert out == {"asked": 2, "limits": 1, "minus_to_check": ["p.4, Sec. 3.3: 44.0"]}
    assert "[?] 9 nm" in model.asked[0] and "\x04" not in model.asked[0]


def test_no_question_when_every_sign_is_readable():
    model = _Answers("")
    assert lr._ask_signs(model, [], [_text_row("-44.0", "\x0344.0", "(\x0344.0 kJ/mol)")]) == {} and not model.asked


LEVCHENKO_TABLE = ("anatase (a0)\n0.49\n270 (21567)\n6 (7)\n891.8 ( 15.0 (10)\n71.23 ( 1.20\n13.6\nanatase (a1)\n0.46\n"
                   "257 (20529)\n6 (8.1)\n898.0 ( 9.0 (7)\n71.73 ( 0.72\n13.6\nanatase (a2)\n0.27\n218 (17414)\n"
                   "7 (9.3)\n785.4 ( 8.6 (7)\n62.74 ( 0.69\n9.3\n")


def test_a_column_of_two_value_cells_is_found_from_the_text_layer():
    """Levchenko's Table 1 prints "257 (20529)" under "m2/g (m2/mol)" and "6 (8.1)" under "BET (XRD)". A value with
    its uncertainty in a garbled text layer ("71.73 ( 0.72") and a value with a count of drops ("898.0 ( 9.0 (7)")
    are not two-value cells."""
    rows = lambda vals: [_cell("c", n, v) for n, v in enumerate(vals, 1)]  # noqa: E731
    assert lr._second_values(rows(["270", "257", "218"]), LEVCHENKO_TABLE) == "270 (21567)"
    assert lr._second_values(rows(["6", "6", "7"]), LEVCHENKO_TABLE) == "6 (7)"
    assert lr._second_values(rows(["71.23", "71.73", "62.74"]), LEVCHENKO_TABLE) is None
    assert lr._second_values(rows(["891.8", "898.0", "785.4"]), LEVCHENKO_TABLE) is None
    assert lr._second_values(rows(["0.49", "0.46", "0.27"]), LEVCHENKO_TABLE) is None
    # Two cells are not enough to call a column double, nor one cell in five.
    assert lr._second_values(rows(["270", "257"]), LEVCHENKO_TABLE) is None
    assert lr._second_values(rows(["270", "0.46", "0.27", "13.6", "9.3"]), LEVCHENKO_TABLE) is None
    # Radha's Table I gives an uncertainty in the last digits: "5.152 (2)" is one value.
    radha = "m-ZrO2\n5.152 (2)\n5.206 (2)\n5.312 (2)\n98.97 (2)\n44.9 (4)\n130 (20)\n"
    assert lr._second_values(rows(["5.152", "5.206", "5.312", "98.97"]), radha) is None
    assert lr._second_values(rows(["44.9", "130", "98.97"]), radha) is None
    # Barnard's Table V: the facet label of the next line is not a second value.
    barnard = "0.90\n(100)\n1.20\n(101)\n0.75\n(001)\n"
    assert lr._second_values(rows(["0.90", "1.20", "0.75"]), barnard) is None


def test_the_values_in_parentheses_are_asked_for(server):
    t = {"table": "Table 1", "lines": 3, "keep": ["surface area, m2/g (m2/mol)", "H2O content"],
         "order": ["sample", "H2O content", "surface area, m2/g (m2/mol)"]}
    col = lambda name, vals: "\n".join(json.dumps(_cell(name, n, v)) for n, v in enumerate(vals, 1)) + "\nEND OF PAGE"  # noqa: E731
    server["replies"] = [(col("area", ["270", "257", "218"]), "stop"), (col("water", ["0.49", "0.46", "0.27"]), "stop"),
                         (col("area, value in parentheses", ["21567", "20529", "17414"]), "stop")]
    rows = lr._read_tables(lr.Model(server["url"], "stand-in"), [{"role": "user", "content": "page"}], [t], 5,
                           page_text=LEVCHENKO_TABLE)
    assert [r["value"] for r in rows] == ["270", "257", "218", "21567", "20529", "17414", "0.49", "0.46", "0.27"]
    asks = [req["messages"][-1]["content"] for req in server["requests"]]
    assert len(asks) == 3 and 'as in "270 (21567)"' in asks[2] and "values in parentheses" in asks[2]
    # Without the page text nothing is asked a second time.
    server["requests"].clear()
    server["replies"] = [(col("area", ["270", "257", "218"]), "stop"), (col("water", ["0.49", "0.46", "0.27"]), "stop")]
    lr._read_tables(lr.Model(server["url"], "stand-in"), [{"role": "user", "content": "page"}], [t], 5)
    assert len(server["requests"]) == 2


# Ricca 2015, Table 1: the minus is a "2" in a symbol font. McHale 1997: "2163.7 6 8.8" is -163.7 +/- 8.8.
FONT_WORDS = {"20.043": "−0.043", "2163.7": "−163.7", "2876": "28±6", "Å21": "Å−1"}


def test_a_value_copied_with_the_symbol_digit_gets_its_sign_back():
    rows = [{"location": "p.6, Table 1", "quote": "HF 20.043 20.016", "value": "20.043", "value_printed": "20.043"},
            {"location": "p.2", "quote": "2163.7 6 8.8 kJ", "value": "163.7", "value_printed": "163.7"},
            {"location": "p.1", "quote": "28 7 6 nm, 2876 nm for", "value": "2876", "value_printed": "2876"}]
    fixed = lr._true_signs(rows, FONT_WORDS, set())
    assert len(fixed) == 3
    assert (rows[0]["value"], rows[0]["value_printed"]) == ("-0.043", "−0.043")
    assert (rows[1]["value"], rows[1]["value_printed"]) == ("-163.7", "−163.7")
    assert (rows[2]["value"], rows[2]["uncertainty"], rows[2]["uncertainty_printed"]) == ("28", "+/- 6", "±6")


def test_a_real_number_and_a_value_from_elsewhere_are_left_alone():
    rows = [{"location": "p.6", "quote": "a = 20.043 nm", "value": "20.043"},       # 20.043 also stands for itself
            {"location": "p.6", "quote": "about 163.7 kJ", "value": "163.7"},       # quote does not hold 2163.7
            {"location": "p.6", "quote": "HF 20.043", "value": "-0.043", "value_printed": "−0.043"}]
    assert lr._true_signs(rows, FONT_WORDS, {"20.043"}) == []
    assert lr._true_signs(rows[1:2], FONT_WORDS, set()) == []
    assert rows[1]["value"] == "163.7"
