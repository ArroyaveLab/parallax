"""parallax command line. Every command that changes a paper's state writes one event to the extractor's ledger.

    parallax setup                           asks where projects live (Downloads offered), the project's name, its
                                             first extractor folder and the prompt; flags answer without asking
    parallax projects                        every project and extractor folder, with open papers
    parallax new-extractor ORCHID ree_carbonates [--from FOLDER]   another extractor folder in a project
    parallax --in ORCHID/originals add [PDF ...]   enter PDFs where they sit (no PDF given: every new one in papers/)
    parallax init DIR --prompt PROMPT.md [--examples example_rows.jsonl]   a standalone folder outside any project
    parallax status                          open papers, their stage and next action
    parallax list O074 --title "Hayun 2012"
    parallax packed O074 --reader A --prompt-version 3f2a...
    parallax returned O074 --reader A --status done
    parallax check FOLDER [FILE ...]         run the row checker on a reader folder
    parallax checked O074 --reader A --errors 0
    parallax compare O074 --a A.jsonl --b B.jsonl
    parallax items O074                      open disagreements and their item numbers
    parallax settle O074-012 --verdict A --cause reader_slip --basis "p.3 image, Table 2" --by Opus
    parallax add-rule --title "..." --text "..." O074-012 [O074-015 ...] --by Opus   the refining loop
    parallax add-rule --title "..." --text "..." --basis "O108 rows 12-40: value_type" --by Opus   no item behind it
    parallax rule O074-012 --declined "reason" --by Opus   (or --added N for a rule written by hand)
    parallax scoreboard                      disagreement per prompt version
    parallax report                          a one-page report.html of the project, for reading in a browser
    parallax file O074 --output output/O074_x.jsonl --by Opus
    parallax drop O074 --reason "no data" --by Michael

The commands on papers act on one extractor folder: --in PROJECT/EXTRACTOR under the configured location, or
--project FOLDER (default: the current folder).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import compare as cmp
from . import config, rows
from .state import Cause, Kind, Ledger, LedgerError, Reader, Stage, Verdict


def _paper_of(item: str) -> str:
    return item.rsplit("-", 1)[0]


def status(ledger: Ledger, show_all: bool) -> int:
    papers = list(ledger.papers.values()) if show_all else ledger.open_papers()
    done = sum(p.stage is Stage.CONCLUDED for p in ledger.papers.values())
    dropped = sum(p.stage is Stage.DROPPED for p in ledger.papers.values())
    print(f"{len(ledger.papers)} papers: {done} concluded, {dropped} dropped, {len(ledger.open_papers())} open")
    for p in papers:
        line = f"{p.id:<8} {p.stage.value:<17} {p.next_action()}"
        print(line.rstrip())
    return 0


def show_items(p, show_all: bool) -> int:
    for i in p.items.values():
        if show_all or not i.settled or not i.learned:
            done = f"{i.verdict.value} {i.cause.value}" if i.settled else "open"
            rule = f" rule {i.rule}" if i.rule else (" needs a rule outcome" if i.settled and not i.learned else "")
            print(f"{i.id}  p.{i.page:<4} {i.status:<16} {i.value:<14} {done}{rule}")
    return 0


def ask(question: str, default: str = "") -> str:
    shown = f"{question} [{default}]: " if default else f"{question}: "
    answer = input(shown).strip()
    return answer or default


def setup(a) -> int:
    """Ask for whatever the flags did not give, then make the project and its first extractor folder."""
    from .project import create_extractor, create_project

    known = config.location() or config.suggested_location()
    loc = a.location or (known if a.name else Path(ask("Where should parallax projects live", str(known))))
    config.set_location(loc)
    name = a.name or ask("Name of the project (a folder of that name is made there, e.g. ORCHID)")
    config.check_name(name, "project")
    folder = config.project_folder(name, config.location())
    if (folder / config.PROJECT_FILE).exists():
        print(f"{folder} is already a project; add an extractor folder with new-extractor")
        return 2
    prompt = a.prompt
    if prompt is None and not a.name and not a.profile:
        given = ask("Prompt file to start from (blank: the bundled oxide thermochemistry prompt)")
        prompt = Path(given) if given else None
    folder = create_project(config.location(), name, prompt, a.examples, profile=a.profile)
    ext = a.extractor or (ask("Name of its first extractor folder", "main") if not a.name else "main")
    ex = create_extractor(folder, ext, a.source)
    print(f"project {folder}\n  prompt {folder / 'prompt' / 'PROMPT.md'} (version {ex.prompt_version()})\n"
          f"  extractor folder {ex.root}\n  put PDFs in {ex.root / 'papers'}, then: "
          f"python -m parallax --in {name}/{ex.root.name.removesuffix(config.EXTRACTOR_SUFFIX)} add")
    if a.source:
        print(f"  {len(ex.papers())} papers entered where they sit in {a.source}")
    return 0


def projects() -> int:
    from .project import Extraction, ProjectError

    loc = config.require_location()
    print(f"projects in {loc}")
    for proj in config.projects(loc):
        print(f"{proj.name}")
        for f in config.extractors(proj):
            try:
                ex = Extraction(f)
            except ProjectError as e:
                print(f"  {f.name}: {e}")
                continue
            print(f"  {f.name}: {len(ex.papers())} papers, {len(ex.ledger.open_papers())} open")
    return 0


def resolve(a) -> Path:
    if a.into:
        proj, _, ext = a.into.partition("/")
        if not ext:
            raise config.ConfigError("--in takes PROJECT/EXTRACTOR, e.g. ORCHID/originals")
        return config.extractor_folder(config.project_folder(proj), ext)
    return a.project


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="parallax")
    ap.add_argument("--project", type=Path, default=Path.cwd(), help="an extractor folder (default: here)")
    ap.add_argument("--in", dest="into", help="PROJECT/EXTRACTOR under the configured location")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("setup")
    s.add_argument("--location", type=Path)
    s.add_argument("--name", help="the project's name; giving it answers every question without asking")
    s.add_argument("--extractor", help="the first extractor folder's name (default main)")
    s.add_argument("--prompt", type=Path)
    s.add_argument("--examples", type=Path)
    s.add_argument("--profile", help="a bundled prompt by name: oxide_thermochemistry (full) or orchid_entries (short)")
    s.add_argument("--from", dest="source", type=Path, help="an existing extraction folder whose PDFs to enter")

    sub.add_parser("projects")

    s = sub.add_parser("new-extractor")
    s.add_argument("project")
    s.add_argument("name")
    s.add_argument("--from", dest="source", type=Path)

    s = sub.add_parser("add")
    s.add_argument("pdfs", nargs="*", type=Path)
    s.add_argument("--id", help="ledger id for a single PDF (default: the next P###)")
    s.add_argument("--doi", default="")
    s.add_argument("--title", default="")

    s = sub.add_parser("init")
    s.add_argument("dir", type=Path)
    s.add_argument("--prompt", type=Path, required=True)
    s.add_argument("--examples", type=Path)

    s = sub.add_parser("status")
    s.add_argument("--all", action="store_true", help="concluded and dropped papers too")

    s = sub.add_parser("items")
    s.add_argument("paper")
    s.add_argument("--all", action="store_true", help="settled ones too")

    s = sub.add_parser("list")
    s.add_argument("paper")
    s.add_argument("--title", default="")

    s = sub.add_parser("packed")
    s.add_argument("paper")
    s.add_argument("--reader", choices=[r.value for r in Reader], required=True)
    s.add_argument("--prompt-version", required=True)

    s = sub.add_parser("returned")
    s.add_argument("paper")
    s.add_argument("--reader", choices=[r.value for r in Reader], required=True)
    s.add_argument("--status", choices=["done", "partial"], required=True)

    s = sub.add_parser("check")
    s.add_argument("folder", type=Path)
    s.add_argument("files", nargs="*")

    s = sub.add_parser("checked")
    s.add_argument("paper")
    s.add_argument("--reader", choices=[r.value for r in Reader], required=True)
    s.add_argument("--errors", type=int, required=True)

    s = sub.add_parser("compare")
    s.add_argument("paper")
    s.add_argument("--a", type=Path, required=True)
    s.add_argument("--b", type=Path, required=True)

    s = sub.add_parser("settle")
    s.add_argument("item")
    s.add_argument("--verdict", choices=[v.value for v in Verdict], required=True)
    s.add_argument("--cause", choices=[c.value for c in Cause], required=True)
    s.add_argument("--basis", required=True, help="what was looked at, e.g. 'p.3 image, Table 2 row x=0.2'")
    s.add_argument("--note", default="")
    s.add_argument("--by", required=True)

    s = sub.add_parser("reopen")
    s.add_argument("item")
    s.add_argument("--reason", required=True)
    s.add_argument("--by", required=True)

    s = sub.add_parser("add-rule")
    s.add_argument("items", nargs="*")
    s.add_argument("--basis", default="", help="papers and rows behind a rule that settles no item")
    s.add_argument("--title", required=True)
    s.add_argument("--text", required=True)
    s.add_argument("--by", required=True)

    sub.add_parser("scoreboard")
    sub.add_parser("report")

    s = sub.add_parser("rule")
    s.add_argument("item")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--added", help="the rule number added to the prompt")
    g.add_argument("--declined", help="why no rule is added")
    s.add_argument("--by", required=True)

    s = sub.add_parser("file")
    s.add_argument("paper")
    s.add_argument("--output", required=True)
    s.add_argument("--by", required=True)

    s = sub.add_parser("drop")
    s.add_argument("paper")
    s.add_argument("--reason", required=True)
    s.add_argument("--by", required=True)

    a = ap.parse_args(argv)
    from .project import Extraction, ProjectError, create_extractor

    try:
        if a.cmd == "setup":
            return setup(a)
        if a.cmd == "projects":
            return projects()
        if a.cmd == "new-extractor":
            ex = create_extractor(config.project_folder(a.project), a.name, a.source)
            print(f"extractor folder {ex.root}, {len(ex.papers())} papers")
            return 0
        a.project = resolve(a)
        if a.cmd == "add":
            ex = Extraction(a.project)
            if not a.pdfs:
                added = ex.add_inbox()
            elif a.id and len(a.pdfs) == 1:
                added = [ex.add_paper(a.id, a.pdfs[0], a.doi, a.title)]
            elif a.id:
                raise ProjectError("--id names one PDF; give one PDF with it")
            else:
                added = [ex.add_paper(ex.next_id(), pdf) for pdf in a.pdfs]
            for r in added:
                print(f"{r['ledger_id']}  {r['pages']} pages  {r['path'] or 'papers/' + r['file']}")
            print(f"{len(added)} papers entered")
            return 0
        if a.cmd == "report":
            from . import report

            print(report.write(Extraction(a.project)))
            return 0
    except (config.ConfigError, ProjectError, LedgerError) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    if a.cmd == "init":
        from .project import Project

        p = Project.create(a.dir, a.prompt, a.examples)
        print(f"project {p.root}, prompt version {p.prompt_version()}")
        return 0
    if a.cmd in ("add-rule", "scoreboard"):
        from .project import Project, ProjectError

        try:
            p = Project(a.project)
            if a.cmd == "scoreboard":
                b = p.scoreboard()
                print(f"current prompt {b['current_prompt']}")
                for r in b["rounds"]:
                    causes = " ".join(f"{k}={v}" for k, v in r["by_cause"].items() if v)
                    print(f"{r['prompt_version']}  papers {' '.join(r['papers'])}  lines {r['lines']}  "
                          f"disagree {r['disagreement_share']:.1%}  rule_unclear {r['rule_unclear_share']:.1%}  "
                          f"unsettled {r['unsettled']}  {causes}")
                return 0
            out = p.add_rule(a.title, a.text, a.items, a.by, a.basis)
            print(f"rule {out['rule']} added; prompt {out['version_before']} -> {out['version_after']}")
            return 0
        except (ProjectError, LedgerError) as e:
            print(f"refused: {e}", file=sys.stderr)
            return 2
    if a.cmd == "check":
        return rows.main(a.files, a.folder)

    try:
        ledger = Ledger(a.project / "ledger.jsonl")
        if a.cmd == "status":
            return status(ledger, a.all)
        if a.cmd == "items":
            return show_items(ledger.paper(a.paper), a.all)
        if a.cmd == "list":
            ledger.record(Kind.LISTED, a.paper, "parallax", title=a.title)
        elif a.cmd == "packed":
            ledger.record(Kind.PACKED, a.paper, "parallax", reader=a.reader, prompt_version=a.prompt_version)
        elif a.cmd == "returned":
            ledger.record(Kind.RETURNED, a.paper, "parallax", reader=a.reader, status=a.status)
        elif a.cmd == "checked":
            ledger.record(Kind.CHECKED, a.paper, "parallax", reader=a.reader, errors=a.errors)
        elif a.cmd == "compare":
            ledger.allowed(Kind.COMPARED, a.paper, "parallax", counts={"pending": 1})
            counts, items = cmp.compare_paper(a.paper, a.a, a.b, a.project / "readings")
            ledger.record(Kind.COMPARED, a.paper, "parallax", counts=counts, items=items)
            print(" ".join(f"{k}={v}" for k, v in counts.items()))
        elif a.cmd == "settle":
            ledger.record(Kind.SETTLED, _paper_of(a.item), a.by, item=a.item, verdict=a.verdict, cause=a.cause,
                          basis=a.basis, note=a.note)
        elif a.cmd == "reopen":
            ledger.record(Kind.REOPENED, _paper_of(a.item), a.by, item=a.item, reason=a.reason)
        elif a.cmd == "rule":
            if a.added:
                ledger.record(Kind.RULE_ADDED, _paper_of(a.item), a.by, item=a.item, rule=a.added)
            else:
                ledger.record(Kind.RULE_DECLINED, _paper_of(a.item), a.by, item=a.item, reason=a.declined)
        elif a.cmd == "file":
            ledger.record(Kind.FILED, a.paper, a.by, output=a.output)
        elif a.cmd == "drop":
            ledger.record(Kind.DROPPED, a.paper, a.by, reason=a.reason)
    except LedgerError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    pid = _paper_of(a.item) if hasattr(a, "item") else a.paper
    p = ledger.papers[pid]
    print(f"{p.id} {p.stage.value}: {p.next_action() or 'nothing left'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
