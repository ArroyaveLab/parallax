"""parallax-mcp end to end on a generated PDF: two readers through their keys, then the reviewer."""
import base64
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pymupdf
import pytest

import parallax_mcp.server as srv
from parallax.project import Project

QUOTE = "in going from ScPO4 (-209.8 ± 1.0 kJ/mol) to LuPO4"
FILLER = ("The enthalpies of formation of the rare earth orthophosphates were measured by high temperature oxide melt "
          "solution calorimetry in sodium molybdate at 975 K. ")
SECOND = "The heat capacity of LuPO4 at 298 K is 101.7 J/(mol K), measured by DSC."


PROMPT = """# Prompt
Copy exactly.

## Rules

1. **Copy exactly.** No rounding.
2. **Every page is viewed.** Each page as an image,
   then its rows.

## One row

1. **Not a rule.** A numbered step in a later section.
"""


def call(name, **args):
    resp = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": name, "arguments": args}})
    res = resp["result"]
    return json.loads(res["content"][0]["text"]), res


@pytest.fixture
def project(tmp_path, monkeypatch):
    pdf = tmp_path / "Test_2001_Planted.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_textbox(pymupdf.Rect(50, 50, 550, 800),
                                  FILLER + "The trend is regular " + QUOTE + ". " + SECOND + " " + FILLER * 2,
                                  fontsize=10)
    doc.save(pdf)
    prompt = tmp_path / "PROMPT.md"
    prompt.write_bytes(PROMPT.encode("utf-8"))
    Project.create(tmp_path / "proj", prompt)
    monkeypatch.setattr(srv, "PROJECT", tmp_path / "proj")
    out, _ = call("add_paper", paper="T001", pdf=str(pdf), doi="10.0000/test", title="planted")
    assert out["pages"] == 1
    return tmp_path / "proj"


def brief(key):
    """The whole brief as a reader assembles it: part 1, then every part it names, joined by section."""
    first = call("reader_brief", key=key)[0]
    if "error" in first:
        return first
    out, text = dict(first), {"prompt": "", "example_rows": ""}
    for i in range(2, first["parts"] + 1):
        part = call("reader_brief", key=key, part=i)[0]
        assert part["part"] == i and part["parts"] == first["parts"], part
        text[part["section"]] += part["text"]
    return out | text


def row(n, value="-209.8", quote=QUOTE, unc="1.0", **kw):
    base = {"paper": "Test_2001_Planted", "ledger_id": "T001", "doi": "10.0000/test", "row": n, "system": "O-P-Sc",
            "value_type": "measured", "topic": "enthalpy_of_formation", "quantity": "enthalpy of formation",
            "phases": ["ScPO4"], "value": value, "unit": "kJ/mol", "uncertainty": unc or "not stated",
            "uncertainty_meaning": "not stated", "location": "p.1, Sec. 3",
            "quote": quote, "value_printed": value, "uncertainty_printed": unc, "image_checked": "p.1",
            "source": "this work"}
    base.update(kw)
    return base


def test_protocol_lists_every_tool():
    init = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init["result"]["serverInfo"]["name"] == "parallax-mcp"
    tools = srv.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
    names = {t["name"] for t in tools}
    assert {"reader_brief", "reader_page_image", "reader_finish", "pack", "settle", "file_paper"} <= names
    settle = next(t for t in tools if t["name"] == "settle")
    assert settle["inputSchema"]["properties"]["cause"]["enum"][0] == "rule_unclear"
    assert set(settle["inputSchema"]["required"]) == {"item", "verdict", "cause", "basis", "by"}


