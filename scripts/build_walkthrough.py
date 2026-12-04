"""Write examples/walkthrough.ipynb from the cells below and run it, so the saved notebook carries real outputs.

    python scripts/build_walkthrough.py

Needs the notebook extra (pip install -e .[notebook]). The run uses a throwaway folder and settings file, never the
user's own projects, and prints no absolute path, so the saved outputs hold nothing of the machine they ran on.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import nbformat
from nbclient import NotebookClient

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "examples" / "walkthrough.ipynb"

CELLS: list[tuple[str, str]] = [
    ("md", """# parallax walkthrough

Two independent readers extract every printed value of a paper; a reviewer settles each place they disagree on the
page image; every disagreement that comes from an unclear prompt becomes a new prompt rule, so the next paper's
readers disagree less. A third reader, the scout, lists every property of a material printed with a value, without the
prompt's categories, so a value nobody asked for is not lost; the user decides each one the pair did not read.

This notebook runs one full round with a scout and a second round with the refined prompt. In real use each reading
is done by a `parallax-reader` or `parallax-scout` agent through parallax-mcp, holding only its own key. Here the
readings are written by hand, so the notebook runs anywhere in a few seconds. The paper is a one-page PDF generated
below."""),
    ("code", """import json
import os
import tempfile
from pathlib import Path

import pymupdf
from IPython.display import HTML, Image, display

work = Path(tempfile.mkdtemp(prefix="parallax_walkthrough_"))
os.environ["PARALLAX_CONFIG"] = str(work / "config.json")  # keep this run out of your own parallax settings

from parallax import config, report
from parallax.project import create_extractor, create_project, finish, write_lines
from parallax.state import Kind"""),
    ("md", """## A paper to read

One page that prints two values: an enthalpy of formation with its uncertainty, and a heat capacity in a sentence.
Two copies under different names stand in for two papers."""),
    ("code", """FILLER = ("The enthalpies of formation of the rare earth orthophosphates were measured by high "
          "temperature oxide melt solution calorimetry in sodium molybdate at 975 K. ")
QUOTE = "in going from ScPO4 (-209.8 ± 1.0 kJ/mol) to LuPO4"
SECOND = "The heat capacity of LuPO4 at 298 K is 101.7 J/(mol K), measured by DSC."

downloads = work / "Downloads"   # where PDFs usually arrive
downloads.mkdir()
for name in ("Demo_2001_Phosphates", "Demo_2002_Phosphates"):
    doc = pymupdf.open()
    doc.new_page().insert_textbox(pymupdf.Rect(50, 50, 550, 800),
                                  FILLER + "The trend is regular " + QUOTE + ". " + SECOND + " " + FILLER * 2,
                                  fontsize=10)
    doc.save(downloads / f"{name}.pdf")
sorted(p.name for p in downloads.iterdir())"""),
    ("md", """## A project and an extractor folder

`python -m parallax setup` asks these questions; here they are answered in code. The project holds one prompt (the
bundled oxide thermochemistry prompt) and extractor folders. A PDF is entered where it sits, with a fingerprint;
nothing is copied."""),
    ("code", """config.set_location(downloads)
project = create_project(downloads, "demo")
ex = create_extractor(project, "main")
rec = ex.add_paper("D001", downloads / "Demo_2001_Phosphates.pdf", doi="10.0000/demo.1", title="Demo phosphates")
print("prompt version", ex.prompt_version())
print({k: rec[k] for k in ("ledger_id", "file", "pages")}, "fingerprint", rec["sha256"][:12])
print("PDFs inside the project:", len(list(project.rglob("*.pdf"))))"""),
    ("md", """## Three sealed readings

