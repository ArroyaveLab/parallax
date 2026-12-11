"""parallax-mcp: the MCP server of parallax.

Three kinds of tools. Project tools set where projects live, start a project and its extractor folders, choose the
one to work in, and enter PDFs where they sit. Reader tools (reader_*) take the key of one sealed packet and reach
only that packet: its page images and text, its own rows, its checker. Reviewer tools pack readers, compare, show
and settle disagreements, refine the prompt, and file. A reader agent is given the reader tools only (see
.claude/agents/parallax-reader.md), so it cannot reach the other reading, the ledger or any folder.

A small built-in JSON-RPC 2.0 server over stdio, the same design as orchid-mcp and orchid-sage's fallback, so it
needs no MCP SDK. The location of projects comes from the settings file (setup_location); --project or
PARALLAX_PROJECT still opens a standalone extractor folder.
"""
from __future__ import annotations

import argparse
import inspect
import json
import os
import sys
import types
import typing
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from parallax import __version__, config
from parallax import project as pj
from parallax.state import Cause, Kind, LedgerError, Verdict

SERVER_NAME = "parallax-mcp"
INSTRUCTIONS = (
    "parallax: the discovery pass. ORCHID's route reads a paper first (the first pass); two independent scouts then "
    "read it, sealed from each other and from the first pass, and list every property printed with a value. The "
    "three-way match sorts their rows: the same value at the same place is a passed cross-check; the same property "
    "with another value is a conflict a reviewer settles on the page image; a value only one scout listed, or that "
    "the scouts read differently, is settled on the image too; a value the first pass does not hold is a find the user "
    "decides (keep, second_pass, not_relevant). Every paper and check is tracked until concluded. Setting up: ask the "
    "user where projects should live (setup_location suggests Downloads) and what to name the project before "
    "new_project; list_projects and use_extractor choose the extractor folder; add_papers enters PDFs where they sit, "
    "never copied. Order of work for a paper: import_first_pass (an ORCHID literature record file), "
    "pack_scouts (one key each for S1 and S2; start one parallax-discovery-scout per key, never give one scout the "
    "other's key or rows, or any first-pass row), match, checks and show_check, settle_checks, then the refining "
    "loop: every check settled as rule_unclear gets add_scout_rule (or scout_rule_declined) before the next paper "
    "is packed; get_scouts_prompt before writing one. finds lists what the user decides, and decide_finds records "
    "their words. Reader tools (reader_*) need the key of one packet and touch only that packet. The reader pair "
    "(pack, compare, items, settle, file_paper) stays for a full second-pass reading; it is no longer the default."
)
IMAGE = "_image_png_b64"
PROJECT: Path | None = None   # a standalone extractor folder given at start (--project), the older way
CURRENT: Path | None = None   # the extractor folder chosen with use_extractor


def _fixed() -> Path | None:
    root = PROJECT or os.environ.get("PARALLAX_PROJECT")
    return Path(root) if root else None


def _project() -> pj.Extraction:
    root = CURRENT or _fixed()
    if root is None:
        raise pj.ProjectError("no extractor folder chosen: list_projects, then use_extractor (or new_project)")
    return pj.Extraction(root)


def _call(fn: Callable[..., dict], *args: Any, **kwargs: Any) -> dict:
    try:
        return fn(*args, **kwargs)
    except (pj.ProjectError, config.ConfigError, LedgerError, ValueError, KeyError) as exc:
        return {"error": str(exc)}


def _reader(key: str) -> tuple[pj.Extraction, pj.Packet]:
    """The packet a key opens, in whichever extractor folder holds it."""
    extra = [p for p in (_fixed(), CURRENT) if p is not None]
    for ex in pj.all_extractions(extra):
        pk = ex.find_packet(key)
        if pk is not None:
            return ex, pk
    raise pj.ProjectError("no packet opens with this key")


# ---------------------------------------------------------------- projects and extractor folders
def setup_location(location: str | None = None) -> dict:
    """Where parallax projects live. Without location: the current one and the suggestion (Downloads, where PDFs
    usually arrive). Ask the user which folder they want before setting it; with location: set it."""
    def run():
        if location:
            return {"location": str(config.set_location(Path(location)))}
        loc = config.location()
        return {"location": str(loc) if loc else None, "suggested": str(config.suggested_location()),
                "settings_file": str(config.config_path())}
    return _call(run)


def list_projects() -> dict:
    """Every project at the location, with its extractor folders and how many papers each has open. Also lists the
    standalone extractor folders this server works on (a folder with its own prompt/PROMPT.md and no project.json,
    opened with --project or PARALLAX_PROJECT, or the one chosen now); status, add_paper and pack act on those
    without their being part of a project."""
    def run():
        out = []
        loc = config.location()
        for proj in (config.projects(loc) if loc is not None and loc.exists() else []):
            exs = []
            for f in config.extractors(proj):
                ex = pj.Extraction(f)
                exs.append({"extractor": f.name.removesuffix(config.EXTRACTOR_SUFFIX), "papers": len(ex.papers()),
                            "open": len(ex.ledger.open_papers())})
            out.append({"project": proj.name, "extractors": exs})
        inside = {e.root.resolve() for e in pj.all_extractions()}
        standalone = []
        for f in dict.fromkeys(x for x in (CURRENT, _fixed()) if x is not None):
            if Path(f).resolve() in inside:
                continue
            ex = pj.Extraction(f)
            standalone.append({"folder": str(ex.root), "papers": len(ex.papers()),
                               "open": len(ex.ledger.open_papers()), "prompt": str(ex.prompt_dir / "PROMPT.md"),
                               "in_use": (CURRENT or _fixed()).resolve() == ex.root.resolve()})
        return {"location": str(loc) if loc else None, "projects": out, "standalone_folders": standalone,
                "current": str(CURRENT) if CURRENT else None}
    return _call(run)


def new_project(name: str, location: str | None = None, first_extractor: str = "main",
                prompt_file: str | None = None, from_folder: str | None = None,
                profile: str | None = None) -> dict:
    """Start a project: a folder named name at the location, with its prompt and a first extractor folder. Ask the
    user for the location (suggest Downloads) and the project's name first. prompt_file: a prompt to start from
    (default: the bundled oxide thermochemistry prompt). profile: a bundled prompt by name instead of a file:
    "oxide_thermochemistry", the full protocol (every printed value), or "orchid_entries", the short protocol (only
    values with an ORCHID property code, nothing read off figures; cheaper, for when the ORCHID entries are all that
    is needed). from_folder: an existing extraction folder (paper_list.csv and papers/) whose PDFs are entered where
    they sit. The new extractor folder becomes the current one."""
    def run():
        global CURRENT
        loc = config.set_location(Path(location)) if location else config.require_location()
        folder = pj.create_project(loc, name, Path(prompt_file) if prompt_file else None, profile=profile)
        ex = pj.create_extractor(folder, first_extractor, Path(from_folder) if from_folder else None)
        CURRENT = ex.root
        return {"project": str(folder), "extractor": str(ex.root), "papers": len(ex.papers()),
                "prompt_version": ex.prompt_version(), "papers_folder": str(ex.root / "papers")}
    return _call(run)