def test_two_readers_to_a_concluded_paper(project):
    keys, _ = call("pack", paper="T001")
    ka, kb = keys["key_A"], keys["key_B"]
    assert ka != kb

    b = brief(ka)
    assert b["pages"] == 1 and "Copy exactly" in b["prompt"] and "reader_page_image" in b["working_note"]
    assert "Copy exactly" not in json.dumps(call("reader_brief", key=ka)[0])  # part 1 carries no prompt
    assert "parts 1 to" in call("reader_brief", key=ka, part=b["parts"] + 1)[0]["error"]
    text, _ = call("reader_page_text", key=ka, page=1)
    assert QUOTE in " ".join(text["text"].split())
    img, res = call("reader_page_image", key=ka, page=1, zoom=1.0, clip=[0, 0, 1, 0.5])
    assert res["content"][1]["type"] == "image" and res["content"][1]["mimeType"] == "image/png"

    # A finds both values, B only the first: one disagreement.
    sec = row(2, value="101.7", quote=SECOND, unc="", uncertainty_printed="", topic="heat_capacity",
              unit="J/(mol K)", phases=["LuPO4"], system="Lu-O-P")
    call("reader_write_rows", key=ka, rows=[row(1), sec])
    call("reader_write_rows", key=kb, rows=[row(1)])
    chk, _ = call("reader_check", key=ka)
    assert chk["errors"] == 0, chk
    # Each key reaches its own rows only.
    assert call("reader_read_rows", key=ka)[0]["total"] == 2
    assert call("reader_read_rows", key=kb)[0]["total"] == 1

    st, _ = call("status")
    assert st["rows"][0]["next"] == "waiting for reader A, B"
    assert "both readers must pass" in call("compare", paper="T001")[0]["error"]

    assert call("reader_finish", key=ka, status="done")[0]["errors"] == 0
    assert call("reader_finish", key=kb, status="done")[0]["errors"] == 0
    assert "finished" in call("reader_write_rows", key=ka, rows=[row(3)])[0]["error"]

    cmp, _ = call("compare", paper="T001")
    assert cmp["counts"]["agreed"] == 1 and cmp["counts"]["only_A"] == 1 and cmp["disagreements"] == 1
    its, _ = call("items", paper="T001")
    item = its["items"][0]["id"]
    shown, res = call("show_item", item=item)
    assert len(shown["rows"]["A"]) == 1 and shown["rows"]["B"] == []
    assert res["content"][1]["type"] == "image"

    settled = tmp_out = project / "settled.jsonl"
    tmp_out.write_text(json.dumps(row(1)) + "\n" + json.dumps(sec) + "\n", encoding="utf-8")
    assert "settle 1" in call("file_paper", paper="T001", output=str(settled), by="Opus")[0]["error"]
    call("settle", item=item, verdict="A", cause="rule_unclear", basis="p.1 crop", by="Opus")
    assert call("file_paper", paper="T001", output=str(settled), by="Opus")[0]["stage"] == "learning"
    done, _ = call("rule_outcome", item=item, by="Opus", added="84")
    assert done["stage"] == "concluded"


def test_keys_are_secret_and_scoped(project):
    keys, _ = call("pack", paper="T001")
    assert "no packet opens" in call("reader_brief", key="guess")[0]["error"]
    assert "no packet opens" in call("reader_brief", key=keys["key_A"][:-1])[0]["error"]
    # The key itself is stored nowhere in the project, only its hash.
    for f in project.rglob("*"):
        if f.is_file() and f.suffix in (".json", ".jsonl", ".csv", ".md"):
            assert keys["key_A"] not in f.read_text(encoding="utf-8", errors="ignore")
    # Packing again issues new keys; the old ones stop working.
    call("pack", paper="T001")
    assert "no packet opens" in call("reader_brief", key=keys["key_A"])[0]["error"]


def test_finish_rules(project):
    keys, _ = call("pack", paper="T001")
    k = keys["key_A"]
    assert "no rows" in call("reader_finish", key=k, status="done")[0]["error"]
    call("reader_write_rows", key=k, rows=[row(1, value_printed="-209.81")])
    assert "rows with errors" in call("reader_finish", key=k, status="done")[0]["error"]
    assert "needs a note" in call("reader_finish", key=k, status="partial")[0]["error"]
    assert call("reader_finish", key=k, status="partial", note="p.1 table 2 not read")[0]["status"] == "partial"


def test_stdio_server_answers(project):
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "status", "arguments": {}}}]
    # Run this checkout's code, not whichever copy is installed in the environment.
    src = Path(srv.__file__).resolve().parents[1]
    assert src.parent == Path(__file__).resolve().parents[1]
    res = subprocess.run([sys.executable, "-m", "parallax_mcp", "--project", str(project)],
                         input="\n".join(json.dumps(m) for m in msgs) + "\n", capture_output=True, text=True,
                         encoding="utf-8", timeout=60, env={**os.environ, "PYTHONPATH": str(src)})
    out = [json.loads(x) for x in res.stdout.splitlines()]
    assert [o["id"] for o in out] == [1, 2], res.stderr
    assert json.loads(out[1]["result"]["content"][0]["text"])["papers"] == 1


