"""Projects and extractor folders: setup questions, PDFs kept in place, a shared prompt and loop."""
import csv
import json

import pymupdf
import pytest

import parallax_mcp.server as srv
from parallax import config
from parallax.cli import main
from parallax.project import Extraction, ProjectError, create_extractor, create_project

QUOTE = "in going from ScPO4 (-209.8 ± 1.0 kJ/mol) to LuPO4"
FILLER = ("The enthalpies of formation of the rare earth orthophosphates were measured by high temperature oxide melt "
          "solution calorimetry in sodium molybdate at 975 K. ")
SECOND = "The heat capacity of LuPO4 at 298 K is 101.7 J/(mol K), measured by DSC."
PROMPT = "# Prompt\n\n## Rules\n\n1. **Copy exactly.** No rounding.\n\n## One row\n\nFields.\n"


def make_pdf(path, extra=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    doc.new_page().insert_textbox(pymupdf.Rect(50, 50, 550, 800),
                                  FILLER + "The trend is regular " + QUOTE + ". " + SECOND + " " + extra + FILLER * 2,
                                  fontsize=10)
    doc.save(path)
    return path


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A private settings file and a stand-in Downloads folder."""
    monkeypatch.setenv("PARALLAX_CONFIG", str(tmp_path / "settings" / "config.json"))
    monkeypatch.setattr(config, "suggested_location", lambda: tmp_path / "Downloads")
    monkeypatch.setattr(srv, "PROJECT", None)
    monkeypatch.setattr(srv, "CURRENT", None)
    (tmp_path / "prompt.md").write_text(PROMPT, encoding="utf-8")
    return tmp_path


def pdfs_under(folder):
    return sorted(p for p in folder.rglob("*") if p.suffix.lower() == ".pdf")


def files_snapshot(folder):
    return {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_setup_asks_location_name_extractor_and_prompt(home, monkeypatch, capsys):
    answers = iter(["", "ORCHID", str(home / "prompt.md"), "originals"])
    asked = []
    monkeypatch.setattr("builtins.input", lambda q: asked.append(q) or next(answers))
    assert main(["setup"]) == 0
    assert str(home / "Downloads") in asked[0]  # Downloads offered first
    assert "Name of the project" in asked[1]
    proj = home / "Downloads" / "ORCHID"
    assert (proj / "project.json").exists() and (proj / "prompt" / "PROMPT.md").read_text(encoding="utf-8") == PROMPT
    ex = proj / "originals_extractor"
    assert all((ex / d).is_dir() for d in ("papers", "output", "packets", "readings")) and (ex / "README.md").exists()
    assert config.location() == home / "Downloads"
    assert "put PDFs in" in capsys.readouterr().out


def test_setup_with_flags_asks_nothing_and_uses_the_bundled_prompt(home, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda q: pytest.fail(f"asked {q!r}"))
    assert main(["setup", "--location", str(home / "elsewhere"), "--name", "HEC"]) == 0
    prompt = (home / "elsewhere" / "HEC" / "prompt" / "PROMPT.md").read_text(encoding="utf-8")
    assert prompt.startswith("# Prompt for a parallax reader") and "{AGENT}" not in prompt
    assert (home / "elsewhere" / "HEC" / "main_extractor").is_dir()
    assert main(["setup", "--name", "HEC"]) == 2  # a project is made once


@pytest.mark.parametrize("bad", ["../escape", "a b", "", "-x", "x" * 70])
def test_names_are_checked(home, bad):
    with pytest.raises(config.ConfigError):
        create_project(home, bad, home / "prompt.md")


def test_pdfs_stay_where_they_are(home):
    proj = create_project(home / "Downloads", "P", home / "prompt.md")
    ex = create_extractor(proj, "main")
    make_pdf(ex.root / "papers" / "Inbox_2001.pdf")
    outside = make_pdf(home / "Downloads" / "Loose_2002.pdf", "Another sample. ")
    assert [r["ledger_id"] for r in ex.add_inbox()] == ["P001"]
    rec = ex.add_paper(ex.next_id(), outside)
    assert rec["ledger_id"] == "P002" and rec["path"] == str(outside.resolve()) and len(rec["sha256"]) == 64
    assert ex.add_inbox() == []  # already entered
    for pid in ("P001", "P002"):
        ex.pack(pid, "A")
    assert pdfs_under(proj) == [ex.root / "papers" / "Inbox_2001.pdf"]  # no copies anywhere in the project


def test_a_changed_or_moved_pdf_is_refused(home):
    proj = create_project(home / "Downloads", "P", home / "prompt.md")
    ex = create_extractor(proj, "main")
    pdf = make_pdf(home / "Downloads" / "Loose_2002.pdf")
    ex.add_paper("P001", pdf)
    make_pdf(pdf, "A changed page. ")
    with pytest.raises(ProjectError, match="has changed since it was added"):
        ex.pack("P001", "A")
    pdf.rename(home / "Downloads" / "moved.pdf")
    with pytest.raises(ProjectError, match="is gone; put it back"):
        ex.pack("P001", "A")


def test_an_existing_extraction_folder_is_read_never_written(home):
    src = home / "Downloads" / "HEC_extraction_folder"
    make_pdf(src / "papers" / "Smith_1990.pdf")
    make_pdf(src / "papers" / "Jones_1991.pdf", "Jones data. ")
    (src / "PROMPT.md").write_text(PROMPT, encoding="utf-8")
    with (src / "paper_list.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["order", "ledger_id", "set", "file", "doi", "pages", "title", "remark"])
        w.writerow([1, "L001", "a", "Smith_1990.pdf", "10.1/s", 1, "Smith", ""])
        w.writerow([2, "L002", "a", "Jones_1991.pdf", "10.1/j", 1, "Jones", ""])
        w.writerow([3, "L003", "a", "Gone_1992.pdf", "10.1/g", 1, "Gone", ""])
    before = files_snapshot(src)
    proj = create_project(home / "Downloads", "HEC", src / "PROMPT.md")
    ex = create_extractor(proj, "carbides", src)
    assert sorted(ex.papers()) == ["L001", "L002"]
    assert ex.papers()["L001"]["doi"] == "10.1/s" and ex.papers()["L001"]["path"].endswith("Smith_1990.pdf")
    assert "Gone_1992.pdf" in (ex.root / "missing_from_source.txt").read_text(encoding="utf-8")
    ex.pack("L001", "A")
    assert files_snapshot(src) == before
    assert pdfs_under(proj) == []


def two_readings(ex, paper, keys):
    """A finds both values, B only the first: one disagreement."""
    pf = ex.papers()[paper]["file"][:-4]
    base = {"paper": pf, "ledger_id": paper, "doi": "", "system": "O-P-Sc", "value_type": "measured",
            "topic": "enthalpy_of_formation", "quantity": "enthalpy of formation", "phases": ["ScPO4"],
            "unit": "kJ/mol", "location": "p.1, Sec. 3", "image_checked": "p.1", "source": "this work",
            "uncertainty_meaning": "not stated"}
    first = {**base, "row": 1, "value": "-209.8", "value_printed": "-209.8", "uncertainty": "1.0",
             "uncertainty_printed": "1.0", "quote": QUOTE}
    second = {**base, "row": 2, "value": "101.7", "value_printed": "101.7", "uncertainty": "not stated",
              "uncertainty_printed": "", "quote": SECOND, "topic": "heat_capacity", "unit": "J/(mol K)",
              "phases": ["LuPO4"], "system": "Lu-O-P"}
    call = lambda name, **a: srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call",  # noqa: E731
                                                  "params": {"name": name, "arguments": a}})["result"]
    for k, rows in ((keys["key_A"], [first, second]), (keys["key_B"], [first])):
        assert not call("reader_write_rows", key=k, rows=rows)["isError"]
        res = json.loads(call("reader_finish", key=k, status="done")["content"][0]["text"])
        assert res.get("errors") == 0, res


def tool(_tool, **args):
    res = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": _tool, "arguments": args}})["result"]
    return json.loads(res["content"][0]["text"])


def test_one_prompt_and_one_loop_across_extractor_folders(home):
    loc = home / "Downloads"
    assert tool("setup_location")["suggested"] == str(loc)
    out = tool("new_project", name="ORCHID", location=str(loc), first_extractor="originals",
               prompt_file=str(home / "prompt.md"))
    assert "error" not in out, out
    make_pdf(loc / "ORCHID" / "originals_extractor" / "papers" / "First_2001.pdf")
    assert tool("add_papers")["added"][0]["paper"] == "P001"
    tool("new_extractor", project="ORCHID", name="ree")
    make_pdf(loc / "ORCHID" / "ree_extractor" / "papers" / "Second_2002.pdf", "REE. ")
    assert tool("add_papers")["added"][0]["paper"] == "P002"  # ids run across the project
    listed = tool("list_projects")["projects"]
    assert listed == [{"project": "ORCHID", "extractors": [{"extractor": "originals", "papers": 1, "open": 1},
                                                          {"extractor": "ree", "papers": 1, "open": 1}]}]

    # ree's readers are packed with the first prompt and start reading.
    keys2 = tool("pack", paper="P002")
    v0 = keys2["prompt_version"]

    tool("use_extractor", project="ORCHID", extractor="originals")
    keys1 = tool("pack", paper="P001")
    two_readings(Extraction(loc / "ORCHID" / "originals_extractor"), "P001", keys1)
    tool("compare", paper="P001")
    item = tool("items", paper="P001")["items"][0]["id"]
    tool("settle", item=item, verdict="A", cause="rule_unclear", basis="p.1", by="Opus")
    settled = home / "settled.jsonl"
    settled.write_text("{}\n", encoding="utf-8")
    assert "error" not in tool("file_paper", paper="P001", output=str(settled), by="Opus")

    # The loop holds every extractor folder of the project until the rule is written.
    tool("use_extractor", project="ORCHID", extractor="ree")
    assert "write the rules from the last round" in tool("pack", paper="P002")["error"]
    rule = tool("add_rule", title="New rule.", text="From originals.", items=[item], by="Opus")
    assert rule["rule"] == 2 and rule["version_before"] == v0
    assert "2. **New rule.**" in (loc / "ORCHID" / "prompt" / "PROMPT.md").read_text(encoding="utf-8")
    assert not (loc / "ORCHID" / "originals_extractor" / "prompt").exists()

    # A reader packed before the rule keeps the prompt it was packed with; a new packing gets the new one.
    from test_mcp import brief
    assert "New rule." not in brief(keys2["key_A"])["prompt"]
    keys2b = tool("pack", paper="P002")
    assert "New rule." in brief(keys2b["key_A"])["prompt"]
    assert keys2b["prompt_version"] == rule["version_after"]

    board = tool("scoreboard")
    assert board["rounds"][0]["papers"] == ["P001"] and board["rounds"][0]["by_cause"]["rule_unclear"] == 1


def test_reader_keys_work_without_a_chosen_extractor(home, monkeypatch):
    loc = home / "Downloads"
    tool("new_project", name="X", location=str(loc), prompt_file=str(home / "prompt.md"))
    make_pdf(loc / "X" / "main_extractor" / "papers" / "A_2001.pdf")
    tool("add_papers")
    keys = tool("pack", paper="P001")
    monkeypatch.setattr(srv, "CURRENT", None)  # a fresh server session: no extractor chosen
    assert tool("reader_brief", key=keys["key_A"])["paper"] == "P001"
    assert "no packet opens" in tool("reader_brief", key="nope")["error"]
    assert "no extractor folder chosen" in tool("status")["error"]


def test_cli_add_and_projects(home, capsys):
    assert main(["setup", "--location", str(home / "Downloads"), "--name", "ORCHID", "--prompt",
                 str(home / "prompt.md")]) == 0
    make_pdf(home / "Downloads" / "ORCHID" / "main_extractor" / "papers" / "A_2001.pdf")
    loose = make_pdf(home / "Downloads" / "B_2002.pdf", "B. ")
    capsys.readouterr()
    assert main(["--in", "ORCHID/main", "add"]) == 0
    assert main(["--in", "ORCHID/main", "add", str(loose), "--id", "O074", "--doi", "10.1/b"]) == 0
    out = capsys.readouterr().out
    assert "P001" in out and "O074" in out and str(loose.resolve()) in out
    assert main(["projects"]) == 0
    assert "main_extractor: 2 papers, 2 open" in capsys.readouterr().out
    assert main(["--in", "ORCHID", "add"]) == 2  # --in needs PROJECT/EXTRACTOR