def new_extractor(project: str, name: str, from_folder: str | None = None) -> dict:
    """Add an extractor folder to a project; it shares the project's prompt. from_folder: an existing extraction
    folder whose PDFs are entered where they sit. The new folder becomes the current one."""
    def run():
        global CURRENT
        ex = pj.create_extractor(config.project_folder(project), name, Path(from_folder) if from_folder else None)
        CURRENT = ex.root
        return {"extractor": str(ex.root), "papers": len(ex.papers()), "papers_folder": str(ex.root / "papers")}
    return _call(run)


def use_extractor(project: str, extractor: str) -> dict:
    """Choose the extractor folder the reviewer tools act on."""
    def run():
        global CURRENT
        folder = config.extractor_folder(config.project_folder(project), extractor)
        ex = pj.Extraction(folder)
        CURRENT = ex.root
        return {"extractor": str(ex.root), "papers": len(ex.papers()), "open": len(ex.ledger.open_papers())}
    return _call(run)


def add_papers(pdfs: list[str] | None = None) -> dict:
    """Enter PDFs in the current extractor folder where they sit; nothing is copied. Without pdfs: every PDF in its
    papers/ folder not yet entered. Each gets the next free id (P001, P002, ...); use add_paper to give an id."""
    def run():
        ex = _project()
        added = ex.add_inbox() if not pdfs else [ex.add_paper(ex.next_id(), Path(p)) for p in pdfs]
        return {"added": [{"paper": r["ledger_id"], "pages": r["pages"], "file": r["file"],
                           "where": r["path"] or "papers/"} for r in added]}
    return _call(run)


# ---------------------------------------------------------------- reader tools
BRIEF_PART_CHARS = 24_000  # a tool result over about 50 KB reaches the agent only as a file it cannot open


def _chunks(text: str, limit: int) -> list[str]:
    """Split at line ends into pieces of at most limit characters (a longer single line is cut), joining back
    to text exactly."""
    out, cur = [], ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:
            if cur:
                out.append(cur)
                cur = ""
            out.append(line[:limit])
            line = line[limit:]
        if len(cur) + len(line) > limit:
            out.append(cur)
            cur = ""
        cur += line
    return [*out, cur] if cur or not out else out


def reader_brief(key: str, part: int = 1) -> dict:
    """Start here, with part 1: the paper you read (id, DOI, file, number of pages), how to work through these
    tools, and how many parts the brief has. Then call it with part 2, 3, ... up to parts: the extraction prompt
    and its example rows, in order. Read every part in full before you start reading the paper."""
    def run():
        p, pk = _reader(key)
        rec = pk.paper_list
        # The prompt as packed; packets made before that keep reading the current one.
        src = pk.folder if (pk.folder / "PROMPT.md").exists() else p.prompt_dir
        ex = src / "example_rows.jsonl"
        sections = [("prompt", (src / "PROMPT.md").read_text(encoding="utf-8")),
                    ("example_rows", ex.read_text(encoding="utf-8") if ex.exists() else "")]
        pieces = [(name, i, len(cs), c) for name, text in sections
                  for cs in [_chunks(text, BRIEF_PART_CHARS)] for i, c in enumerate(cs, 1)]
        parts = 1 + len(pieces)
        if not 1 <= part <= parts:
            raise pj.ProjectError(f"the brief has parts 1 to {parts}")
        if part > 1:
            name, i, n, text = pieces[part - 2]
            return {"part": part, "parts": parts, "section": name, "section_part": f"{i} of {n}", "text": text}
        listing = ", ".join(f"part {k} is {nm} {i} of {n}" for k, (nm, i, n, _) in enumerate(pieces, 2))
        adding = bool(pk.meta.get("rows_before")) and not pk.meta.get("finished")
        going_on = bool(pk.meta.get("reopened")) and not adding
        # From the replayed ledger, not the packet: the task of the last reopening, or none.
        task = p.ledger.paper(pk.meta["paper"]).reopen_task.get(pk.meta["reader"], "") if going_on else ""
        return {"part": 1, "parts": parts,
                "read_next": f"call reader_brief with part 2 to {parts} and read each in full before starting "
                             f"({listing})",
                "paper": pk.meta["paper"], "ledger_id": rec["ledger_id"], "doi": rec["doi"], "file": rec["file"],
                "paper_field": rec["file"][:-4], "pages": int(rec["pages"]),
                "prompt_version": pk.meta["prompt_version"],
                "finished": pk.meta.get("finished"),
                **({"reopened": ("You are going on with your own earlier reading of this paper, which stopped "
                                 "before you finished it: your rows are in your file (reader_read_rows) and the "
                                 "note below says where they stop. Read every brief part, read your rows, view "
                                 "the page images from where they stop to the last page, write the rest, then "
                                 "reader_check, reader_fix_rows what it names, and reader_finish."
                                 if pk.meta.get("resumed_unfinished") else
                                 "You are going on with your own earlier reading of this paper: your rows are in "
                                 "your file (reader_read_rows), and your finishing note was the one below. Run "
                                 "reader_check, fix what it names with reader_fix_rows, read what the note says "
                                 "is left, then reader_finish."),
                    "your_earlier_note": pk.meta.get("note", ""),
                    "rows_in_file": len(pk.output.read_text(encoding="utf-8").splitlines())
                    if pk.output.exists() else 0} if going_on else {}),
                **({"task": task,
                    "task_note": ("The task above is why your reading was reopened: it names what your rows still "
                                  "lack. Read all of it on the page images and write its rows before reader_finish.")}
                   if task else {}),
                **({"adding_rows": ("Your reading of this paper was finished and compared. You now add rows to it, "
                                    "and only add: the task below says what to look for. Read every brief part (the "
                                    "prompt may have new rules), read your rows (reader_read_rows), view the page "
                                    "images the task concerns, and append a row for every value the task covers "
                                    f"that your rows lack. Rows 1-{pk.meta['rows_before']} were compared and cannot "
                                    "be changed; reader_fix_rows works on the rows you add. Then reader_check and "
                                    "reader_finish."),
                    "task": pk.meta.get("extend_task", ""),
                    "rows_in_file": len(pk.output.read_text(encoding="utf-8").splitlines())}
                   if adding else {}),
                "working_note": pk.working_note}
    return _call(run)


def reader_page_text(key: str, page: int) -> dict:
    """The PDF text layer of one page (p.1 is the first page of the file). Copy quotes from here exactly. Never take a
    value from it: it loses minus signs, plus-minus, subscripts and degree signs."""
    return _call(lambda: {"page": page, "text": pj.page_text(_reader(key)[1], page)})


def reader_page_image(key: str, page: int, zoom: float = 2.0, clip: list[float] | None = None,
                      grid: bool = False) -> dict:
    """The image of one page. Values are read from here. zoom 0.5 to 6; clip [x0, y0, x1, y1] as fractions of the
    page (0 to 1) shows part of it, e.g. [0, 0.5, 1, 1] for the lower half. grid draws a pixel ruler of this very
    image (a line every 50 pixels, numbered on the top and left edges), for reader_digitise. A page too large to send
    at this zoom comes at a lower one, given as zoom_used; pass reader_digitise the zoom you asked for here."""
    def run():
        pk = _reader(key)[1]
        png, used = pj.page_png(pk, page, zoom, clip, grid)
        pj.record_view(pk, page, zoom, clip, grid)
        out = {"page": page, "zoom": zoom, "clip": clip, "grid": grid, IMAGE: png}
        if used != zoom:
            out["zoom_used"] = round(used, 4)
        return out
    return _call(run)