def read_and_settle(proj, paper, pdf, causes):
    """Enter, pack, read (A finds both values, B the first), compare, settle each item with causes[i], file."""
    call("add_paper", paper=paper, pdf=str(pdf), doi="10.0000/test", title="planted")
    keys, _ = call("pack", paper=paper)
    assert "error" not in keys, keys
    sec = row(2, value="101.7", quote=SECOND, unc="", uncertainty_printed="", topic="heat_capacity",
              unit="J/(mol K)", phases=["LuPO4"], system="Lu-O-P")
    paper_field = pdf.stem
    for k, rows in ((keys["key_A"], [row(1), sec]), (keys["key_B"], [row(1)])):
        call("reader_write_rows", key=k, rows=[dict(r, ledger_id=paper, paper=paper_field) for r in rows])
        done = call("reader_finish", key=k, status="done")[0]
        assert done.get("errors") == 0, done
    call("compare", paper=paper)
    its = call("items", paper=paper)[0]["items"]
    assert len(its) == len(causes)
    for it, cause in zip(its, causes, strict=True):
        call("settle", item=it["id"], verdict="A", cause=cause, basis="p.1 crop", by="Opus")
    out = proj / f"{paper}_settled.jsonl"
    out.write_text("{}\n", encoding="utf-8")
    filed = call("file_paper", paper=paper, output=str(out), by="Opus")[0]
    assert "error" not in filed, filed
    return [i["id"] for i in its]


def second_pdf(tmp_path):
    pdf2 = tmp_path / "Test_2002_Planted.pdf"
    shutil.copy(tmp_path / "Test_2001_Planted.pdf", pdf2)
    return pdf2


def test_refining_loop_blocks_the_next_round_until_rules_are_written(project, tmp_path):
    v0 = call("get_prompt")[0]["prompt_version"]
    items1 = read_and_settle(project, "T001", tmp_path / "Test_2001_Planted.pdf", ["rule_unclear"])
    call("add_paper", paper="T002", pdf=str(second_pdf(tmp_path)), doi="10.0000/test", title="planted")
    blocked = call("pack", paper="T002")[0]
    assert "write the rules from the last round" in blocked["error"] and "T001 (1 items)" in blocked["error"]

    out, _ = call("add_rule", title="A value printed in prose is a row.", text="Even when a table repeats it.",
                  items=items1, by="Opus")
    assert out["rule"] == 3 and out["version_before"] == v0 and out["version_after"] != v0
    assert out["open_for_rules"] == []
    prompt = (project / "prompt" / "PROMPT.md").read_text(encoding="utf-8")
    assert prompt.index("3. **A value printed in prose is a row.**") < prompt.index("## One row")
    assert "1. **Not a rule.**" in prompt  # the later section's numbering is left alone
    assert (project / "prompt" / "history" / f"{v0}.md").read_text(encoding="utf-8") == PROMPT
    assert call("status", include_closed=True)[0]["rows"][0]["stage"] == "concluded"
    again = call("add_rule", title="x", text="y", items=items1, by="Opus")[0]
    assert "already has a rule outcome" in again["error"]
    assert call("get_prompt")[0]["prompt_version"] == out["version_after"]  # a refused rule changes nothing

    # Round two is read with the new prompt; its brief carries the new rule.
    keys2 = call("pack", paper="T002")[0]
    assert "A value printed in prose is a row." in brief(keys2["key_A"])["prompt"]
    assert call("get_prompt")[0]["loop_rules"][0]["items"] == items1

    board = call("scoreboard")[0]
    assert board["current_prompt"] == out["version_after"]
    assert [r["prompt_version"] for r in board["rounds"]] == [v0]
    assert board["rounds"][0]["by_cause"]["rule_unclear"] == 1 and board["rounds"][0]["rule_unclear_share"] > 0


def test_a_declined_rule_also_closes_the_loop(project, tmp_path):
    items1 = read_and_settle(project, "T001", tmp_path / "Test_2001_Planted.pdf", ["rule_unclear"])
    done = call("rule_outcome", item=items1[0], by="Opus", declined="layout found in one paper only")[0]
    assert done["stage"] == "concluded"
    call("add_paper", paper="T002", pdf=str(second_pdf(tmp_path)), doi="10.0000/test", title="planted")
    assert "error" not in call("pack", paper="T002")[0]