`pack` builds one packet per reader and returns its key; reader `S` is the scout. A key opens its own packet only:
the paper, the prompt as it was at packing (the scout gets its own prompt, never the pair's), and its own rows. Only
the key's hash is stored."""),
    ("code", """keys = {r: ex.pack("D001", r) for r in "ABS"}
print(ex.ledger.paper("D001").next_action())

def row(n, paper, ledger_id, value, quote, unc="", **kw):
    base = {"paper": paper, "ledger_id": ledger_id, "doi": ex.papers()[ledger_id]["doi"], "row": n, "system": "O-P-Sc",
            "value_type": "measured", "topic": "enthalpy_of_formation", "quantity": "enthalpy of formation",
            "phases": ["ScPO4"], "value": value, "unit": "kJ/mol", "uncertainty": unc or "not stated",
            "uncertainty_meaning": "not stated", "location": "p.1",
            "quote": quote, "value_printed": value, "uncertainty_printed": unc, "image_checked": "p.1",
            "source": "this work"}
    return base | kw

def heat_capacity(n, paper, ledger_id):
    return row(n, paper, ledger_id, "101.7", SECOND, topic="heat_capacity", quantity="heat capacity",
               unit="J/(mol K)", phases=["LuPO4"], system="Lu-O-P")"""),
    ("md", """Reader A writes both values. Reader B writes the enthalpy only: it read the heat capacity in running prose
as background, not as a reported value. Each checks its rows and finishes."""),
    ("code", """paper = "Demo_2001_Phosphates"
readings = {"A": [row(1, paper, "D001", "-209.8", QUOTE, "1.0"), heat_capacity(2, paper, "D001")],
            "B": [row(1, paper, "D001", "-209.8", QUOTE, "1.0")]}
for r, rows in readings.items():
    pk = ex.open_packet(keys[r])
    write_lines(pk, pk.output, rows, "replace")
    print(r, finish(ex, pk, "done"))"""),
    ("md", """The scout writes each value with the material and property as the page names them. It lists the two values
and one more: the temperature of the calorimeter, printed in the first sentence."""),
    ("code", """CALORIMETRY = ("measured by high temperature oxide melt solution calorimetry "
               "in sodium molybdate at 975 K")

def scout_row(n, material, prop, value, unit, quote):
    return {"paper": paper, "ledger_id": "D001", "row": n, "material": material, "property": prop,
            "value_printed": value, "unit": unit, "source": "this work", "location": "p.1, text", "quote": quote,
            "image_checked": "p.1", "note": ""}

pk = ex.open_packet(keys["S"])
write_lines(pk, pk.output, [scout_row(1, "ScPO4", "enthalpy of formation", "-209.8", "kJ/mol", QUOTE),
                            scout_row(2, "LuPO4", "heat capacity at 298 K", "101.7", "J/(mol K)", SECOND),
                            scout_row(3, "orthophosphates", "calorimeter temperature", "975", "K", CALORIMETRY)],
            "replace")
print("S", finish(ex, pk, "done"))"""),
    ("md", """## Compare and settle

Readings are paired on the page and the printed number. Every line that is not agreed becomes a disagreement with
its own id. The reviewer looks at both readers' rows and the page image, then records whose reading the page
supports and why they differed."""),
    ("code", """print(ex.compare("D001"))
item = next(iter(ex.ledger.paper("D001").items.values()))
print(item.id, item.status, "p." + item.page, item.value)
shown = ex.item_rows(item.id)
print({r: [x["value"] for x in rows] for r, rows in shown["rows"].items()})
display(Image(data=ex.page_crop("D001", 1, item.value, zoom=2)))"""),
    ("md", """The page prints the heat capacity as this work's own measurement, so reader A is right. Both readings
follow the prompt as written, which does not say whether a value stated in running prose is a row: the cause is
`rule_unclear`, the kind a new rule removes."""),
    ("code", """ex.ledger.record(Kind.SETTLED, "D001", "reviewer", item=item.id, verdict="A", cause="rule_unclear",
                 basis="p.1 image, second sentence")
settled = ex.root / "output" / "D001_settled.jsonl"
settled.write_text("".join(json.dumps(r) + "\\n" for r in readings["A"]), encoding="utf-8")
print(ex.ledger.paper("D001").stage.value, "-", ex.ledger.paper("D001").next_action())"""),
    ("md", """## The scout's candidates

`filter_candidates` links each scout value to the pair's rows that print the same value on the same page with a
matching quote. Linked values are shown, never hidden; every other one waits for the user. The paper can be filed
once its candidates are filtered; it is concluded only when the user has decided them."""),
    ("code", """print(ex.filter_candidates("D001"))
ex.ledger.record(Kind.FILED, "D001", "reviewer", output=str(settled.relative_to(ex.root)))
print(ex.ledger.paper("D001").stage.value, "-", ex.ledger.paper("D001").next_action())
for g in ex.candidate_groups("D001"):
    for c in g["candidates"]:
        print(c["id"], g["property"], c["value"], "p." + c["page"])
covered = [c for g in ex.candidate_groups("D001", include_covered=True) for c in g["candidates"] if c["covered_by"]]
print({c["id"]: c["covered_by"] for c in covered})"""),
    ("md", """The user, not the reviewer, decides an open candidate, and the decision keeps the user's own words. Here
the calorimeter temperature is a setting of the method, not a property of a material. A candidate the user calls
relevant would instead get a rule for the pair, through the loop below."""),
    ("code", """out = ex.decide_candidates(["D001-S3"], "not_relevant", by="reviewer",
                           user_words="a method setting, not a property; skip it",
                           reason="calorimeter temperature, a method setting")
print(out["decided"], out["decision"], "-", out["next"]["D001"])"""),
    ("md", """## The refining loop

The next paper cannot be packed while a `rule_unclear` disagreement has no rule (or a written reason for none)."""),
    ("code", """ex.add_paper("D002", downloads / "Demo_2002_Phosphates.pdf", doi="10.0000/demo.2", title="Demo 2")
try:
    ex.pack("D002", "A")
except Exception as e:
    print("refused:", e)"""),
    ("code", """out = ex.add_rule("A value stated in prose is a row.",
                  "A number the paper reports as its own result is a row wherever it is printed: in a table, a "
                  "figure or a sentence.", [item.id], by="reviewer")
print(out)
prompt = (ex.prompt_dir / "PROMPT.md").read_text(encoding="utf-8")
print(prompt[prompt.index(f"{out['rule']}. **"):].split("\\n\\n")[0])
print(ex.ledger.paper("D001").stage.value)"""),
    ("md", """## Round two, read with the new rule

Both readers now write the heat capacity, and the comparison finds nothing to settle."""),
    ("code", """keys = {r: ex.pack("D002", r) for r in "AB"}
paper = "Demo_2002_Phosphates"
for r in "AB":
    pk = ex.open_packet(keys[r])
    write_lines(pk, pk.output, [row(1, paper, "D002", "-209.8", QUOTE, "1.0"), heat_capacity(2, paper, "D002")],
                "replace")
    finish(ex, pk, "done")
print(ex.compare("D002"))
settled = ex.root / "output" / "D002_settled.jsonl"
settled.write_text("{}\\n", encoding="utf-8")
ex.ledger.record(Kind.FILED, "D002", "reviewer", output=str(settled.relative_to(ex.root)))
for r in ex.scoreboard()["rounds"]:
    print(r["prompt_version"], r["papers"], f"disagreement {r['disagreement_share']:.0%}",
          f"prompt unclear {r['rule_unclear_share']:.0%}")
    if "scout" in r:
        print("   scout", {k: r["scout"][k] for k in ("candidates", "covered", "relevant", "undecided")})"""),
    ("md", """## The report

`python -m parallax report` (or the `report` tool of parallax-mcp) writes one page for the project: every paper's
stage, the disagreement per prompt version, its causes, the rules added, and what is still open."""),
    ("code", """path = report.write(ex)
print(path.relative_to(work))
display(HTML(path.read_text(encoding="utf-8")))"""),
]


def build() -> nbformat.NotebookNode:
    nb = nbformat.v4.new_notebook()
    nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
    nb.cells = [nbformat.v4.new_markdown_cell(src) if kind == "md" else nbformat.v4.new_code_cell(src)
                for kind, src in CELLS]
    return nb


def main() -> int:
    nb = build()
    # The kernel imports this checkout's parallax, not whichever copy the environment has installed.
    os.environ["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + os.environ.get("PYTHONPATH", "")
    NotebookClient(nb, timeout=120, kernel_name="python3", resources={"metadata": {"path": str(ROOT)}}).execute()
    for cell in nb.cells:
        cell.metadata.pop("execution", None)  # timings change on every run; keep the file stable
    OUT.parent.mkdir(exist_ok=True)
    nbformat.write(nb, OUT)
    text = OUT.read_text(encoding="utf-8")
    leaks = [s for s in (str(Path.home()), Path.home().name + "\\\\", "AppData") if s in text]
    if leaks:
        print(f"refused: the outputs name this machine ({leaks}); fix the cell that prints a path", file=sys.stderr)
        return 1
    print(f"{OUT.relative_to(ROOT)}: {len(nb.cells)} cells, all ran")
    return 0


if __name__ == "__main__":
    sys.exit(main())