def reader_digitise(key: str, page: int, x_axis: list[list[float]], y_axis: list[list[float]],
                    points: list[list[float]], zoom: float = 2.0, clip: list[float] | None = None,
                    log_x: bool = False, log_y: bool = False, pixel_uncertainty: float = 5.0, figure: str = "",
                    x_label: str = "", y_label: str = "") -> dict:
    """Values of points read off a figure. On one image from reader_page_image with grid (same page, zoom and clip),
    give two ticks of each axis as [pixel, value printed at the tick] (x_axis uses the x pixel, y_axis the y pixel)
    and each point as [x pixel, y pixel]; log_x / log_y for a logarithmic axis; pixel_uncertainty how many pixels
    you may be off (5, the default, for a marker read against the grid; more for a broad curve or a crowded plot).
    Returns each point's x and y with reading uncertainties, and the figure field ready for a row: figure_for_y when
    the row's value is the y."""
    def run():
        from parallax import figures
        _, pk = _reader(key)
        # the calibration keeps the zoom the image was drawn at, so its pixels map back to the page
        used = figures.zoom_used(pk.pdf, page, zoom, clip)
        try:
            return {"figure": figure, "points": figures.digitise(page, used, clip, x_axis, y_axis, points, log_x,
                                                                 log_y, pixel_uncertainty, figure, x_label, y_label)}
        except ValueError as e:
            raise pj.ProjectError(str(e)) from None
    return _call(run)


def reader_write_rows(key: str, rows: list[dict], mode: Literal["append", "replace"] = "append") -> dict:
    """Write extracted rows, one JSON object each, as the prompt defines them. append adds to your file; replace
    rewrites it whole (to fix rows after reader_check)."""
    def run():
        _, pk = _reader(key)
        return {"rows_in_file": pj.write_lines(pk, pk.output, rows, mode)}
    return _call(run)


def reader_fix_rows(key: str, replace: list[dict] | None = None, delete: list[int] | None = None) -> dict:
    """Fix rows by line number (the numbers reader_check and reader_read_rows use) without resending the file.
    replace is a list of {"line": n, "row": {...whole corrected row...}}; delete is a list of line numbers. All
    changes apply together or none does; the row field is renumbered afterwards. Run reader_check again after."""
    def run():
        _, pk = _reader(key)
        return pj.fix_lines(pk, replace or [], delete or [])
    return _call(run)


def reader_read_rows(key: str, start: int = 1, limit: int = 200) -> dict:
    """Your own rows as written so far (line numbers from 1), to review or fix them."""
    def run():
        _, pk = _reader(key)
        lines = pk.output.read_text(encoding="utf-8").splitlines() if pk.output.exists() else []
        lines = [x for x in lines if x.strip()]
        return {"total": len(lines), "rows": [json.loads(x) for x in lines[start - 1:start - 1 + limit]]}
    return _call(run)


def reader_write_misprints(key: str, misprints: list[dict], mode: Literal["append", "replace"] = "append") -> dict:
    """Write misprint records as the prompt defines them: ledger_id, location, quote copied from the page text,
    what."""
    def run():
        _, pk = _reader(key)
        return {"misprints_in_file": pj.write_lines(pk, pk.misprints, misprints, mode)}
    return _call(run)


def reader_check(key: str) -> dict:
    """Run the row checker on your rows and misprints. ERROR lines must be fixed; each WARN needs a fix or a reason
    in your finishing note."""
    return _call(lambda: pj.check(_reader(key)[1]))


def reader_finish(key: str, status: Literal["done", "partial"], note: str = "") -> dict:
    """End your reading. done needs 0 rows with errors, every page that holds a figure viewed with reader_page_image,
    and a row citing every figure the paper prints (a `figure only` row for a figure with nothing to read); partial
    needs a note saying what is left. After this your rows cannot be changed. The note also gives the reason for
    every WARN the checker left. In the ORCHID-entries protocol done needs instead every page viewed and a note that
    names each table and figure without a row and what it holds."""
    def run():
        p, pk = _reader(key)
        return pj.finish(p, pk, status, note)
    return _call(run)


# ---------------------------------------------------------------- reviewer tools
def status(include_closed: bool = False) -> dict:
    """Every open paper with its stage and the next action; include_closed adds concluded and dropped papers."""
    def run():
        lg = _project().ledger
        papers = list(lg.papers.values()) if include_closed else lg.open_papers()
        return {"papers": len(lg.papers), "open": len(lg.open_papers()),
                "rows": [{"paper": p.id, "stage": p.stage.value, "next": p.next_action(),
                          **({"stale_output": p.stale_output} if p.stale_output else {})} for p in papers]}
    return _call(run)


def add_paper(paper: str, pdf: str, doi: str = "", title: str = "") -> dict:
    """Enter one PDF where it sits, with the id you give it (e.g. O074), its DOI and title. Nothing is copied."""
    return _call(lambda: _project().add_paper(paper, Path(pdf), doi, title))


def pack(paper: str) -> dict:
    """Build the sealed packets of readers A and B and return one key for each. Give each reader only its own key.
    Packing again replaces a packet and its key."""
    def run():
        p = _project()
        return {"paper": paper, "prompt_version": p.prompt_version(), "key_A": p.pack(paper, "A"),
                "key_B": p.pack(paper, "B")}
    return _call(run)


def pack_scout(paper: str) -> dict:
    """Build the sealed packet of the scout, a third reader that lists every property of a material printed with a
    value, whatever the prompt asks for, and return its key. The scout gets its own prompt, never the project's, and
    never the pair's rows. Start a parallax-scout agent with the key only. Packing again replaces the scout's packet
    until the user has decided a candidate."""
    def run():
        p = _project()
        return {"paper": paper, "prompt_version": p.prompt_version(), "key_S": p.pack(paper, "S")}
    return _call(run)


def filter_candidates(paper: str) -> dict:
    """After the scout and both readers have finished: match each candidate against the pair's rows by page, quote
    and number, or, where no quote agrees, by page and every number of the value (match_kind by_page_and_numbers,
    a weaker link). A match is linked (covered) with its kind, shown to the user and never hidden; every other
    candidate waits for the user's decision. The paper cannot be concluded while one is undecided. A scout that
    finished partial is refused: reopen_reading it (reader S) first."""
    return _call(lambda: _project().filter_candidates(paper))


def candidates(paper: str, include_covered: bool = False) -> dict:
    """The scout's candidates of a paper grouped by property, each with its material, value, page, quote and decision.
    Give the user the groups to decide; covered ones (matched to a pair row) are listed only with include_covered."""
    def run():
        p = _project()
        groups = p.candidate_groups(paper, include_covered)
        pp = p.ledger.paper(paper)
        return {"paper": paper, "stage": pp.stage.value, "next": pp.next_action(), "groups": groups,
                "covered": sum(c.covered for c in pp.candidates.values()),
                "open": sum(c.open for c in pp.candidates.values())}
    return _call(run)


def show_candidates(ids: list[str]) -> dict:
    """The scout's rows behind some candidates, with the page crop where the quote sits (at most 8 images)."""
    def run():
        import base64
        p = _project()
        out, images = [], []
        for cid in ids:
            paper = cid.rsplit("-", 1)[0]
            row = next((r for r in p.scout_rows(paper) if f"{paper}-S{r.get('row')}" == cid), None)
            if row is None:
                raise pj.ProjectError(f"{paper} has no scout candidate {cid}")
            entry = dict(row)
            if len(images) < 8:
                crop = p.page_crop(paper, int(pj.checker.page_of(row.get("location")) or 0),
                                   str(row.get("value_printed", "")), row.get("quote", ""))
                if crop:
                    images.append(base64.b64encode(crop).decode())
                    entry["crop_image"] = len(images)
            out.append(entry)
        res: dict = {"candidates": out}
        if images:
            res[IMAGE] = images
        return res
    return _call(run)