def test_reader_slips_need_no_rule(project, tmp_path):
    read_and_settle(project, "T001", tmp_path / "Test_2001_Planted.pdf", ["reader_slip"])
    assert call("status", include_closed=True)[0]["rows"][0]["stage"] == "concluded"


def test_a_refused_rule_leaves_prompt_and_ledger_untouched(project, tmp_path):
    items1 = read_and_settle(project, "T001", tmp_path / "Test_2001_Planted.pdf", ["rule_unclear"])
    prompt = (project / "prompt" / "PROMPT.md").read_bytes()
    ledger = (project / "ledger.jsonl").read_bytes()
    for bad in ([*items1, "T001-999"], [items1[0], items1[0]], []):
        assert "error" in call("add_rule", title="t", text="x", items=bad, by="Opus")[0]
    assert "error" in call("add_rule", title=" ", text="x", items=items1, by="Opus")[0]
    assert (project / "prompt" / "PROMPT.md").read_bytes() == prompt
    assert (project / "ledger.jsonl").read_bytes() == ledger
    assert not (project / "prompt" / "rules.jsonl").exists()


def test_cli_add_rule_and_scoreboard(project, tmp_path, capsys):
    from parallax.cli import main
    items1 = read_and_settle(project, "T001", tmp_path / "Test_2001_Planted.pdf", ["rule_unclear"])
    capsys.readouterr()
    assert main(["--project", str(project), "add-rule", *items1, "--title", "T.", "--text", "X.", "--by", "Opus"]) == 0
    assert "rule 3 added" in capsys.readouterr().out
    assert main(["--project", str(project), "scoreboard"]) == 0
    out = capsys.readouterr().out
    assert "papers T001" in out and "rule_unclear=1" in out


def test_a_longer_value_printed_pairs_by_quote_and_the_review_tools_work_on_it(project, tmp_path):
    keys, _ = call("pack", paper="T001")
    odd = row(1, value_printed="ScPO4 -209.8")   # a qualifier before the number; the quote is the same
    call("reader_write_rows", key=keys["key_A"], rows=[row(1)])
    call("reader_write_rows", key=keys["key_B"], rows=[odd])
    for k in (keys["key_A"], keys["key_B"]):
        call("reader_finish", key=k, status="done")

    diff, _ = call("label_diff", paper="T001")
    assert diff["paired"] == 1 and diff["only_A"] == [] and diff["fields"]["value_printed"]["differ"] == 1
    assert diff["fields"]["qualifier_words"]["kinds"][0]["B"] == '["scpo"]'
    assert "unknown fields" in call("label_diff", paper="T001", fields=["nope"])[0]["error"]

    assert call("compare", paper="T001")[0]["counts"]["value_differs"] == 1
    its = call("items", paper="T001")[0]["items"]
    assert len(its) == 1 and its[0]["value"] == "-209.8" and its[0]["value_B"] == "4"
    shown, res = call("show_item", item=its[0]["id"])
    assert len(shown["rows"]["A"]) == 1 and len(shown["rows"]["B"]) == 1

    many, res = call("show_items", items=[its[0]["id"]], crops=True)
    assert many["items"][0]["crop_images"] == [1] and res["content"][1]["type"] == "image"
    bad = call("settle_many", items=[its[0]["id"], "T001-999"], verdict="both", cause="pairing_artifact",
               basis="p.1 crop", by="Opus")[0]
    assert "error" in bad and call("items", paper="T001")[0]["items"][0]["verdict"] is None  # none recorded
    ok, _ = call("settle_many", items=[its[0]["id"]], verdict="both", cause="pairing_artifact", basis="p.1 crop",
                 by="Opus")
    assert ok["settled"] == 1


def test_amend_and_withdraw_a_rule_keep_history(project, tmp_path):
    items1 = read_and_settle(project, "T001", tmp_path / "Test_2001_Planted.pdf", ["rule_unclear"])
    v0 = call("get_prompt")[0]["prompt_version"]
    call("add_rule", title="First.", text="Wrong reference to rule 9.", items=items1, by="Opus")
    v1 = call("get_prompt")[0]["prompt_version"]
    out, _ = call("amend_rule", rule=3, title="First, corrected.", text="Right reference to rule 1.", by="Opus",
                  reason="cross-reference was wrong")
    assert out["action"] == "amended" and out["version_before"] == v1
    prompt = (project / "prompt" / "PROMPT.md").read_text(encoding="utf-8")
    assert "3. **First, corrected.** Right reference to rule 1." in prompt and "Wrong reference" not in prompt
    assert prompt.index("3. **First, corrected.**") < prompt.index("## One row")
    history = project / "prompt" / "history"
    assert (history / f"{v1}.md").exists() and (history / f"{v0}.md").exists()
    out2, _ = call("amend_rule", rule=3, by="Opus", reason="no longer needed")
    assert out2["action"] == "withdrawn"
    assert "3. **Withdrawn.**" in (project / "prompt" / "PROMPT.md").read_text(encoding="utf-8")
    got = call("get_prompt")[0]
    assert [a["action"] for a in got["amendments"]] == ["amended", "withdrawn"] and len(got["loop_rules"]) == 1
    assert "already withdrawn" in call("amend_rule", rule=3, by="Opus", reason="again", text="x")[0]["error"]
    assert "not added by the refining loop" in call("amend_rule", rule=1, by="Opus", reason="x", text="y")[0]["error"]
    assert "reason" in call("amend_rule", rule=3, by="Opus", reason=" ", text="y")[0]["error"]
    assert call("scoreboard")[0]["current_prompt"] == got["prompt_version"]


def test_list_projects_names_a_standalone_folder(project, monkeypatch, tmp_path):
    monkeypatch.setenv("PARALLAX_CONFIG", str(tmp_path / "cfg.json"))
    got, _ = call("list_projects")
    assert got["projects"] == [] and got["standalone_folders"][0]["folder"] == str(project)
    assert got["standalone_folders"][0]["papers"] == 1 and got["standalone_folders"][0]["in_use"]


def test_a_settled_item_can_be_corrected_after_filing(project, tmp_path):
    items1 = read_and_settle(project, "T001", tmp_path / "Test_2001_Planted.pdf", ["reader_slip"])
    assert call("status", include_closed=True)[0]["rows"][0]["stage"] == "concluded"
    out, _ = call("reopen", item=items1[0], reason="verdict was wrong on a second look", by="Opus")
    assert out["reopened"]
    st = call("status")[0]["rows"][0]
    assert st["stage"] == "settling"   # the filed rows rested on the old verdict, so it is filed again
    call("settle", item=items1[0], verdict="B", cause="reader_slip", basis="p.1 crop", by="Opus")
    refiled = project / "refiled.jsonl"
    refiled.write_text("{}\n", encoding="utf-8")
    assert call("file_paper", paper="T001", output=str(refiled), by="Opus")[0]["stage"] == "concluded"


def test_add_rule_drops_a_leading_number_and_repeated_title(project, tmp_path):
    items1 = read_and_settle(project, "T001", tmp_path / "Test_2001_Planted.pdf", ["rule_unclear"])
    call("add_rule", title="3. Prose values count.", text="3. **Prose values count.** Even when a table repeats it.",
         items=items1, by="Opus")
    prompt = (project / "prompt" / "PROMPT.md").read_text(encoding="utf-8")
    assert "3. **Prose values count.** Even when a table repeats it." in prompt and "3. 3." not in prompt
    assert "**Prose values count.** **" not in prompt


def test_a_second_settle_corrects_a_filed_paper_and_shows_what_changed(project, tmp_path):
    items1 = read_and_settle(project, "T001", tmp_path / "Test_2001_Planted.pdf", ["reader_slip"])
    out = call("settle", item=items1[0], verdict="B", cause="text_layer", basis="p.1 crop, second look", by="Opus")[0]
    assert out["stage"] == "ready_to_file"
    item = call("items", paper="T001", include_settled=True)[0]
    assert item["stale_output"].endswith("T001_settled.jsonl")
    entry = item["items"][0]
    assert entry["previous"] == ["A/reader_slip"] and entry["changed_after_filing"] and entry["verdict"] == "B"
    assert call("status")[0]["rows"][0]["stale_output"] == item["stale_output"]
    refiled = project / "T001_corrected.jsonl"
    refiled.write_text("{}\n", encoding="utf-8")
    assert call("file_paper", paper="T001", output=str(refiled), by="Opus")[0]["stage"] == "concluded"
    assert "stale_output" not in call("items", paper="T001", include_settled=True)[0]