def decide_candidates(candidates: list[str], decision: Literal["relevant", "not_relevant", "unsure", "not_covered"],
                      user_words: str, by: str, reason: str = "") -> dict:
    """Record the USER's decision on scout candidates; no one else decides. relevant means they want it (a rule or a
    reason for none must follow); not_relevant needs a reason; unsure keeps it open; not_covered says a candidate the
    filter linked to a pair row is not that row's value. user_words is what the user said, copied into the ledger. All
    are checked first; if any would be refused, none is recorded."""
    return _call(lambda: _project().decide_candidates(candidates, decision, user_words, by, reason))


def reopen_reading(paper: str, reader: Literal["A", "B", "S", "S1", "S2"], reason: str, by: str,
                   task: str = "") -> dict:
    """Before the comparison, let one reader go on with its own reading: fix rows the check names, read what a
    partial reading left, or resume a reading whose agent stopped before finishing (its session ended). Returns a
    new key for that reader only (the old one stops working). Start a fresh parallax-reader with just the key; the
    reader sees its own rows and note, never the reason or the other reading. Use it instead of packing again,
    which would throw the reading away.

    reader S reopens the scout the same way (start a fresh parallax-scout with key_S), at any time until the user
    has decided one of its candidates; candidates already filtered are set aside and filter_candidates runs again
    when the scout has finished. Readers S1 and S2 are the discovery pass's two scouts, reopened until the match
    (start a fresh parallax-discovery-scout with the new key).

    task is optional and is the one thing the reader is told about why it was reopened: its brief shows it beside
    its earlier note. Without it a reader reopened for missing material does not know what is missing and finishes
    again without it. Write it yourself and say only what to read (every marker of Fig. 3b, Table 2 to its last
    line, p.5 to p.7), as you would to a reader who is alone with the paper. Never put in it the other reader's
    rows, values, counts, key or findings, or that the other reader has something: the tool cannot check what the
    text means, so keeping the readings independent here rests on you. reason is for the ledger and may say more;
    the reader never sees it."""
    def run():
        p = _project()
        return {"paper": paper, "reader": reader, f"key_{reader}": p.reopen_reading(paper, reader, reason, by, task),
                "stage": p.ledger.paper(paper).stage.value}
    return _call(run)


def extend_reading(paper: str, reader: Literal["A", "B"], task: str, by: str) -> dict:
    """After the comparison, let one reader add rows to its own reading: values a rule written since asks for, or a
    figure it read in part where the comparison showed disagreements. The compared rows stay as they are; the reader
    reads with the current prompt and is told task. Give both readers the same task, saying only what to look for
    (the legends of every figure, every marker of Fig. 3b), never what the other reading has. Returns a new key for
    that reader (the old one stops working). When the readers have finished, compare again: disagreements already
    listed keep their verdicts, and only new ones become items."""
    def run():
        p = _project()
        return {"paper": paper, "reader": reader, f"key_{reader}": p.extend_reading(paper, reader, task, by),
                "stage": p.ledger.paper(paper).stage.value}
    return _call(run)


def compare(paper: str) -> dict:
    """Compare the two finished readings; every line that is not agreed becomes a disagreement to settle. After
    extend_reading it compares again and adds only the new disagreements. The result
    also counts, per label field (topic, value_type, system, phases, source, uncertainty_meaning and the rest), the
    paired rows whose labels differ, and the rows only one reader has. Those are not items; label_diff lists them."""
    def run():
        from parallax import compare as cmp
        p = _project()
        out = p.compare(paper)
        recs = {r: [json.loads(x) for x in p.packet(paper, r).output.read_text(encoding="utf-8").splitlines()
                    if x.strip()] for r in ("A", "B")}
        d = cmp.label_diff(recs["A"], recs["B"], limit=0)
        return out | {"label_differences": {f: v["differ"] for f, v in d["fields"].items() if v["differ"]},
                      "rows_only_one_reader": {"A": len(d["only_A"]), "B": len(d["only_B"])},
                      **_misprint_note(p, paper)}
    return _call(run)


def label_diff(paper: str, fields: list[str] | None = None, limit: int = 25) -> dict:
    """The differences the comparison does not itemize. Pairs the two finished readings by page and printed number
    (then by quote) and lists, per field, the distinct (A, B) values with a count and row numbers. Fields default to
    value_type, topic, system, phases, unit, source, uncertainty, uncertainty_printed, uncertainty_meaning,
    value_printed, number_words and qualifier_words (words in value_printed such as about or richer). Also lists the
    rows only one reader has. Read-only; it records nothing in the ledger."""
    from parallax import compare as cmp

    def run():
        p = _project()
        recs = {}
        for r in ("A", "B"):
            pk = p.packet(paper, r)
            if not pk.meta.get("finished"):
                raise pj.ProjectError(f"reader {r} of {paper} has not finished")
            recs[r] = [json.loads(x) for x in pk.output.read_text(encoding="utf-8").splitlines() if x.strip()]
        if fields and (bad := [f for f in fields if f not in cmp.LABEL_FIELDS]):
            raise pj.ProjectError(f"unknown fields {bad}; choose from {cmp.LABEL_FIELDS}")
        return {"paper": paper, **cmp.label_diff(recs["A"], recs["B"], fields, limit)}
    return _call(run)


def _misprint_note(p, paper: str) -> dict:
    n = {r: len(m) for r, m in p.misprints(paper).items()}
    if not any(n.values()):
        return {}
    return {"misprints_noted": n, "misprints_note": "the readers noted places where the paper contradicts itself; "
            "they are not items. Read them with the misprints tool and check each on the page image."}


def misprints(paper: str) -> dict:
    """The misprints each reader noted (location, quote, what), reader by reader. They are not compared or itemized,
    so read them here and check each on the page image; a value the paper prints wrongly is settled with cause
    misprint when it also splits the readers."""
    def run():
        p = _project()
        return {"paper": paper, **p.misprints(paper)}
    return _call(run)


def items(paper: str, include_settled: bool = False) -> dict:
    """The disagreements of a paper: id, page, printed number, kind, and verdict once settled."""
    def run():
        p = _project()
        pp = p.ledger.paper(paper)
        return {"paper": paper, "stage": pp.stage.value,
                "open": sum(not i.settled for i in pp.items.values()),
                "items": [
            {"id": i.id, "page": i.page, "value": i.value,
             **({"value_B": i.value_b} if i.value_b else {}),
             "status": i.status,
             "verdict": i.verdict.value if i.verdict else None, "cause": i.cause.value if i.cause else None,
             "rule": i.rule, **({"previous": i.previous} if i.previous else {}),
             **({"changed_after_filing": True} if i.changed_after_filing else {})}
            for i in sorted(pp.items.values(), key=lambda i: i.id)
            if include_settled or not i.settled or not i.learned],
            **({"stale_output": pp.stale_output} if pp.stale_output else {}),
            **(_misprint_note(p, paper) if pp.compared is not None else {})}
    return _call(run)