def test_a_reader_digitises_a_figure_and_sees_the_grid(project):
    keys, _ = call("pack", paper="T001")
    k = keys["key_A"]
    img, res = call("reader_page_image", key=k, page=1, zoom=1.5, clip=[0, 0, 0.5, 0.5], grid=True)
    assert img["grid"] is True and res["content"][-1]["type"] == "image"
    out, _ = call("reader_digitise", key=k, page=1, zoom=1.5, clip=[0, 0, 0.5, 0.5], x_axis=[[100, 300], [500, 700]],
                  y_axis=[[400, 0], [100, 30]], points=[[300, 250]], figure="Fig. 2", x_label="T (K)")
    p = out["points"][0]
    assert p["y"] == "15.00" and p["figure_for_y"]["calibration"]["zoom"] == 1.5
    bad, _ = call("reader_digitise", key=k, page=1, x_axis=[[100, 300]], y_axis=[[400, 0], [100, 30]],
                  points=[[300, 250]])
    assert "two ticks" in bad["error"]
    assert "error" in call("reader_digitise", key="not-a-key", page=1, x_axis=[[1, 1], [2, 2]],
                           y_axis=[[1, 1], [2, 2]], points=[[1, 1]])[0]
    assert "clip is" in call("reader_page_image", key=k, page=1, clip=[0.5, 0, 0.2, 1])[0]["error"]


def marker_centre(png):
    """Centre, in pixels, of the blue square planted on the big page."""
    pix = pymupdf.Pixmap(png)
    s, n, w = pix.samples, pix.n, pix.width
    hits = [(i % w, i // w) for i in range(pix.width * pix.height)
            if s[i * n + 2] > 200 and s[i * n] < 80 and s[i * n + 1] < 80]
    assert hits, "marker not in the image"
    return sum(x for x, _ in hits) / len(hits) + 0.5, sum(y for _, y in hits) / len(hits) + 0.5


@pytest.fixture
def big_page(tmp_path, monkeypatch):
    """A letter page, then a page as large as the scans of Z. Metallkd. 1996 (2400 x 3400 pt), with a blue square
    centred at (1510, 2010) pt."""
    pdf = tmp_path / "Big_1996_Scan.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "an ordinary page")
    pg = doc.new_page(width=2400, height=3400)
    pg.insert_textbox(pymupdf.Rect(100, 100, 2300, 3300), FILLER * 60, fontsize=24)
    pg.draw_rect(pymupdf.Rect(1500, 2000, 1520, 2020), color=(0, 0, 1), fill=(0, 0, 1))
    doc.save(pdf)
    prompt = tmp_path / "PROMPT.md"
    prompt.write_bytes(PROMPT.encode("utf-8"))
    Project.create(tmp_path / "proj", prompt)
    monkeypatch.setattr(srv, "PROJECT", tmp_path / "proj")
    call("add_paper", paper="B001", pdf=str(pdf), doi="10.0000/big", title="big")
    return call("pack", paper="B001")[0]["key_A"]


@pytest.mark.parametrize("clip", [None, [0.5, 0.5, 1, 1]])
@pytest.mark.parametrize("byte_capped", [False, True])
def test_a_huge_page_is_rendered_within_the_limit_and_its_pixels_map_back(big_page, monkeypatch, clip, byte_capped):
    from parallax import render
    if byte_capped:
        # a cap below this page's PNG, so the zoom is lowered for bytes as well as for pixels
        first = call("reader_page_image", key=big_page, page=2, zoom=2.0, clip=clip)[1]["content"][1]["data"]
        monkeypatch.setattr(render, "MAX_PNG_BYTES", len(base64.b64decode(first)) // 3)
    img, res = call("reader_page_image", key=big_page, page=2, zoom=2.0, clip=clip, grid=True)
    png = base64.b64decode(res["content"][1]["data"])
    pix = pymupdf.Pixmap(png)
    assert max(pix.width, pix.height) <= render.MAX_SIDE_PX and len(png) <= render.MAX_PNG_BYTES * 1.1
    assert img["zoom"] == 2.0 and img["zoom_used"] < 2.0
    cx, cy = marker_centre(png)
    out, _ = call("reader_digitise", key=big_page, page=2, zoom=2.0, clip=clip, x_axis=[[0, 0], [100, 100]],
                  y_axis=[[0, 0], [100, 100]], points=[[cx, cy]], figure="Fig. 1")
    cal = out["points"][0]["figure_for_y"]["calibration"]
    assert cal["zoom"] == pytest.approx(img["zoom_used"], abs=1e-4)
    x0, y0 = (2400 * clip[0], 3400 * clip[1]) if clip else (0, 0)
    assert x0 + cal["pixel"][0] / cal["zoom"] == pytest.approx(1510, abs=1.5)
    assert y0 + cal["pixel"][1] / cal["zoom"] == pytest.approx(2010, abs=1.5)


def test_an_ordinary_page_renders_exactly_as_before(project, tmp_path):
    k = call("pack", paper="T001")[0]["key_A"]
    pg = pymupdf.open(tmp_path / "Test_2001_Planted.pdf")[0]
    for zoom, clip in ((2.0, None), (3.0, None), (6.0, [0, 0, 0.5, 0.5])):
        rect = pymupdf.Rect(clip[0] * pg.rect.width, clip[1] * pg.rect.height, clip[2] * pg.rect.width,
                            clip[3] * pg.rect.height) if clip else None
        before = pg.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=rect).tobytes("png")
        img, res = call("reader_page_image", key=k, page=1, zoom=zoom, clip=clip)
        assert base64.b64decode(res["content"][1]["data"]) == before and "zoom_used" not in img
        out, _ = call("reader_digitise", key=k, page=1, zoom=zoom, clip=clip, x_axis=[[0, 0], [100, 100]],
                      y_axis=[[0, 0], [100, 100]], points=[[10, 10]], figure="Fig. 1")
        assert out["points"][0]["figure_for_y"]["calibration"]["zoom"] == zoom


def test_a_paper_filed_without_items_can_be_taken_back_on_the_users_word(project, tmp_path):
    """P073: filed with no disagreement, then the user decided how a value is recorded; reopen has no item to change."""
    keys, _ = call("pack", paper="T001")
    for k in (keys["key_A"], keys["key_B"]):
        call("reader_write_rows", key=k, rows=[row(1)])
        assert call("reader_finish", key=k, status="done")[0]["errors"] == 0
    assert call("compare", paper="T001")[0]["disagreements"] == 0
    first = project / "T001_settled.jsonl"
    first.write_text(json.dumps(row(1)) + "\n", encoding="utf-8")
    assert call("file_paper", paper="T001", output=str(first), by="Opus")[0]["stage"] == "concluded"
    assert "user_words" in call("unfile", paper="T001", reason="radiance values to a note", user_words=" ",
                                by="Opus")[0]["error"]
    out, _ = call("unfile", paper="T001", reason="radiance values to a note",
                  user_words="record and at the radiance temperature as a note", by="Opus")
    assert out["stage"] == "ready_to_file"
    assert call("status")[0]["rows"][0]["stale_output"] == str(first)
    assert "not filed" in call("unfile", paper="T001", reason="again", user_words="x", by="Opus")[0]["error"]
    second = project / "T001_refiled.jsonl"
    second.write_text(json.dumps(row(1, note="changed")) + "\n", encoding="utf-8")
    assert call("file_paper", paper="T001", output=str(second), by="Opus")[0]["stage"] == "concluded"


def test_the_reviewer_sees_the_misprints_the_readers_noted(project):
    keys, _ = call("pack", paper="T001")
    ka, kb = keys["key_A"], keys["key_B"]
    for k in (ka, kb):
        call("reader_write_rows", key=k, rows=[row(1)])
    noted = {"ledger_id": row(1)["ledger_id"], "location": "p.1", "quote": QUOTE,
             "what": "planted: the sign of the enthalpy disagrees with the abstract"}
    assert "error" not in call("reader_write_misprints", key=kb, misprints=[noted])[0]
    for k in (ka, kb):
        assert call("reader_finish", key=k, status="done")[0]["errors"] == 0
    cmp, _ = call("compare", paper="T001")
    assert cmp["misprints_noted"] == {"A": 0, "B": 1}
    assert call("items", paper="T001")[0]["misprints_noted"] == {"A": 0, "B": 1}
    seen, _ = call("misprints", paper="T001")
    assert seen["A"] == [] and seen["B"][0]["what"] == noted["what"]
    call("report")
    assert "planted: the sign of the enthalpy" in (project / "report.html").read_text(encoding="utf-8")