def show_item(item: str) -> dict:
    """One disagreement: the rows of reader A and reader B behind it, and a crop of the page image where each
    reader's row sits (found by its quote, then by the number), one crop per distinct place."""
    def run():
        import base64
        p = _project()
        out = p.item_rows(item)
        quotes = list(dict.fromkeys(rows[0].get("quote", "") for rows in out["rows"].values() if rows)) or [""]
        crops = [p.page_crop(item.rsplit("-", 1)[0], int(out["page"] or 0), out["value"], q) for q in quotes]
        crops = list(dict.fromkeys(c for c in crops if c))
        if crops:
            out["crops"] = f"{len(crops)} image(s), in the order of the readers' quotes"
            out[IMAGE] = [base64.b64encode(c).decode() for c in crops]
        else:
            out["crop"] = "not found in the text layer; view the page with zoom"
        return out
    return _call(run)


def show_items(items: list[str], crops: bool = False) -> dict:
    """Several disagreements at once, for settling a class of them. The rows of both readers behind each, trimmed to
    the fields a settlement turns on. With crops, also the page crops (one per distinct place, at most 8 images in
    all, so ask for few items at a time when crops are needed)."""
    def run():
        import base64
        p = _project()
        out, images = [], []
        keep = ("row", "location", "value_printed", "uncertainty_printed", "phases", "value_type", "topic", "system",
                "unit", "source", "quote")
        for item in items:
            rows = p.item_rows(item)
            slim = {r: [{k: x.get(k) for k in keep} for x in xs] for r, xs in rows["rows"].items()}
            entry = {k: rows[k] for k in ("item", "status", "page", "value", "value_B") if k in rows} | {"rows": slim}
            if crops and len(images) < 8:
                quotes = list(dict.fromkeys(xs[0].get("quote", "") for xs in rows["rows"].values() if xs)) or [""]
                for q in quotes:
                    c = p.page_crop(item.rsplit("-", 1)[0], int(rows["page"] or 0), rows["value"], q)
                    if c and len(images) < 8:
                        images.append(base64.b64encode(c).decode())
                        entry.setdefault("crop_images", []).append(len(images))
            out.append(entry)
        res: dict = {"items": out}
        if images:
            res[IMAGE] = images
        return res
    return _call(run)


def settle_many(items: list[str], verdict: Literal["A", "B", "both", "neither"],
                cause: Literal["rule_unclear", "reader_slip", "text_layer", "pairing_artifact", "misprint"],
                basis: str, by: str, note: str = "") -> dict:
    """Settle a list of disagreements of one class with one verdict, cause and basis. Each is recorded as its own
    settlement in the ledger. All are checked first; if any would be refused (unknown id, already settled), none is
    recorded and the error names it."""
    def run():
        Verdict(verdict), Cause(cause)
        if not items or len(set(items)) != len(items):
            raise pj.ProjectError("give each item once")
        p = _project()
        for item in items:
            p.ledger.allowed(Kind.SETTLED, item.rsplit("-", 1)[0], by, item=item, verdict=verdict, cause=cause,
                             basis=basis, note=note)
        for item in items:
            p.ledger.record(Kind.SETTLED, item.rsplit("-", 1)[0], by, item=item, verdict=verdict, cause=cause,
                            basis=basis, note=note)
        papers = {i.rsplit("-", 1)[0] for i in items}
        return {"settled": len(items), "stages": {x: p.ledger.paper(x).stage.value for x in papers},
                "next": {x: p.ledger.paper(x).next_action() for x in papers}}
    return _call(run)


def settle(item: str, verdict: Literal["A", "B", "both", "neither"],
           cause: Literal["rule_unclear", "reader_slip", "text_layer", "pairing_artifact", "misprint"],
           basis: str, by: str, note: str = "") -> dict:
    """Record the decision on one disagreement. Settling an item that is already settled records a second look (the
    earlier verdict stays in the ledger and in items as previous); on a filed paper it also unfiles it, marks the item
    changed_after_filing and names the stale output file, so the paper is settled and filed again.
    verdict: whose reading the page image supports. cause: why they
    differed. basis: what was looked at (page, table, crop). by: who decided."""
    def run():
        Verdict(verdict), Cause(cause)
        p = _project()
        p.ledger.record(Kind.SETTLED, item.rsplit("-", 1)[0], by, item=item, verdict=verdict, cause=cause,
                        basis=basis, note=note)
        pp = p.ledger.paper(item.rsplit("-", 1)[0])
        return {"item": item, "stage": pp.stage.value, "next": pp.next_action()}
    return _call(run)


def reopen(item: str, reason: str, by: str) -> dict:
    """Undo a settlement so it can be decided again; the reason is kept in the ledger."""
    def run():
        _project().ledger.record(Kind.REOPENED, item.rsplit("-", 1)[0], by, item=item, reason=reason)
        return {"item": item, "reopened": True}
    return _call(run)


def rule_outcome(item: str, by: str, added: str | None = None, declined: str | None = None) -> dict:
    """For a disagreement settled as rule_unclear: added is the rule number written into the prompt, or declined is
    why no rule is added. Exactly one of the two."""
    def run():
        if (added is None) == (declined is None):
            raise pj.ProjectError("give exactly one of added or declined")
        p = _project()
        pid = item.rsplit("-", 1)[0]
        cands = p.ledger.paper(pid).candidates or {}
        if item in cands:   # a relevant scout candidate
            if added is not None:
                p.ledger.record(Kind.CANDIDATE_RULE_ADDED, pid, by, candidate=item, rule=added)
            else:
                p.ledger.record(Kind.CANDIDATE_RULE_DECLINED, pid, by, candidate=item, reason=declined)
            p.write_candidates(pid)
            pp = p.ledger.paper(pid)
            return {"candidate": item, "stage": pp.stage.value, "next": pp.next_action()}
        if added is not None:
            p.ledger.record(Kind.RULE_ADDED, item.rsplit("-", 1)[0], by, item=item, rule=added)
        else:
            p.ledger.record(Kind.RULE_DECLINED, item.rsplit("-", 1)[0], by, item=item, reason=declined)
        pp = p.ledger.paper(item.rsplit("-", 1)[0])
        return {"item": item, "stage": pp.stage.value, "next": pp.next_action()}
    return _call(run)


def add_rule(title: str, text: str, by: str, items: list[str] | None = None, basis: str = "",
             candidates: list[str] | None = None) -> dict:
    """The refining loop. Write a new numbered rule into the prompt for one or more disagreements settled as
    rule_unclear, so the next round's readers do not split on it. title is the bold lead-in, text the rule. The
    prompt version changes; the old prompt is kept in prompt/history/. New readings cannot be packed while a filed
    paper still has rule_unclear disagreements without a rule or a declined reason. For a rule the comparison has
    no item for (label differences such as value_type, topic, system, source; rows the checker refused), give basis
    instead of items: the papers and rows it comes from. For a value the scout found and the user decided is relevant,
    name its candidate ids in candidates: the pair then reads for it in the next round."""
    def run():
        p = _project()
        out = p.add_rule(title, text, items or [], by, basis, candidates)
        out["open_for_rules"] = [{"paper": pp.id, "items": [i.id for i in pp.items.values() if not i.learned]}
                                 for pp in p.ledger.papers.values() if any(not i.learned for i in pp.items.values())]
        return out
    return _call(run)


def amend_rule(rule: int, by: str, reason: str, title: str = "", text: str = "") -> dict:
    """Correct or withdraw a rule the refining loop added. With title and/or text the rule is rewritten in place
    (what is not given stays). With neither it is withdrawn, and its number stays in the prompt as Withdrawn so
    references to other rule numbers keep their meaning. The prompt before the change is kept in prompt/history/,
    and the change with its reason in prompt/amendments.jsonl. Use it instead of writing a second rule to fix the
    first. The prompt version changes."""
    return _call(lambda: _project().amend_rule(rule, by, reason, title, text))


def get_prompt() -> dict:
    """The current prompt, its version, and the rules added so far by the loop (with the disagreements behind each).
    Read it before writing a rule, so the new rule does not repeat or contradict an old one."""
    def run():
        p = _project()
        log = p.prompt_dir / "rules.jsonl"
        lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        return {"prompt_version": p.prompt_version(),
                "prompt": (p.prompt_dir / "PROMPT.md").read_text(encoding="utf-8"),
                "loop_rules": [json.loads(x) for x in lines if x.strip()], "amendments": p._amendments()}
    return _call(run)


def scoreboard() -> dict:
    """Disagreement per prompt version, oldest first: lines compared, share not agreed, and settled causes. The loop
    works when rule_unclear_share falls from one round to the next."""
    return _call(lambda: _project().scoreboard())


def report() -> dict:
    """Write report.html in the project folder: every paper's stage, disagreement per prompt version with a chart,
    causes, rules added and declined, and what is still open. Give the user its path to open in a browser."""
    from parallax import report as rp
    return _call(lambda: {"report": str(rp.write(_project()))})


def file_paper(paper: str, output: str, by: str) -> dict:
    """File a paper whose disagreements are all settled; output is the path of the settled rows file."""
    def run():
        if not Path(output).exists():
            raise pj.ProjectError(f"{output} does not exist")
        p = _project()
        p.ledger.record(Kind.FILED, paper, by, output=output)
        pp = p.ledger.paper(paper)
        return {"paper": paper, "stage": pp.stage.value, "next": pp.next_action()}
    return _call(run)


def unfile(paper: str, reason: str, user_words: str, by: str) -> dict:
    """Take a filed paper back so it can be filed again from a changed settle file. For a change the user decided
    after filing, on a paper with no settled item that reopen could change. user_words is what the user said; the
    filed rows stay as the stale output until the paper is filed again."""
    def run():
        p = _project()
        p.ledger.record(Kind.UNFILED, paper, by, reason=reason, user_words=user_words)
        pp = p.ledger.paper(paper)
        return {"paper": paper, "stage": pp.stage.value, "next": pp.next_action()}
    return _call(run)


def _registry(orchid_data: str = "", decisions: bool = True):
    from parallax import orchid_export as ox
    root = config.orchid_data(orchid_data or None)
    p = _project()
    return ox.PhaseRegistry(root, ox.load_decisions(_phase_map(p)) if decisions else None), root


def _phase_map(p: pj.Extraction) -> Path:
    return (p.project or p.root) / "phase_map.json"


def _filed_rows(papers: list[str] | None = None) -> tuple[list[dict], list[str]]:
    p = _project()
    rows: list[dict] = []
    done = []
    for pp in p.ledger.papers.values():
        if pp.filed is None or pp.dropped is not None or (papers and pp.id not in papers):
            continue
        path = Path(pp.filed)
        if not path.exists():
            raise pj.ProjectError(f"the filed rows of {pp.id} are gone: {path}")
        rows += [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
        done.append(pp.id)
    if not done:
        raise pj.ProjectError("no filed paper to export")
    return rows, done


def phase_labels(papers: list[str] | None = None, orchid_data: str = "") -> dict:
    """The printed phase labels of the filed papers' exportable rows and the model phase each maps to in ORCHID's
    phase registry: mapped (by a TDB name, a standard name, a liquid or a compound formula, or by the user's
    decision in phase_map.json), unmapped with the registry phases to choose from, and the systems the registry does
    not have. orchid_data is the orchid-data checkout (kept for next time; ORCHID_DATA also works)."""
    def run():
        from parallax import orchid_export as ox
        reg, root = _registry(orchid_data)
        if root is None:
            raise pj.ProjectError("no orchid-data checkout: give orchid_data (the folder holding phases/systems)")
        rows, done = _filed_rows(papers)
        rep = ox.export_rows(rows, {"name": "-"}, reg)
        mapped: dict[str, dict[str, str]] = {}
        for rec in rep.records + [f["record"] for f in rep.figure_values]:
            for ph in rec["state"]["phases"]:
                if ph.get("model_phase"):
                    mapped.setdefault(rec["system"], {})[ph["label"]] = ph["model_phase"]
        return {"papers": done, "orchid_data": str(root), "mapped": mapped,
                "unmapped": {s: {"labels": labels, "registry_phases": sorted(reg.system(s)["names"])}
                             for s, labels in rep.unmapped.items()},
                "systems_without_registry": sorted(rep.no_registry),
                "decisions_file": str(_phase_map(_project()))}
    return _call(run)


def map_phases(system: str, labels: list[str], model_phase: str, by: str, words: str, orchid_data: str = "") -> dict:
    """Record the user's decision that printed phase labels of a system name one model phase of ORCHID's phase
    registry (the γ of Fe-Mn papers is FCC_A1). Only the user decides; words are the user's own words, quoted.
    The model phase must be a phase of the system's TDB files in the registry. Kept in the project's phase_map.json
    and used by export_orchid."""
    def run():
        from parallax import orchid_export as ox
        reg, root = _registry(orchid_data, decisions=False)
        sysname = "-".join(sorted(e.strip().upper() for e in system.split("-") if e.strip()))
        names = (reg.system(sysname) or {}).get("names")
        if not names:
            raise pj.ProjectError(f"ORCHID's phase registry{' at ' + str(root) if root else ''} has no {sysname}")
        if model_phase.upper() not in names:
            raise pj.ProjectError(f"{model_phase} is not a phase of the {sysname} TDB files: "
                                  f"{', '.join(sorted(names))}")
        if not by.strip() or not words.strip():
            raise pj.ProjectError("a mapping names who decided (by) and quotes their words")
        if not labels or not all(str(x).strip() for x in labels):
            raise pj.ProjectError("name the printed labels to map")
        path = _phase_map(_project())
        n = ox.record_decisions(path, sysname, labels, model_phase.upper(), by, words)
        return {"system": sysname, "model_phase": model_phase.upper(), "labels": labels, "file": str(path),
                "labels_decided_in_system": n}
    return _call(run)


def export_orchid(contributor_name: str, output_dir: str, papers: list[str] | None = None, orcid: str = "",
                  github: str = "", affiliation: str = "", orchid_data: str = "") -> dict:
    """Convert the settled rows of filed papers (all filed papers of this extractor folder, or the ones named) into
    ORCHID contribution records of type B and write them to output_dir: <name>.json (for orchid_contrib.py validate),
    <name>_not_exported.jsonl (each row with the reasons ORCHID's state could not be made from it: no temperature,
    composition, reference state or unit basis printed, and so on) and <name>_report.json. Nothing is guessed; a gap
    is reported. Run ORCHID's own validator on the records before they go anywhere. The contributor is the person the
    values are credited to. With an orchid-data checkout (orchid_data, kept for next time, or ORCHID_DATA) every
    phase label gets its model phase where the registry or the user's phase_map.json gives one; values read off
    figures are held in <name>_figure_values.jsonl, since ORCHID has no field for them yet."""
    def run():
        from parallax import orchid_export as ox
        optional = {"orcid": orcid, "github": github, "affiliation": affiliation}
        who = {"name": contributor_name, **{k: v for k, v in optional.items() if v}}
        rows, done = _filed_rows(papers)
        reg, root = _registry(orchid_data)
        rep = ox.export_rows(rows, who, reg if root else None)
        out = {"papers": done, **ox.write(rep, Path(output_dir), "parallax-orchid-b")}
        if root is None:
            out["phase_mapping"] = "not done: no orchid-data checkout (give orchid_data)"
        return out
    return _call(run)


def drop(paper: str, reason: str, by: str) -> dict:
    """Close a paper that will not be read, with the reason."""
    def run():
        _project().ledger.record(Kind.DROPPED, paper, by, reason=reason)
        return {"paper": paper, "dropped": reason}
    return _call(run)


def withdraw(paper: str, replaced_by: str, reason: str, by: str) -> dict:
    """Withdraw a filed paper that another listed paper replaces (a better copy of the same article, read anew). Its
    rows file and history stay; it is closed and left out of every export. Only on the user's word."""
    def run():
        p = _project()
        p.ledger.record(Kind.WITHDRAWN, paper, by, replaced_by=replaced_by, reason=reason)
        pp = p.ledger.paper(paper)
        return {"paper": paper, "stage": pp.stage.value, "replaced_by": pp.replaced_by, "kept": pp.filed}
    return _call(run)


# ---------------------------------------------------------------- the discovery pass
def import_first_pass(paper: str, path: str, by: str) -> dict:
    """Enter the first pass of a paper: an ORCHID record file (orchid-data literature records, .jsonl, .jsonl.gz or
    systems/<SYS>.json, matched by the paper's DOI). The file is read as it is and never changed; its rows are kept
    in first_pass/<paper>.jsonl. A file of another paper, or one naming a page the PDF lacks, is refused.
    Importing again replaces the first pass until the paper is matched."""
    return _call(lambda: _project().import_first_pass(paper, Path(path), by))


def pack_scouts(paper: str) -> dict:
    """Build the sealed packets of the two scouts, S1 and S2, and return one key for each. Each scout gets the
    scouts' prompt and the paper, never the other scout's rows and never the first pass. Start one
    parallax-discovery-scout agent per key with that key only. Refused while a check settled as rule_unclear waits
    for its scout rule."""
    def run():
        p = _project()
        keys = p.pack_scouts(paper)
        return {"paper": paper, "scouts_prompt_version": p.scouts_version(), "key_S1": keys["S1"],
                "key_S2": keys["S2"], "next": p.ledger.paper(paper).next_action()}
    return _call(run)


def match(paper: str) -> dict:
    """After both scouts finished with 0 errors and the first pass is imported, pair the scouts' rows, hold each
    against the first pass, and list the checks to settle on the page image (conflict, scout_conflict,
    single_scout, first_pass_only) and the finds the user decides. A partial scout is refused; reopen_reading it."""
    return _call(lambda: _project().match(paper))


def checks(paper: str, include_settled: bool = False) -> dict:
    """The checks of a matched paper: id, kind, page, the value (and the other value of a conflict), a note, and the
    finding once settled. The findings each kind allows: conflict first_pass, scout, both, neither; scout_conflict
    S1, S2, both, neither; single_scout and first_pass_only present, absent."""
    def run():
        p = _project()
        pp = p.ledger.paper(paper)
        d = pp.discovery
        if d is None or d.matched is None:
            raise pj.ProjectError(f"{paper} is not matched yet")
        return {"paper": paper, "stage": pp.stage.value, "next": pp.next_action(), "counts": d.matched,
                "open": sum(not c.settled for c in d.checks.values()),
                "checks": [{"id": c.id, "kind": c.kind, "page": c.page, "value": c.value,
                            **({"other": c.other} if c.other else {}), "note": c.note, "finding": c.finding,
                            "cause": c.cause.value if c.cause else None, "rule": c.rule,
                            **({"previous": c.previous} if c.previous else {})}
                           for c in sorted(d.checks.values(), key=lambda c: c.id)
                           if include_settled or not c.settled or not c.learned],
                **(_misprint_note(p, paper))}
    return _call(run)


def show_check(check: str) -> dict:
    """One check: the scout rows and first-pass rows behind it, and crops of the page image where each sits (found
    by its quote, then by the number)."""
    def run():
        import base64
        p = _project()
        out = p.check_rows(check)
        paper = check.rsplit("-", 1)[0]
        rows = [r for r in out["scouts"].values() if r] + out["first_pass"]
        crops = []
        for r in rows:
            value = str(r.get("value_printed") or r.get("value") or "")
            c = p.page_crop(paper, int(out["page"] or 0), pj.sc.value_number(value) or value, r.get("quote", ""))
            if c and c not in crops and len(crops) < 4:
                crops.append(c)
        if crops:
            out["crops"] = f"{len(crops)} image(s), scouts' rows first, then the first pass"
            out[IMAGE] = [base64.b64encode(c).decode() for c in crops]
        else:
            out["crop"] = "not found in the text layer; view the page with zoom"
        return out
    return _call(run)


def settle_checks(checks: list[str], finding: str,
                  cause: Literal["rule_unclear", "reader_slip", "text_layer", "pairing_artifact", "misprint"],
                  basis: str, by: str, note: str = "") -> dict:
    """Settle one or more checks of one class on the page image with one finding, cause and basis; each is recorded
    as its own event, and if any would be refused none is. finding must be one the check's kind allows (see checks).
    cause rule_unclear means the scouts' instructions did not say: a scout rule (add_scout_rule) or a declined reason
    must follow before the next paper is packed. basis: what was looked at (page, table, crop). by: who decided."""
    return _call(lambda: _project().settle_checks(checks, finding, cause, basis, by, note))


def reopen_check(check: str, reason: str, by: str) -> dict:
    """Undo the finding of a check so it can be settled again; the reason is kept in the ledger. Refused once the
    user has decided the find it holds."""
    return _call(lambda: _project().reopen_check(check, reason, by))


def add_scout_rule(title: str, text: str, by: str, checks: list[str] | None = None, basis: str = "") -> dict:
    """The refining loop of the discovery pass writes a new numbered rule in the scouts' prompt for checks settled as
    rule_unclear, so the next paper's scouts do not split on it. Read get_scouts_prompt first. The prompt before the
    change is kept in prompt/history/scouts-<version>.md."""
    return _call(lambda: _project().add_scout_rule(title, text, checks or [], by, basis))


def scout_rule_declined(check: str, reason: str, by: str) -> dict:
    """Record why no scout rule is written for a check settled as rule_unclear; it closes the loop for that check."""
    return _call(lambda: _project().decline_scout_rule(check, reason, by))


def get_scouts_prompt() -> dict:
    """The scouts' prompt of this project, its version and the rules the loop added to it."""
    def run():
        p = _project()
        path = p.scouts_prompt()
        log = p.prompt_dir / "scout_rules.jsonl"
        lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        return {"scouts_prompt_version": p.scouts_version(), "prompt": path.read_text(encoding="utf-8"),
                "loop_rules": [json.loads(x) for x in lines if x.strip()]}
    return _call(run)


def finds(paper: str, include_decided: bool = False) -> dict:
    """The values the scouts found that the first pass does not hold, grouped by property, each with its material,
    value, page, quote and the scouts that listed it. Give the user the groups to decide. A find a check still
    holds is not listed until that check is settled."""
    def run():
        p = _project()
        pp = p.ledger.paper(paper)
        return {"paper": paper, "stage": pp.stage.value, "next": pp.next_action(),
                "groups": p.find_groups(paper, include_decided),
                "open": len(pp.discovery.open_finds()),
                "held_by_checks": sum(pp.discovery.shown(f) is None for f in pp.discovery.finds.values())}
    return _call(run)


def decide_finds(finds: list[str], decision: Literal["keep", "second_pass", "not_relevant"], user_words: str,
                 by: str, reason: str = "") -> dict:
    """Record the USER's decision on finds; no one else decides. keep: wanted as read. second_pass: wanted, read
    again by a full reading for that property. not_relevant needs a reason. user_words is what the user said, copied
    into the ledger. All are checked first; if any would be refused, none is recorded."""
    return _call(lambda: _project().decide_finds(finds, decision, user_words, by, reason))


READER_TOOLS = [reader_brief, reader_page_text, reader_page_image, reader_digitise, reader_write_rows, reader_fix_rows,
                reader_read_rows,
                reader_write_misprints, reader_check, reader_finish]
PROJECT_TOOLS = [setup_location, list_projects, new_project, new_extractor, use_extractor, add_papers]
DISCOVERY_TOOLS = [import_first_pass, pack_scouts, match, checks, show_check, settle_checks, reopen_check,
                   add_scout_rule, scout_rule_declined, get_scouts_prompt, finds, decide_finds]
REVIEWER_TOOLS = [status, add_paper, pack, pack_scout, filter_candidates, candidates, show_candidates,
                  decide_candidates, reopen_reading, extend_reading, compare, label_diff, items, misprints, show_item,
                  show_items, settle, settle_many, reopen, add_rule, amend_rule, rule_outcome,
                  get_prompt, scoreboard, report, file_paper, unfile, phase_labels, map_phases, export_orchid, drop,
                  withdraw]
TOOLS = READER_TOOLS + PROJECT_TOOLS + DISCOVERY_TOOLS + REVIEWER_TOOLS


# ---------------------------------------------------------------- MCP stdio protocol
def _schema_for(tp: Any) -> dict[str, Any]:
    origin, args = typing.get_origin(tp), typing.get_args(tp)
    if origin in (typing.Union, types.UnionType):
        non_none = [a for a in args if a is not type(None)]
        inner = _schema_for(non_none[0]) if len(non_none) == 1 else {}
        return {"anyOf": [inner, {"type": "null"}]} if type(None) in args else inner
    if origin is typing.Literal:
        return {"type": "string", "enum": list(args)}
    if origin is list or tp is list:
        return {"type": "array", "items": _schema_for(args[0]) if args else {}}
    if origin is dict or tp is dict:
        return {"type": "object"}
    return {str: {"type": "string"}, int: {"type": "integer"}, float: {"type": "number"},
            bool: {"type": "boolean"}}.get(tp, {})


def _coerce(fn: Callable[..., Any], args: dict[str, Any]) -> dict[str, Any]:
    """Convert arguments sent as text to the parameter's type. A client keeps the schema it read when it started,
    so a parameter added later (reader_brief's part) arrives as "4"; a value that does not convert is a bad
    argument, not a silent guess."""
    hints = typing.get_type_hints(fn)
    out = {}
    for name, value in args.items():
        tp = hints.get(name)
        inner = [a for a in typing.get_args(tp) if a is not type(None)]
        if typing.get_origin(tp) in (typing.Union, types.UnionType) and len(inner) == 1:
            tp = inner[0]
        if isinstance(value, str) and value.strip():
            text = value.strip()
            if tp is int:
                value = int(text)
            elif tp is float:
                value = float(text)
            elif tp is bool:
                if text.lower() not in ("true", "false"):
                    raise ValueError(f"{name} must be true or false")
                value = text.lower() == "true"
            elif tp is list or typing.get_origin(tp) is list or tp is dict or typing.get_origin(tp) is dict:
                value = json.loads(text)
        out[name] = value
    return out


def tool_schema(fn: Callable[..., Any]) -> dict[str, Any]:
    hints = typing.get_type_hints(fn)
    props, required = {}, []
    for name, p in inspect.signature(fn).parameters.items():
        sch = dict(_schema_for(hints.get(name, str)))
        if p.default is inspect.Parameter.empty:
            required.append(name)
        else:
            sch["default"] = p.default
        props[name] = sch
    return {"type": "object", "properties": props, "required": required}


def tool_descriptions() -> list[dict[str, Any]]:
    return [{"name": fn.__name__, "description": inspect.cleandoc(fn.__doc__ or ""), "inputSchema": tool_schema(fn)}
            for fn in TOOLS]


def _content(result: dict) -> list[dict]:
    image = result.pop(IMAGE, None)
    content = [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]
    for img in image if isinstance(image, list) else [image] if image else []:
        content.append({"type": "image", "data": img, "mimeType": "image/png"})
    return content


PROTOCOL_VERSION = "2025-06-18"


def handle_request(msg: dict[str, Any]) -> dict[str, Any] | None:
    mid, method, params = msg.get("id"), msg.get("method", ""), msg.get("params")
    if mid is None:
        return None

    def ok(result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def err(code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}

    if params is None:
        params = {}
    elif not isinstance(params, dict):
        return err(-32602, "params must be an object")
    if method == "initialize":
        return ok({"protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
                   "capabilities": {"tools": {}},
                   "serverInfo": {"name": SERVER_NAME, "version": __version__}, "instructions": INSTRUCTIONS})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": tool_descriptions()})
    if method == "tools/call":
        name, arguments = params.get("name"), params.get("arguments")
        if not isinstance(name, str):
            return err(-32602, "params.name must be a string")
        if arguments is not None and not isinstance(arguments, dict):
            return err(-32602, "params.arguments must be an object")
        fn = {f.__name__: f for f in TOOLS}.get(name)
        if fn is None:
            return err(-32602, f"unknown tool {name!r}")
        args = arguments or {}
        bad = set(args) - set(inspect.signature(fn).parameters)
        if bad:
            return ok({"content": [{"type": "text", "text": f"unknown arguments: {sorted(bad)}"}], "isError": True})
        try:
            result = fn(**_coerce(fn, args))
        except (TypeError, ValueError) as exc:
            return ok({"content": [{"type": "text", "text": f"bad arguments: {exc}"}], "isError": True})
        is_error = "error" in result
        return ok({"content": _content(result), "isError": is_error})
    if method in ("resources/list", "prompts/list"):
        return ok({method.split("/")[0]: []})
    return err(-32601, f"method not found: {method}")


def run_stdio(stdin: Any = None, stdout: Any = None) -> None:
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            if not isinstance(msg, dict):
                resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
            else:
                try:
                    resp = handle_request(msg)
                except Exception as exc:  # keep the server alive
                    resp = {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32603, "message": str(exc)}}
        if resp is not None:
            stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            stdout.flush()


def main(argv: list[str] | None = None) -> int:
    global PROJECT
    ap = argparse.ArgumentParser(prog="parallax-mcp", description="parallax MCP server (stdio)")
    ap.add_argument("--project", type=Path,
                    help="a standalone extractor folder (default: PARALLAX_PROJECT, else choose with use_extractor)")
    ap.add_argument("--version", action="version", version=f"parallax-mcp {__version__}")
    a = ap.parse_args(argv)
    PROJECT = a.project
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    run_stdio()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
