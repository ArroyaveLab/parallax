"""Projects and their extractor folders.

    <location>/<project>/project.json
    <location>/<project>/prompt/PROMPT.md, example_rows.jsonl   one prompt for the project, versioned by its hash
    <location>/<project>/prompt/history/, rules.jsonl           the refining loop's record
    <location>/<project>/<name>_extractor/papers/                 PDFs dropped here, and paper_list.csv
    <location>/<project>/<name>_extractor/packets/<paper>/<A|B>/  one sealed packet per reader
    <location>/<project>/<name>_extractor/readings/, output/, ledger.jsonl

A PDF is never copied. paper_list.csv records where it is (in papers/, or a path anywhere else, such as an existing
extraction folder) and its sha256, and every read checks the fingerprint, so a moved or changed file is refused,
never silently swapped. A folder made before projects existed keeps its own prompt/ and still works on its own.

A packet is opened with a key handed out once at packing. Only its sha256 is stored, so the key cannot be read back,
and a reader holding one key reaches one packet.
"""
from __future__ import annotations

import base64
import csv
import hashlib
import json
import re
import secrets
import shutil
import textwrap
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pymupdf

from . import compare as cmp
from . import config, render
from . import discovery as dv
from . import first_pass as fp
from . import rows as checker
from . import scout as sc
from .state import SCOUTS, Cause, Decision, FindDecision, Kind, Ledger, LedgerError, Reader, Stage

RULE_START = re.compile(r"^(\d+)\. \*\*")
PAPER_COLUMNS = ["order", "ledger_id", "set", "file", "doi", "pages", "title", "remark", "path", "sha256"]
PROFILES = Path(__file__).resolve().parent / "profiles"
SCOUT_PROFILE = PROFILES / "scout"
DISCOVERY_SCOUT_PROFILE = PROFILES / "discovery_scout"
SCOUTS_PROMPT, SCOUTS_EXAMPLES = "SCOUTS.md", "scouts_example_rows.jsonl"
DEFAULT_PROFILE = "oxide_thermochemistry"
WORKING_NOTE = """\
# How you work in this run

You work only through the parallax reader tools, with the key you were given. Where the prompt below names files or
commands, use the tool instead:
- `text/` and copying a quote: `reader_page_text` (copy quotes from it exactly)
- rendering and viewing a page: `reader_page_image` (zoom and clip for small print)
- reading points off a figure: `reader_page_image` with grid, then `reader_digitise` with two ticks of each axis and
  the points in pixels of that image; its `figure_for_y` (or `figure_for_x`) goes into the row's `figure` field
- writing `output/<file>.jsonl`: `reader_write_rows`; `misprints.jsonl`: `reader_write_misprints`
- `python check_rows.py`: `reader_check`, until it reports 0 rows with errors
- fixing the rows it names: `reader_fix_rows`, by line number (replace or delete); never resend the whole file
- the end of the work: `reader_finish`, with status done or partial
There is no other reader's work, no settled file and no earlier reading for you to see. `organize.py` is not used.

There is no volume limit. A value is a value: every printed number gets its row, also in a table of hundreds of lines
(every drop of a drop-calorimetry table, every run, every column). The size of a table, the number of pages left or
the effort it takes is never a reason to stop or to finish as partial. Write a long table in batches of about 50 rows
per `reader_write_rows` call and go on until its last line. `partial` is only for a reading the system cuts off; a
partial reading is reopened and you go on until it is done. The comparison refuses a partial reading.
"""
ENTRIES_NOTE = """\
# How you work in this run

You work only through the parallax reader tools, with the key you were given:
- copying a quote: `reader_page_text` (copy quotes from it exactly)
- viewing a page: `reader_page_image` (zoom and clip for small print)
- writing rows: `reader_write_rows`; misprints: `reader_write_misprints`
- checking: `reader_check`, until it reports 0 rows with errors
- fixing the rows it names: `reader_fix_rows`, by line number (replace or delete); never resend the whole file
- the end of the work: `reader_finish`, with status done or partial
There is no other reader's work, no settled file and no earlier reading for you to see.

This reading follows the ORCHID-entries protocol of the prompt below: the values an assessment needs. Where your own
instructions say that every printed number gets a row and that every figure marker is read, they mean, in this
reading, every value the prompt below writes: a value with an ORCHID property code, or a calorimetric value the
prompt lists under code NONE. Any other value gets no row. A figure is read with `reader_digitise` only where it
shows such a value that is printed nowhere else. View every page all the same; an entry can sit in any table,
caption, figure or sentence.

Inside that scope there is no volume limit. Every entry of every table gets its row, also in a table of hundreds of
lines; write a long table in batches of about 50 rows per `reader_write_rows` call and go on until its last line.
`partial` is only for a reading the system cuts off. Your finishing note names each table and figure you wrote no
row for and what it holds; `reader_finish` refuses done until it does.
"""
EXTRACTOR_README = """\
# {name}

An extractor folder of the parallax project {project}. Two independent readers extract every printed value of each
paper; a reviewer settles their disagreements on the page image.

- `papers/` put PDFs here (or add a PDF where it already sits); `paper_list.csv` lists each one with its fingerprint.
  parallax never copies or changes a PDF.
- `output/` the settled rows of each filed paper.
- `ledger.jsonl` every step of every paper, appended, never edited by hand.
- `packets/`, `readings/` the readers' sealed work and the comparisons; parallax manages them.

The prompt is the project's, in `../prompt/PROMPT.md`.
"""



def _where_rows_stop(pk: Packet) -> str:
    """The note an unfinished reading resumes with, from its own rows only."""
    rows = [json.loads(x) for x in pk.output.read_text(encoding="utf-8").splitlines() if x.strip()] \
        if pk.output.exists() else []
    if not rows:
        return "your reading stopped before it wrote any row; start from the beginning"
    # A reader may write the prose of every page first and come back for the long tables, so the last row says
    # nothing about which pages are done; the note names every page that has rows.
    per_page: dict[int, int] = {}
    for r in rows:
        m = re.match(r"\s*p\.?\s*(\d+)", str(r.get("location", "")))
        if m:
            per_page[int(m.group(1))] = per_page.get(int(m.group(1)), 0) + 1
    pages = ", ".join(f"p.{p} ({n})" for p, n in sorted(per_page.items()))
    return (f"your reading stopped before you finished it: {len(rows)} rows written, the last at "
            f"{rows[-1].get('location', '?')}. Rows by page: {pages}. Read your rows first: a page listed here "
            f"already has rows, so write only what is missing on it and never a row your file already holds; then "
            f"go on to the pages with no rows")


class ProjectError(ValueError):
    pass


def clean_rule_words(title: str, text: str) -> tuple[str, str]:
    """The title and text as stored. The prompt gets "N. **title** text" with N chosen here, so a leading "N. " on
    the title or text, or the title repeated in bold at the head of the text, is dropped and cannot double the
    heading."""
    title = re.sub(r"^\s*\d+\.\s+", "", title or "").strip().strip("*").strip()
    text = " ".join((text or "").split())
    text = re.sub(r"^\d+\.\s+", "", text)
    if title and text.startswith(f"**{title}**"):
        text = text[len(title) + 4:].strip()
    return title, text


def _with_rule(prompt: str, title: str, text: str) -> tuple[int, str]:
    """The prompt with a new numbered rule after its last one, and the rule's number."""
    lines = prompt.split("\n")
    starts = [(int(m.group(1)), i) for i, x in enumerate(lines) if (m := RULE_START.match(x))]
    if not starts:
        raise ProjectError("the prompt has no numbered rules to extend")
    last, at = max(starts)
    # Right after the last rule's own lines (its indented continuation), before any paragraph that follows it.
    end = at + 1
    while end < len(lines) and lines[end].strip() and lines[end][:1] in (" ", "\t"):
        end += 1
    number = last + 1
    head = f"{number}. "
    body = textwrap.fill(f"**{title.strip()}** {' '.join(text.split())}", width=120,
                         initial_indent=head, subsequent_indent=" " * len(head), break_on_hyphens=False)
    return number, "\n".join(lines[:end] + body.split("\n") + lines[end:])


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


_FINGERPRINTS: dict[tuple[str, int, int], str] = {}


def fingerprint(path: Path) -> str:
    """sha256 of a file, remembered while its size and modification time are unchanged."""
    st = path.stat()
    key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
    if key not in _FINGERPRINTS:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        _FINGERPRINTS[key] = h.hexdigest()
    return _FINGERPRINTS[key]


def verified(path: Path, sha: str) -> Path:
    if not path.exists():
        raise ProjectError(f"the PDF {path} is gone; put it back there (it was moved or deleted)")
    if sha and fingerprint(path) != sha:
        raise ProjectError(f"the PDF {path} has changed since it was added; parallax reads only the file it recorded")
    return path


# ---------------------------------------------------------------- projects
def reader_profiles() -> list[str]:
    """The bundled reader prompts a project can start from."""
    return sorted(p.name for p in PROFILES.iterdir() if (p / "PROMPT.md").exists()
                  and p not in (SCOUT_PROFILE, DISCOVERY_SCOUT_PROFILE))


def create_project(location: Path, name: str, prompt: Path | None = None, examples: Path | None = None,
                   description: str = "", profile: str | None = None) -> Path:
    """A new project folder at location/name with its prompt: the given file, a bundled profile by name, or the
    default profile."""
    folder = config.project_folder(name, Path(location))
    if (folder / config.PROJECT_FILE).exists():
        raise ProjectError(f"{folder} is already a parallax project")
    if profile and prompt is not None:
        raise ProjectError("give a prompt file or a profile, not both")
    if profile and profile not in reader_profiles():
        raise ProjectError(f"no profile {profile!r}; the profiles are {', '.join(reader_profiles())}")
    if prompt is None:
        prompt = PROFILES / (profile or DEFAULT_PROFILE) / "PROMPT.md"
        examples = prompt.with_name("example_rows.jsonl")
    if not Path(prompt).exists():
        raise ProjectError(f"{prompt} does not exist")
    (folder / "prompt").mkdir(parents=True, exist_ok=True)
    shutil.copy2(prompt, folder / "prompt" / "PROMPT.md")
    if examples and Path(examples).exists():
        shutil.copy2(examples, folder / "prompt" / "example_rows.jsonl")
    (folder / config.PROJECT_FILE).write_text(json.dumps(
        {"name": name, "created": date.today().isoformat(), "description": description,
         "prompt_from": str(prompt)}, indent=1), encoding="utf-8")
    return folder


def create_extractor(project: Path, name: str, source: Path | None = None) -> Extraction:
    """A new extractor folder in project. source, an existing extraction folder (paper_list.csv and papers/), has
    each of its PDFs entered where it sits, under its own ledger id; nothing is written into source."""
    project = Path(project)
    if not (project / config.PROJECT_FILE).exists():
        raise ProjectError(f"{project} is not a parallax project")
    folder = config.extractor_folder(project, name)
    if folder.exists():
        raise ProjectError(f"{folder} already exists")
    for d in ("papers", "packets", "readings", "output"):
        (folder / d).mkdir(parents=True)
    (folder / "README.md").write_text(EXTRACTOR_README.format(name=folder.name, project=project.name),
                                      encoding="utf-8")
    ex = Extraction(folder)
    if source is not None:
        ex.add_from_folder(Path(source))
    return ex


def find_project(path: Path) -> Path | None:
    path = Path(path).resolve()
    for p in (path, *path.parents):
        if (p / config.PROJECT_FILE).exists():
            return p
    return None


@dataclass
class Packet:
    folder: Path
    meta: dict

    @property
    def paper_list(self) -> dict:
        with (self.folder / "paper_list.csv").open(encoding="utf-8-sig", newline="") as f:
            return next(csv.DictReader(f))

    @property
    def pdf(self) -> Path:
        if self.meta.get("pdf"):
            return verified(Path(self.meta["pdf"]), self.meta.get("sha256", ""))
        return self.folder / "papers" / self.paper_list["file"]  # packets made before PDFs stayed in place

    @property
    def scope(self) -> str | None:
        """The protocol this reading follows, from the prompt the packet was packed with."""
        prompt = self.folder / "PROMPT.md"
        return checker.prompt_scope(prompt.read_text(encoding="utf-8")) if prompt.exists() else None

    @property
    def working_note(self) -> str:
        return ENTRIES_NOTE if self.scope == checker.ORCHID_ENTRIES else WORKING_NOTE

    @property
    def output(self) -> Path:
        rec = self.paper_list
        return self.folder / "output" / f"{rec['ledger_id']}_{rec['file'][:-4]}.jsonl"

    @property
    def misprints(self) -> Path:
        return self.folder / "misprints.jsonl"

    @property
    def views(self) -> Path:
        """Every reader_page_image of this reading, one line each, appended; it stays through a reopening."""
        return self.folder / "views.jsonl"

    def save_meta(self) -> None:
        (self.folder / "meta.json").write_text(json.dumps(self.meta, indent=1), encoding="utf-8")


class Extraction:
    """One extractor folder: its papers, packets, comparisons and ledger. The prompt is the project's, or the folder's
    own prompt/ for a folder made before projects."""

    def __init__(self, root: Path):
        self.root = Path(root)
        if (self.root / "prompt" / "PROMPT.md").exists():
            self.prompt_dir, self.project = self.root / "prompt", None
        elif (self.root.parent / config.PROJECT_FILE).exists():
            self.prompt_dir, self.project = self.root.parent / "prompt", self.root.parent
        else:
            raise ProjectError(f"{self.root} is not an extractor folder of a parallax project")
        if not (self.prompt_dir / "PROMPT.md").exists():
            raise ProjectError(f"{self.prompt_dir / 'PROMPT.md'} is missing")
        self.ledger = Ledger(self.root / "ledger.jsonl")

    @staticmethod
    def create(root: Path, prompt: Path, example_rows: Path | None = None) -> Extraction:
        """A standalone folder with its own prompt, outside any project."""
        root = Path(root)
        if (root / "prompt" / "PROMPT.md").exists():
            raise ProjectError(f"{root} is already a project; its prompt is changed by editing prompt/PROMPT.md")
        (root / "prompt").mkdir(parents=True, exist_ok=True)
        for d in ("papers", "packets", "readings", "output"):
            (root / d).mkdir(exist_ok=True)
        shutil.copy2(prompt, root / "prompt" / "PROMPT.md")
        if example_rows:
            shutil.copy2(example_rows, root / "prompt" / "example_rows.jsonl")
        return Extraction(root)

    def siblings(self) -> list[Extraction]:
        """Every extractor folder that shares this prompt, this one included."""
        if self.project is None:
            return [self]
        return [self if f.resolve() == self.root.resolve() else Extraction(f) for f in config.extractors(self.project)]

    def prompt_version(self) -> str:
        h = hashlib.sha256()
        for name in ("PROMPT.md", "example_rows.jsonl"):
            p = self.prompt_dir / name
            if p.exists():
                h.update(p.read_bytes())
        return h.hexdigest()[:12]

    # ------------------------------------------------------------ papers
    def papers(self) -> dict[str, dict]:
        p = self.root / "papers" / "paper_list.csv"
        if not p.exists():
            return {}
        with p.open(encoding="utf-8-sig", newline="") as f:
            return {r["ledger_id"]: r for r in csv.DictReader(f)}

    def pdf_path(self, rec: dict) -> Path:
        path = Path(rec["path"]) if rec.get("path") else self.root / "papers" / rec["file"]
        return verified(path, rec.get("sha256", ""))

    def _write_papers(self, recs: list[dict]) -> None:
        path = self.root / "papers" / "paper_list.csv"
        tmp = path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=PAPER_COLUMNS, extrasaction="ignore")
            w.writeheader()
            w.writerows(recs)
        tmp.replace(path)

    def add_paper(self, paper: str, pdf: Path, doi: str = "", title: str = "", set_: str = "") -> dict:
        """Enter a PDF where it sits: in papers/, or anywhere else by its full path. Nothing is copied."""
        pdf = Path(pdf).resolve()
        if not pdf.is_file() or pdf.suffix.lower() != ".pdf":
            raise ProjectError(f"{pdf} is not a PDF file")
        for ex in self.siblings():
            if paper in ex.papers():
                raise ProjectError(f"{paper} is already entered in {ex.root.name}")
        if any(r["file"] == pdf.name for r in self.papers().values()):
            raise ProjectError(f"a PDF named {pdf.name} is already entered here")
        self.ledger.allowed(Kind.LISTED, paper, "parallax", title=title)
        with pymupdf.open(pdf) as doc:
            pages = doc.page_count
            title = title or (doc.metadata or {}).get("title", "") or ""
        inside = pdf.parent == (self.root / "papers").resolve()
        rec = {"order": len(self.papers()) + 1, "ledger_id": paper, "set": set_, "file": pdf.name, "doi": doi,
               "pages": pages, "title": title, "remark": "", "path": "" if inside else str(pdf),
               "sha256": fingerprint(pdf)}
        self._write_papers([*self.papers().values(), rec])
        self.ledger.record(Kind.LISTED, paper, "parallax", title=title)
        return rec

    def next_id(self, prefix: str = "P") -> str:
        """The next free id prefix001, prefix002, ... across every extractor folder of the project."""
        used = [int(m.group(1)) for ex in self.siblings() for pid in ex.papers()
                if (m := re.fullmatch(re.escape(prefix) + r"(\d+)", pid))]
        return f"{prefix}{max(used, default=0) + 1:03d}"

    def add_inbox(self, prefix: str = "P") -> list[dict]:
        """Enter every PDF in papers/ that is not yet listed, each with the next free id."""
        listed = {r["file"] for r in self.papers().values()}
        return [self.add_paper(self.next_id(prefix), pdf)
                for pdf in sorted((self.root / "papers").glob("*.pdf"), key=lambda p: p.name.lower())
                if pdf.name not in listed]

    def add_from_folder(self, source: Path) -> list[dict]:
        """Enter the PDFs of an existing extraction folder (paper_list.csv with ledger_id, file, doi, title; PDFs in
        papers/) where they sit. A listed PDF that is missing is reported, not skipped silently."""
        source = Path(source).resolve()
        lst = source / "paper_list.csv"
        if not lst.exists():
            raise ProjectError(f"{source} has no paper_list.csv")
        with lst.open(encoding="utf-8-sig", newline="") as f:
            recs = list(csv.DictReader(f))
        added, missing = [], []
        for r in recs:
            pdf = source / "papers" / r["file"]
            if not pdf.exists():
                missing.append(r["file"])
                continue
            added.append(self.add_paper(r["ledger_id"], pdf, r.get("doi", ""), r.get("title", ""), r.get("set", "")))
        if missing:
            (self.root / "missing_from_source.txt").write_text(
                f"Listed in {lst} but not in its papers/ folder:\n" + "\n".join(missing) + "\n", encoding="utf-8")
        return added

    # ------------------------------------------------------------ packets
    def pack(self, paper: str, reader: str) -> str:
        """Build reader's sealed packet and return its key. Packing again starts a new reading with a new key; the
        earlier packet, rows included, is moved to packets/<paper>/superseded/, never deleted."""
        scout = reader == "S"
        r = None if scout else Reader(reader)
        label = "S" if scout else r.value
        rec = self.papers().get(paper)
        if rec is None:
            raise ProjectError(f"{paper} is not entered; add the paper first")
        learning = [(ex, p) for ex in self.siblings() for p in ex.ledger.papers.values()
                    if p.discovery is None and p.stage in (Stage.LEARNING, Stage.DECIDING)]
        if learning:
            def waiting(p):
                if p.stage is Stage.LEARNING:
                    return f"{p.id} ({sum(not i.learned for i in p.items.values())} items)"
                return f"{p.id} ({p.next_action()})"

            raise ProjectError("write the rules from the last round before packing a new reading (and take the "
                               "user's decisions on scout candidates): " + ", ".join(waiting(p) for _, p in learning))
        pdf = self.pdf_path(rec)
        version = self.prompt_version()
        event = Kind.SCOUT_PACKED if scout else Kind.PACKED
        self.ledger.allowed(event, paper, "parallax", **({} if scout else {"reader": label}), prompt_version=version)
        # The reader gets the prompt as it was at packing, even if a rule is added before it finishes. The scout never
        # gets the project's prompt: it reads for any value, not for the prompt's categories.
        if scout:
            own, own_examples = self.prompt_dir / "SCOUT.md", self.prompt_dir / "scout_example_rows.jsonl"
            files = [(own if own.exists() else SCOUT_PROFILE / "PROMPT.md", "PROMPT.md"),
                     (own_examples if own_examples.exists() else SCOUT_PROFILE / "example_rows.jsonl",
                      "example_rows.jsonl")]
        else:
            files = [(self.prompt_dir / n, n) for n in ("PROMPT.md", "example_rows.jsonl")
                     if (self.prompt_dir / n).exists()]
        key, kept = self._new_packet(paper, label, rec, pdf, version, files)
        self.ledger.record(event, paper, "parallax", **({} if scout else {"reader": label}), prompt_version=version,
                           **kept)
        return key

    def _new_packet(self, paper: str, label: str, rec: dict, pdf: Path, version: str,
                    files: list[tuple[Path, str]]) -> tuple[str, dict]:
        """A sealed packet folder holding the paper's entry and the given prompt files, and its key. An earlier
        packet of the same reader, rows included, is moved to packets/<paper>/superseded/, never deleted."""
        folder = self.root / "packets" / paper / label
        kept = {}
        if folder.exists():
            old = folder.parent / "superseded"
            n = 1 + max((int(d.name.split("-")[1]) for d in old.glob(f"{label}-*")), default=0)
            old.mkdir(exist_ok=True)
            folder.rename(old / f"{label}-{n}")
            kept = {"superseded": f"packets/{paper}/superseded/{label}-{n}"}
        (folder / "output").mkdir(parents=True)
        with (folder / "paper_list.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=PAPER_COLUMNS, extrasaction="ignore")
            w.writeheader()
            w.writerow(rec)
        (folder / "misprints.jsonl").write_text("", encoding="utf-8")
        for src, name in files:
            shutil.copy2(src, folder / name)
        key = secrets.token_urlsafe(24)
        # views_recorded marks a reading whose page views are all in views.jsonl; a packet made before that has
        # views no file holds, so finish does not ask it for them.
        Packet(folder, {"paper": paper, "reader": label, "key_sha256": _sha(key.encode()),
                        "prompt_version": version, "pdf": str(pdf), "sha256": rec.get("sha256", ""),
                        "finished": None, "views_recorded": True}).save_meta()
        return key, kept

    def packet(self, paper: str, reader: str) -> Packet:
        folder = self.root / "packets" / paper / (reader if reader in ("S", *SCOUTS) else Reader(reader).value)
        if not (folder / "meta.json").exists():
            raise ProjectError(f"{paper} reader {reader} is not packed")
        return Packet(folder, json.loads((folder / "meta.json").read_text(encoding="utf-8")))

    def misprints(self, paper: str) -> dict[str, list[dict]]:
        """What each reader wrote into misprints.jsonl (places where the paper contradicts itself), reader by reader.
        They are not compared or itemized, so the reviewer reads them here."""
        out = {}
        pp = self.ledger.papers.get(paper)
        for r in SCOUTS if pp is not None and pp.discovery is not None else ("A", "B"):
            try:
                out[r] = _jsonl(self.packet(paper, r).misprints)
            except (ProjectError, FileNotFoundError):
                out[r] = []
        return out

    def reopen_reading(self, paper: str, reader: str, reason: str, by: str, task: str = "") -> str:
        """Let a reader go on with its own reading before the comparison (fix rows the check names, read what a
        partial reading left, or resume one whose agent stopped before finishing) and return its new key. The
        reader keeps the prompt it was packed with, so the round is not mixed, and sees only its own rows and its
        finishing note (or, for an unfinished reading, where its rows stop); the reason stays in the ledger. task,
        if given, is shown to the reader in its brief: it must say only what to read (a page, a table, a figure),
        never what the other reading holds. It is kept in the ledger event, so it is there after a reload.
        reader "S" reopens the scout the same way, until the user decides one of its candidates; its candidates are
        filtered again when it has finished."""
        pk = self.packet(paper, reader)
        # An event without a task is written as it always was.
        data = dict(reader=pk.meta["reader"], reason=reason, **({"task": task.strip()} if task.strip() else {}))
        self.ledger.allowed(Kind.READING_REOPENED, paper, by, **data)
        self._keep_packed_prompt(pk)
        unfinished = not pk.meta.get("finished")
        if unfinished:
            pk.meta["note"] = _where_rows_stop(pk)
        elif not pk.meta.get("note"):
            pk.meta["note"] = self._last_note(paper, pk.meta["reader"])
        key = secrets.token_urlsafe(24)
        pk.meta.update(key_sha256=_sha(key.encode()), finished=None, reopened=pk.meta.get("reopened", 0) + 1,
                       resumed_unfinished=unfinished)
        pk.save_meta()
        self.ledger.record(Kind.READING_REOPENED, paper, by, **data)
        return key

    def extend_reading(self, paper: str, reader: str, task: str, by: str) -> str:
        """After the comparison, let a reader add rows to its own reading and return its new key. The rows the
        comparison saw cannot be changed or removed; the reader reads with the current prompt (a rule written since
        is what it adds for) and is told task, which must say only what to look for, the same for both readers,
        never what the other reading holds. compare then compares the added rows."""
        pk = self.packet(paper, reader)
        if not task.strip():
            raise ProjectError("say what the reader is to add")
        rows_before = len(_jsonl(pk.output)) if pk.output.exists() else 0
        pp = self.ledger.paper(paper)
        if Reader(pk.meta["reader"]) in pp.extending:
            rows_before = pp.extending[Reader(pk.meta["reader"])]
        data = dict(reader=pk.meta["reader"], task=task, rows_before=rows_before,
                    prompt_version=self.prompt_version())
        self.ledger.allowed(Kind.READING_EXTENDED, paper, by, **data)
        if pk.meta.get("prompt_version") != self.prompt_version():
            old = pk.folder / "PROMPT.md"
            if old.exists():
                shutil.copy2(old, pk.folder / f"PROMPT_{pk.meta['prompt_version']}.md")
            shutil.copy2(self.prompt_dir / "PROMPT.md", pk.folder / "PROMPT.md")
            if (self.prompt_dir / "example_rows.jsonl").exists():
                shutil.copy2(self.prompt_dir / "example_rows.jsonl", pk.folder / "example_rows.jsonl")
        key = secrets.token_urlsafe(24)
        pk.meta.update(key_sha256=_sha(key.encode()), finished=None, extended=pk.meta.get("extended", 0) + 1,
                       extend_task=task, rows_before=rows_before, extend_prompt_version=self.prompt_version())
        pk.save_meta()
        self.ledger.record(Kind.READING_EXTENDED, paper, by, **data)
        return key

    def _keep_packed_prompt(self, pk: Packet) -> None:
        """Packets made before prompt snapshots read the current prompt; pin the one they were packed with."""
        if (pk.folder / "PROMPT.md").exists():
            return
        version = pk.meta["prompt_version"]
        if version == self.prompt_version():
            src = self.prompt_dir / "PROMPT.md"
        elif (self.prompt_dir / "history" / f"{version}.md").exists():
            src = self.prompt_dir / "history" / f"{version}.md"
        else:
            raise ProjectError(f"the prompt {version} this reading was packed with is not kept; pack it again")
        shutil.copy2(src, pk.folder / "PROMPT.md")
        if (self.prompt_dir / "example_rows.jsonl").exists():
            shutil.copy2(self.prompt_dir / "example_rows.jsonl", pk.folder / "example_rows.jsonl")

    def _last_note(self, paper: str, reader: str) -> str:
        note = ""
        for line in self.ledger.path.read_text(encoding="utf-8").splitlines():
            e = json.loads(line) if line.strip() else {}
            if e.get("paper") != paper:
                continue
            if (e.get("kind") == Kind.RETURNED.value and e.get("reader") == reader) or \
                    (reader == "S" and e.get("kind") == Kind.SCOUT_RETURNED.value) or \
                    (e.get("kind") == Kind.SCOUT_FINISHED.value and e.get("scout") == reader):
                note = e.get("note", "")
        return note

    def find_packet(self, key: str) -> Packet | None:
        want = _sha(str(key).encode())
        for meta in (self.root / "packets").glob("*/*/meta.json"):
            m = json.loads(meta.read_text(encoding="utf-8"))
            if secrets.compare_digest(m.get("key_sha256", ""), want):
                return Packet(meta.parent, m)
        return None

    def open_packet(self, key: str) -> Packet:
        pk = self.find_packet(key)
        if pk is None:
            raise ProjectError("no packet opens with this key")
        return pk

    # ------------------------------------------------------------ the refining loop
    def _owner(self, item: str) -> Extraction:
        paper = item.rsplit("-", 1)[0]
        for ex in self.siblings():
            if paper in ex.ledger.papers:
                return ex
        raise ProjectError(f"no extractor folder of this project has paper {paper}")

    def add_rule(self, title: str, text: str, items: list[str], by: str, basis: str = "",
                 candidates: list[str] | None = None) -> dict:
        """Write a new numbered rule into the prompt for disagreements settled as rule_unclear, from any extractor
        folder of the project. The prompt before the change is kept in prompt/history/<version>.md, the rule in
        prompt/rules.jsonl, and each item gets its rule_added event, so every rule traces to its disagreements.
        A rule for something the comparison does not make items of (labels such as value_type or topic, a row the
        checker refused) names its basis instead: what was seen, in which papers and rows."""
        title, text = clean_rule_words(title, text)
        if not title or not text:
            raise ProjectError("a rule needs a title and its text")
        candidates = candidates or []
        if not items and not candidates and not basis.strip():
            raise ProjectError("a rule names the disagreements or scout candidates it settles, or its basis (papers "
                               "and rows) if none")
        if len(set(items)) != len(items) or len(set(candidates)) != len(candidates):
            raise ProjectError("an item or candidate is named twice")
        owners = {iid: self._owner(iid) for iid in items}
        for iid, ex in owners.items():
            ex.ledger.allowed(Kind.RULE_ADDED, iid.rsplit("-", 1)[0], by, item=iid, rule="pending")
        cand_owners = {cid: self._owner(cid) for cid in candidates}
        for cid, ex in cand_owners.items():
            ex.ledger.allowed(Kind.CANDIDATE_RULE_ADDED, cid.rsplit("-", 1)[0], by, candidate=cid, rule="pending")
        path = self.prompt_dir / "PROMPT.md"
        number, new = _with_rule(path.read_text(encoding="utf-8"), title, text)
        before = self.prompt_version()
        history = self.prompt_dir / "history"
        history.mkdir(exist_ok=True)
        if not (history / f"{before}.md").exists():
            shutil.copy2(path, history / f"{before}.md")
        path.write_bytes(new.encode("utf-8"))
        after = self.prompt_version()
        with (self.prompt_dir / "rules.jsonl").open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"rule": number, "title": title.strip(), "text": " ".join(text.split()), "items": items,
                                **({"candidates": candidates} if candidates else {}),
                                **({"basis": " ".join(basis.split())} if basis.strip() else {}),
                                "by": by, "version_before": before, "version_after": after}, ensure_ascii=False) + "\n")
        for iid, ex in owners.items():
            ex.ledger.record(Kind.RULE_ADDED, iid.rsplit("-", 1)[0], by, item=iid, rule=str(number),
                             prompt_version=after)
        for cid, ex in cand_owners.items():
            ex.ledger.record(Kind.CANDIDATE_RULE_ADDED, cid.rsplit("-", 1)[0], by, candidate=cid, rule=str(number),
                             prompt_version=after)
        for pid in {cid.rsplit("-", 1)[0] for cid in candidates}:
            self.write_candidates(pid)
        return {"rule": number, "version_before": before, "version_after": after}

    def amend_rule(self, number: int, by: str, reason: str, title: str = "", text: str = "") -> dict:
        """Change or withdraw a numbered rule of the prompt. With a title or text, the rule is rewritten in place
        (the one not given is kept); with neither, it is withdrawn: its place stays, so other rules' references to
        rule numbers still point at the same numbers, and it reads "Withdrawn". Only rules the refining loop added
        (prompt/rules.jsonl) can be changed. The prompt before the change is kept in prompt/history/<version>.md and
        the change, with its reason, in prompt/amendments.jsonl."""
        if not reason.strip():
            raise ProjectError("an amendment gives its reason")
        log = self.prompt_dir / "rules.jsonl"
        mine = {r["rule"]: r for r in _jsonl(log)}
        if number not in mine:
            raise ProjectError(f"rule {number} was not added by the refining loop (rules.jsonl); only those change")
        path = self.prompt_dir / "PROMPT.md"
        lines = path.read_text(encoding="utf-8").split("\n")
        at = next((i for i, x in enumerate(lines)
                   if (m := RULE_START.match(x)) and int(m.group(1)) == number), None)
        if at is None:
            raise ProjectError(f"rule {number} is not in the prompt")
        end = at + 1
        while end < len(lines) and lines[end].strip() and lines[end][:1] in (" ", "\t"):
            end += 1
        current = next((a for a in reversed(self._amendments()) if a["rule"] == number), mine[number])
        if current.get("action") == "withdrawn":
            raise ProjectError(f"rule {number} is already withdrawn")
        title, text = clean_rule_words(title, text)
        action = "amended" if (title.strip() or text.strip()) else "withdrawn"
        new_title = title.strip() or current["title"]
        new_text = " ".join(text.split()) or current["text"]
        if action == "withdrawn":
            new_title, new_text = "Withdrawn.", "This rule no longer applies; ignore it."
        head = f"{number}. "
        body = textwrap.fill(f"**{new_title}** {new_text}", width=120, initial_indent=head,
                             subsequent_indent=" " * len(head), break_on_hyphens=False)
        before = self.prompt_version()
        history = self.prompt_dir / "history"
        history.mkdir(exist_ok=True)
        if not (history / f"{before}.md").exists():
            shutil.copy2(path, history / f"{before}.md")
        path.write_bytes("\n".join(lines[:at] + body.split("\n") + lines[end:]).encode("utf-8"))
        after = self.prompt_version()
        with (self.prompt_dir / "amendments.jsonl").open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"rule": number, "action": action, "title": new_title, "text": new_text,
                                "reason": " ".join(reason.split()), "by": by, "version_before": before,
                                "version_after": after}, ensure_ascii=False) + "\n")
        return {"rule": number, "action": action, "version_before": before, "version_after": after}

    def _amendments(self) -> list[dict]:
        log = self.prompt_dir / "amendments.jsonl"
        return _jsonl(log)

    def scoreboard(self) -> dict:
        """Disagreement per prompt version over every extractor folder of the project: the share of compared lines
        not agreed, and by cause. The loop should drive rule_unclear toward zero; reader_slip is what two
        independent readers are there to catch."""
        rounds: dict[str, dict] = {}
        for ex in self.siblings():
            for p in ex.ledger.papers.values():
                if p.compared is None:
                    continue
                versions = set(p.packed.values())
                v = versions.pop() if len(versions) == 1 else "mixed"
                r = rounds.setdefault(v, {"prompt_version": v, "papers": [], "lines": 0, "disagreements": 0,
                                          "unsettled": 0, "by_cause": {c.value: 0 for c in Cause}})
                r["papers"].append(p.id)
                r["lines"] += sum(int(p.compared.get(s, 0)) for s in cmp.STATUSES)
                r["disagreements"] += len(p.items)
                for i in p.items.values():
                    if i.cause is None:
                        r["unsettled"] += 1
                    else:
                        r["by_cause"][i.cause.value] += 1
                if p.candidates is not None:
                    z = r.setdefault("scout", {"papers": 0, "candidates": 0, "covered": 0, "relevant": 0,
                                               "not_relevant": 0, "undecided": 0})
                    z["papers"] += 1
                    z["candidates"] += len(p.candidates)
                    for c in p.candidates.values():
                        if c.covered:
                            z["covered"] += 1
                        elif c.decision is Decision.RELEVANT:
                            z["relevant"] += 1
                        elif c.decision is Decision.NOT_RELEVANT:
                            z["not_relevant"] += 1
                        else:
                            z["undecided"] += 1
        for r in rounds.values():
            n = r["lines"] or 1
            r["disagreement_share"] = round(r["disagreements"] / n, 4)
            r["rule_unclear_share"] = round(r["by_cause"]["rule_unclear"] / n, 4)
            if "scout" in r:   # values the user wants that the pair, reading to this prompt, did not look for
                r["scout"]["relevant_share"] = round(r["scout"]["relevant"] / n, 4)
        known = self._version_order()
        order = [v for v in known if v in rounds] + [v for v in rounds if v not in known]
        return {"current_prompt": self.prompt_version(), "rounds": [rounds[v] for v in order]}

    def _version_order(self) -> list[str]:
        log = self.prompt_dir / "rules.jsonl"
        events = [*_jsonl(log), *self._amendments()]
        nxt = {r["version_before"]: r["version_after"] for r in events}
        starts = [v for v in nxt if v not in nxt.values()]
        out: list[str] = []
        for v in starts[:1]:
            while v is not None and v not in out:
                out.append(v)
                v = nxt.get(v)
        for r in events:   # anything a broken chain left out
            out += [v for v in (r["version_before"], r["version_after"]) if v not in out]
        return out

    # ------------------------------------------------------------ comparison and review
    def compare(self, paper: str) -> dict:
        a, b = self.packet(paper, "A"), self.packet(paper, "B")
        # A partial reading leaves values unread; comparing it would make the other reader's rows look unmatched.
        # There is no volume limit, so a partial reading is reopened until it is done (Michael, 2026-12-03).
        partial = [pk.meta["reader"] for pk in (a, b) if pk.meta.get("finished") == "partial"]
        if partial:
            raise ProjectError(f"reader {', '.join(partial)} of {paper} finished partial; reopen_reading and let it "
                               "read to the end before the comparison")
        pp = self.ledger.paper(paper)
        if pp.compared is not None and pp.extending:
            return self._compare_added(paper, a, b)
        self.ledger.allowed(Kind.COMPARED, paper, "parallax", counts={"pending": 1})
        counts, items = cmp.compare_paper(paper, a.output, b.output, self.root / "readings")
        self.ledger.record(Kind.COMPARED, paper, "parallax", counts=counts, items=items)
        return {"counts": counts, "disagreements": len(items)}

    def _compare_added(self, paper: str, a: Packet, b: Packet) -> dict:
        """Compare again after rows were added. Rows pair within a place (page and printed number), so only the
        places that got an added row can change: every disagreement there becomes a new item, numbered on from the
        last one, even one that looks like an earlier item (the earlier verdict judged other rows). Elsewhere a
        disagreement already listed keeps its item and verdict; one that is not (an added row paired across places)
        is new too. Earlier items no longer found stay as settled."""
        self.ledger.allowed(Kind.COMPARED, paper, "parallax", counts={"pending": 1}, added=True, items=[])
        pp = self.ledger.paper(paper)
        touched = set()
        for pk in (a, b):
            before = pp.extending.get(Reader(pk.meta["reader"]))
            if before is not None:
                added = _jsonl(pk.output)[before:]
                touched |= {(v["pdf_page"], cmp.first_number(v["value_printed"]))
                            for v in cmp.value_rows_from(added, paper)}
        counts, found = cmp.compare_paper(paper, a.output, b.output, self.root / "readings")
        place = lambda i: {(i["page"], i["value"]), (i["page"], i.get("value_b", ""))}  # noqa: E731
        known = Counter((i.status, i.page, i.value, i.value_b) for i in pp.items.values())
        last = max((int(i.rsplit("-", 1)[1]) for i in pp.items), default=0)
        new, kept = [], 0
        for it in found:
            k = (it["status"], it["page"], it["value"], it.get("value_b", ""))
            if not place(it) & touched and known[k]:
                known[k] -= 1
                kept += 1
                continue
            last += 1
            new.append({**it, "id": f"{paper}-{last:03d}"})
        self.ledger.record(Kind.COMPARED, paper, "parallax", counts=counts, items=new, added=True,
                           places=sorted(f"p.{pg} {v}" for pg, v in touched))
        return {"counts": counts, "disagreements": len(new), "added": True, "places_with_added_rows": len(touched),
                "earlier_items_elsewhere": kept}

    # ------------------------------------------------------------ the scout and the user's decisions
    def scout_rows(self, paper: str) -> list[dict]:
        return _jsonl(self.packet(paper, "S").output)

    def filter_candidates(self, paper: str) -> dict:
        """Match the scout's candidates against both readers' rows. A candidate that prints the same value on the same
        page with a matching quote is linked to the pair row(s) (covered); every other one waits for the user.
        Nothing is dropped."""
        a, b = self.packet(paper, "A"), self.packet(paper, "B")
        # As compare refuses a partial reader: a partial scout left values unlisted, and the user would decide on a
        # part of the paper.
        if self.packet(paper, "S").meta.get("finished") == "partial":
            raise ProjectError(f"the scout of {paper} finished partial; reopen_reading the scout (reader S) and let it "
                               "read to the end before its candidates are filtered")
        rows =[r for r in self.scout_rows(paper) if not sc.is_figure_only(r)]   # a seen figure, not a value
        found = sc.match(rows, _jsonl(a.output), _jsonl(b.output))
        cands = [{"id": sc.candidate_id(paper, int(r["row"])), "page": str(checker.page_of(r["location"]) or ""),
                  "material": r["material"], "property": r["property"],
                  "value": sc.shown_value(r), "covered_by": r["covered_by"], "match_kind": r["match_kind"]}
                 for r in found]
        self.ledger.record(Kind.CANDIDATES_FILTERED, paper, "parallax", candidates=cands)
        self.write_candidates(paper)
        covered = sum(bool(c["covered_by"]) for c in cands)
        return {"paper": paper, "candidates": len(cands), "covered": covered, "open": len(cands) - covered,
                "covered_by_kind": dict(Counter(c["match_kind"] for c in cands if c["covered_by"]))}

    def write_candidates(self, paper: str) -> Path:
        """scout/<paper>.jsonl: every scout row with its links to the pair and the user's decision, rewritten after
        each change, so what was found, linked and decided is readable without the ledger."""
        pp = self.ledger.paper(paper)
        out = self.root / "scout" / f"{paper}.jsonl"
        out.parent.mkdir(exist_ok=True)
        lines = []
        for r in self.scout_rows(paper):
            c = (pp.candidates or {}).get(sc.candidate_id(paper, int(r["row"])))
            if c is None:
                continue
            lines.append(json.dumps({**r, "candidate": c.id, "covered_by": c.covered_by, "match_kind": c.match_kind,
                                     "decision": c.decision.value if c.decision else None, "reason": c.reason,
                                     "user_words": c.user_words, "rule": c.rule}, ensure_ascii=False))
        out.write_text("".join(x + "\n" for x in lines), encoding="utf-8", newline="\n")
        return out

    def candidate_groups(self, paper: str, include_covered: bool = False) -> list[dict]:
        """The scout's candidates of a paper grouped by property, for the user to decide a group at a time. Each
        candidate shows its value, material, page and quote, so the group is judged on what it holds."""
        pp = self.ledger.paper(paper)
        if pp.candidates is None:
            raise ProjectError(f"{paper} has no filtered scout candidates yet")
        by_prop: dict[str, list[dict]] = {}
        for r in self.scout_rows(paper):
            c = pp.candidates.get(sc.candidate_id(paper, int(r["row"])))
            if c is None or (c.covered and not include_covered):
                continue
            key = " ".join(str(r["property"]).lower().split())
            by_prop.setdefault(key, []).append({
                "id": c.id, "material": r["material"], "value": sc.shown_value(r),
                "page": c.page, "quote": r.get("quote") or f"(no usable quote: {r.get('quote_unusable', '')})",
                "source": r.get("source", ""),
                "conditions": r.get("conditions", ""), "note": r.get("note", ""),
                "covered_by": c.covered_by, "match_kind": c.match_kind,
                "decision": c.decision.value if c.decision else None,
                **({"reason": c.reason} if c.reason else {}), **({"rule": c.rule} if c.rule else {})})
        return [{"property": k, "count": len(v), "candidates": v} for k, v in
                sorted(by_prop.items(), key=lambda kv: (-len(kv[1]), kv[0]))]

    def decide_candidates(self, ids: list[str], decision: str, user_words: str, by: str, reason: str = "") -> dict:
        """Record the user's decision on scout candidates. user_words is what the user said, kept in the ledger as
        the record that the decision is theirs; the tool cannot check who is asking, so it is never left empty."""
        Decision(decision)
        if not ids or len(set(ids)) != len(ids):
            raise ProjectError("give each candidate once")
        if not user_words.strip():
            raise ProjectError("a decision on a candidate carries the user's own words")
        for cid in ids:
            self.ledger.allowed(Kind.CANDIDATE_DECIDED, cid.rsplit("-", 1)[0], by, candidate=cid, decision=decision,
                                reason=reason, user_words=user_words)
        for cid in ids:
            self.ledger.record(Kind.CANDIDATE_DECIDED, cid.rsplit("-", 1)[0], by, candidate=cid, decision=decision,
                               reason=reason, user_words=user_words)
        papers = {cid.rsplit("-", 1)[0] for cid in ids}
        for pid in papers:
            self.write_candidates(pid)
        return {"decided": len(ids), "decision": decision,
                "stages": {x: self.ledger.paper(x).stage.value for x in papers},
                "next": {x: self.ledger.paper(x).next_action() for x in papers}}

    # ------------------------------------------------------------ the discovery pass
    def scouts_prompt(self) -> Path:
        """The two scouts' prompt of this project, made from the built-in one the first time it is needed, so the
        refining loop has a file of its own to add rules to."""
        path = self.prompt_dir / SCOUTS_PROMPT
        if not path.exists():
            shutil.copy2(DISCOVERY_SCOUT_PROFILE / "PROMPT.md", path)
        if not (self.prompt_dir / SCOUTS_EXAMPLES).exists():
            shutil.copy2(DISCOVERY_SCOUT_PROFILE / "example_rows.jsonl", self.prompt_dir / SCOUTS_EXAMPLES)
        return path

    def scouts_version(self) -> str:
        self.scouts_prompt()
        h = hashlib.sha256()
        for name in (SCOUTS_PROMPT, SCOUTS_EXAMPLES):
            h.update((self.prompt_dir / name).read_bytes())
        return h.hexdigest()[:12]

    def _record(self, paper: str) -> dict:
        rec = self.papers().get(paper)
        if rec is None:
            raise ProjectError(f"{paper} is not entered; add the paper first")
        return rec

    def import_first_pass(self, paper: str, path: Path, by: str) -> dict:
        """Read the first pass of a paper from an ORCHID literature record file, as it is. The file
        is not changed and its rows are kept in first_pass/<paper>.jsonl. Refused when the file reads another paper
        or names a page the PDF does not have."""
        rec = self._record(paper)
        path = Path(path).resolve()
        try:
            kind, rows = fp.import_rows(path, rec.get("doi", ""), rec.get("sha256", ""))
        except fp.FirstPassError as e:
            raise ProjectError(str(e)) from None
        pages = int(rec.get("pages") or 0)
        if pages and (beyond := [r for r in rows if r["page"] > pages]):
            raise ProjectError(f"{len(beyond)} first-pass rows name a page past the PDF's {pages} (first: "
                               f"{beyond[0]['ref']} on p.{beyond[0]['page']}); this file does not read this PDF")
        data = {"source": kind, "file": str(path), "rows": len(rows), "file_sha256": fingerprint(path)}
        self.ledger.allowed(Kind.FIRST_PASS_IMPORTED, paper, by, **data)
        out = self.root / "first_pass" / f"{paper}.jsonl"
        out.parent.mkdir(exist_ok=True)
        out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8",
                       newline="\n")
        self.ledger.record(Kind.FIRST_PASS_IMPORTED, paper, by, **data)
        return {"paper": paper, "source": kind, "rows": len(rows),
                "pages": sorted({r["page"] for r in rows}), "kept_in": str(out)}

    def first_pass_rows(self, paper: str) -> list[dict]:
        return _jsonl(self.root / "first_pass" / f"{paper}.jsonl")

    def pack_scouts(self, paper: str) -> dict[str, str]:
        """The sealed packets of scouts S1 and S2 and one key for each. Each gets the scouts' prompt and the paper,
        never the other scout's rows or the first pass. Refused while a check settled as rule_unclear waits for its
        scout rule, so every paper is read with the rules the last one taught."""
        rec = self._record(paper)
        waiting = [f"{p.id} ({sum(not c.learned for c in p.discovery.checks.values())} checks)"
                   for ex in self.siblings() for p in ex.ledger.papers.values()
                   if p.discovery is not None and p.stage is Stage.LEARNING]
        if waiting:
            raise ProjectError("write the scout rules from the last paper before packing a new one: "
                               + ", ".join(waiting))
        pdf, version = self.pdf_path(rec), self.scouts_version()
        for s in SCOUTS:
            self.ledger.allowed(Kind.SCOUTS_PACKED, paper, "parallax", scout=s, prompt_version=version)
        keys = {}
        for s in SCOUTS:
            key, kept = self._new_packet(paper, s, rec, pdf, version,
                                         [(self.prompt_dir / SCOUTS_PROMPT, "PROMPT.md"),
                                          (self.prompt_dir / SCOUTS_EXAMPLES, "example_rows.jsonl")])
            self.ledger.record(Kind.SCOUTS_PACKED, paper, "parallax", scout=s, prompt_version=version, **kept)
            keys[s] = key
        return keys

    def _match_file(self, paper: str) -> Path:
        return self.root / "discovery" / f"{paper}_match.json"

    def match(self, paper: str) -> dict:
        """Pair the two scouts, hold every pair and lone row against the first pass, and record the checks a person
        settles and the finds the user decides (discovery.match). A partial scout is refused, as compare refuses a
        partial reader, since it would make the other scout's rows look unmatched."""
        pp = self.ledger.paper(paper)
        if pp.discovery is None:
            raise ProjectError(f"{paper} is not read in the discovery pass")
        partial = [s for s in SCOUTS if pp.discovery.returned.get(s) == "partial"]
        if partial:
            raise ProjectError(f"scout {', '.join(partial)} of {paper} finished partial; reopen_reading it and let it "
                               "read to the end before the match")
        self.ledger.allowed(Kind.MATCHED, paper, "parallax", counts={"pending": 1})
        s1, s2 = (_jsonl(self.packet(paper, s).output) for s in SCOUTS)
        res = dv.match(s1, s2, self.first_pass_rows(paper), paper)
        mf = self._match_file(paper)
        mf.parent.mkdir(exist_ok=True)
        mf.write_text(json.dumps({"lines": res["lines"], "checks": res["checks"]}, ensure_ascii=False, indent=1),
                      encoding="utf-8")
        self.ledger.record(Kind.MATCHED, paper, "parallax", counts=res["counts"],
                           checks=[{k: c[k] for k in ("id", "kind", "page", "value", "other", "note")}
                                   for c in res["checks"]], finds=res["finds"])
        self.write_discovery(paper)
        return {"paper": paper, **res["counts"], "by_kind": dict(Counter(c["kind"] for c in res["checks"]))}

    def _rows_behind(self, paper: str, members: dict) -> dict:
        first = {r["ref"]: r for r in self.first_pass_rows(paper)}
        scouts = {s: {r.get("row"): r for r in _jsonl(self.packet(paper, s).output)} for s in SCOUTS}
        return {"scouts": {s: scouts[s].get(n) for s, n in (members.get("scouts") or {}).items()},
                "first_pass": [first[x] for x in members.get("first_pass") or [] if x in first]}

    def check_rows(self, check_id: str) -> dict:
        """One check with the scout rows and first-pass rows behind it."""
        paper = check_id.rsplit("-", 1)[0]
        d = self.ledger.paper(paper).discovery
        if d is None or check_id not in d.checks:
            raise ProjectError(f"{paper} has no check {check_id}")
        c = d.checks[check_id]
        members = next(x["members"] for x in json.loads(self._match_file(paper).read_text(encoding="utf-8"))["checks"]
                       if x["id"] == check_id)
        return {"check": c.id, "kind": c.kind, "page": c.page, "value": c.value, "other": c.other, "note": c.note,
                "findings_allowed": list(dv.FINDINGS[dv.CheckKind(c.kind)]), "finding": c.finding,
                "cause": c.cause.value if c.cause else None, **self._rows_behind(paper, members)}

    def settle_checks(self, ids: list[str], finding: str, cause: str, basis: str, by: str, note: str = "") -> dict:
        """Settle checks on the page image, all or none. A second look at a settled check keeps the earlier finding
        in previous."""
        Cause(cause)
        if not ids or len(set(ids)) != len(ids):
            raise ProjectError("give each check once")
        data = dict(finding=finding, cause=cause, basis=basis, note=note)
        for cid in ids:
            self.ledger.allowed(Kind.CHECK_SETTLED, cid.rsplit("-", 1)[0], by, check=cid, **data)
        for cid in ids:
            self.ledger.record(Kind.CHECK_SETTLED, cid.rsplit("-", 1)[0], by, check=cid, **data)
        return self._after(ids)

    def reopen_check(self, check_id: str, reason: str, by: str) -> dict:
        self.ledger.record(Kind.CHECK_REOPENED, check_id.rsplit("-", 1)[0], by, check=check_id, reason=reason)
        return self._after([check_id])

    def _after(self, ids: list[str]) -> dict:
        papers = sorted({i.rsplit("-", 1)[0] for i in ids})
        for pid in papers:
            self.write_discovery(pid)
        return {"changed": len(ids), "stages": {x: self.ledger.paper(x).stage.value for x in papers},
                "next": {x: self.ledger.paper(x).next_action() for x in papers}}

    def add_scout_rule(self, title: str, text: str, checks: list[str], by: str, basis: str = "") -> dict:
        """A new numbered rule in the scouts' prompt for checks settled as rule_unclear (the scouts' instructions did
        not say). The prompt before the change is kept in prompt/history/scouts-<version>.md, the rule in
        prompt/scout_rules.jsonl, and each check gets its scout_rule_added event."""
        title, text = clean_rule_words(title, text)
        if not title or not text:
            raise ProjectError("a rule needs a title and its text")
        if not checks and not basis.strip():
            raise ProjectError("a scout rule names the checks it settles, or its basis (papers and rows) if none")
        if len(set(checks)) != len(checks):
            raise ProjectError("a check is named twice")
        owners = {cid: self._owner(cid) for cid in checks}
        for cid, ex in owners.items():
            ex.ledger.allowed(Kind.SCOUT_RULE_ADDED, cid.rsplit("-", 1)[0], by, check=cid, rule="pending")
        path = self.scouts_prompt()
        number, new = _with_rule(path.read_text(encoding="utf-8"), title, text)
        before = self.scouts_version()
        history = self.prompt_dir / "history"
        history.mkdir(exist_ok=True)
        if not (history / f"scouts-{before}.md").exists():
            shutil.copy2(path, history / f"scouts-{before}.md")
        path.write_bytes(new.encode("utf-8"))
        after = self.scouts_version()
        with (self.prompt_dir / "scout_rules.jsonl").open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"rule": number, "title": title.strip(), "text": " ".join(text.split()),
                                "checks": checks, **({"basis": " ".join(basis.split())} if basis.strip() else {}),
                                "by": by, "version_before": before, "version_after": after}, ensure_ascii=False)
                    + "\n")
        for cid, ex in owners.items():
            ex.ledger.record(Kind.SCOUT_RULE_ADDED, cid.rsplit("-", 1)[0], by, check=cid, rule=str(number),
                             prompt_version=after)
            ex.write_discovery(cid.rsplit("-", 1)[0])
        return {"rule": number, "version_before": before, "version_after": after}

    def decline_scout_rule(self, check_id: str, reason: str, by: str) -> dict:
        ex = self._owner(check_id)
        ex.ledger.record(Kind.SCOUT_RULE_DECLINED, check_id.rsplit("-", 1)[0], by, check=check_id, reason=reason)
        return ex._after([check_id])

    def find_groups(self, paper: str, include_decided: bool = False) -> list[dict]:
        """The finds the user decides, grouped by property, each with its value, material, page, quote and which
        scouts listed it. A find a check still holds, or one a check closed, is not shown."""
        d = self.ledger.paper(paper).discovery
        if d is None or d.matched is None:
            raise ProjectError(f"{paper} is not matched yet")
        lines = {x.get("find"): x for x in json.loads(self._match_file(paper).read_text(encoding="utf-8"))["lines"]
                 if x.get("find")}
        by_prop: dict[str, list[dict]] = {}
        for f in d.finds.values():
            if not d.shown(f) or (f.decision is not None and not include_decided):
                continue
            rows = self._rows_behind(paper, lines[f.id])["scouts"]
            r = next(x for x in rows.values() if x)
            by_prop.setdefault(" ".join(f.prop.lower().split()), []).append({
                "id": f.id, "material": f.material, "value": f.value, "page": f.page, "scouts": f.scouts,
                "quote": r.get("quote") or f"(no usable quote: {r.get('quote_unusable', '')})",
                "conditions": r.get("conditions", ""), "source": r.get("source", ""), "note": r.get("note", ""),
                **({"after_check": f.held_by} if f.held_by else {}),
                "decision": f.decision.value if f.decision else None})
        return [{"property": k, "count": len(v), "finds": v}
                for k, v in sorted(by_prop.items(), key=lambda kv: (-len(kv[1]), kv[0]))]

    def decide_finds(self, ids: list[str], decision: str, user_words: str, by: str, reason: str = "") -> dict:
        """The user's decision on finds: keep, second_pass or not_relevant (with a reason). user_words is what the
        user said, kept as the record that the decision is theirs."""
        FindDecision(decision)
        if not ids or len(set(ids)) != len(ids):
            raise ProjectError("give each find once")
        if not user_words.strip():
            raise ProjectError("a decision on a find carries the user's own words")
        data = dict(decision=decision, reason=reason, user_words=user_words)
        for fid in ids:
            self.ledger.allowed(Kind.FIND_DECIDED, fid.rsplit("-", 1)[0], by, find=fid, **data)
        for fid in ids:
            self.ledger.record(Kind.FIND_DECIDED, fid.rsplit("-", 1)[0], by, find=fid, **data)
        return self._after(ids)

    def write_discovery(self, paper: str) -> Path:
        """discovery/<paper>.jsonl: every line of the match with its scout and first-pass rows, the check's finding
        and the user's decision, rewritten after each change, so the outcome is readable without the ledger."""
        d = self.ledger.paper(paper).discovery
        match = json.loads(self._match_file(paper).read_text(encoding="utf-8"))
        members = {c["id"]: c["members"] for c in match["checks"]}
        out = []
        for x in match["lines"]:
            line = {"paper": paper, "line": x["line"], **self._rows_behind(paper, x)}
            if cid := x.get("check"):
                c = d.checks[cid]
                line["check"] = {"id": cid, "kind": c.kind, "finding": c.finding,
                                 "cause": c.cause.value if c.cause else None, "rule": c.rule,
                                 **({"previous": c.previous} if c.previous else {})}
                line["check_members"] = members.get(cid, {})
            if fid := x.get("find"):
                f = d.finds[fid]
                shown = d.shown(f)
                line["find"] = {"id": fid, "shown": shown, "decision": f.decision.value if f.decision else None,
                                "reason": f.reason, "user_words": f.user_words}
            out.append(json.dumps(line, ensure_ascii=False))
        path = self.root / "discovery" / f"{paper}.jsonl"
        path.write_text("".join(x + "\n" for x in out), encoding="utf-8", newline="\n")
        return path

    def item_rows(self, item_id: str) -> dict:
        """The rows of both readers behind one disagreement: same page, same first printed number."""
        paper = item_id.rsplit("-", 1)[0]
        it = self.ledger.paper(paper).items.get(item_id)
        if it is None:
            raise ProjectError(f"{paper} has no disagreement {item_id}")
        out = {}
        for r in Reader:
            rows = []
            for line in self.packet(paper, r.value).output.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                vr = cmp.value_rows_from([row], paper)[0]
                want = it.value_b if (r is Reader.B and it.value_b) else it.value
                if vr["pdf_page"] == it.page and cmp.first_number(vr["value_printed"]) == want:
                    rows.append(row)
            out[r.value] = rows
        return {"item": item_id, "status": it.status, "page": it.page, "value": it.value,
                **({"value_B": it.value_b} if it.value_b else {}), "rows": out}

    def page_crop(self, paper: str, page: int, value: str, quote: str = "", zoom: float = 3.0) -> bytes | None:
        """A PNG of the band of the page where the row's quote prints value, or None if the text layer finds
        neither the quote nor the value."""
        with pymupdf.open(self.pdf_path(self.papers()[paper])) as doc:
            if not 1 <= page <= doc.page_count:
                return None
            pg = doc[page - 1]
            r = crop_rect(pg, value, quote)
            if r is None:
                return None
            band = pymupdf.Rect(pg.rect.x0, max(pg.rect.y0, r.y0 - 60), pg.rect.x1, min(pg.rect.y1, r.y1 + 60))
            return render.png(pg, zoom, band)[0]


def crop_rect(pg: pymupdf.Page, value: str, quote: str = "") -> pymupdf.Rect | None:
    """Where the row sits on the page: its quote (or the part of the quote around the value, since a long quote can
    wrap past what the search matches), and only then the first place the number is printed."""
    number = value.lstrip("-")
    q = " ".join(quote.split())
    hits = pg.search_for(q) if q else []
    if not hits and number and number in q:
        i = q.index(number)
        hits = pg.search_for(q[max(0, i - 30):i + len(number) + 30].strip())
    if not hits and number:
        hits = pg.search_for(number)[:1]
    if not hits:
        return None
    r = pymupdf.Rect(hits[0])
    for h in hits[1:]:
        r |= h
    return r


Project = Extraction  # the name before projects held extractor folders


def all_extractions(extra: list[Path] | None = None) -> list[Extraction]:
    """Every extractor folder of every project at the configured location, plus any standalone folders given."""
    out = []
    loc = config.location()
    if loc is not None and loc.exists():
        for proj in config.projects(loc):
            for f in config.extractors(proj):
                try:
                    out.append(Extraction(f))
                except ProjectError:
                    continue
    for f in extra or []:
        if all(e.root.resolve() != Path(f).resolve() for e in out):
            out.append(Extraction(f))
    return out


# ---------------------------------------------------------------- reader side
def page_text(pk: Packet, page: int) -> str:
    with pymupdf.open(pk.pdf) as doc:
        if not 1 <= page <= doc.page_count:
            raise ProjectError(f"p.{page} does not exist, the PDF has {doc.page_count} pages")
        return doc[page - 1].get_text()


def page_png(pk: Packet, page: int, zoom: float = 2.0, clip: list[float] | None = None,
             grid: bool = False) -> tuple[str, float]:
    """Base64 PNG of one page and the zoom it was rendered at (lower than asked on a page too large to send, see
    render); clip is [x0, y0, x1, y1] as fractions of the page (0 to 1). With grid, a pixel ruler of this image is
    drawn over it, for digitising."""
    if not 0.5 <= zoom <= 6:
        raise ProjectError("zoom must be between 0.5 and 6")
    if clip is not None and not (len(clip) == 4 and 0 <= clip[0] < clip[2] <= 1 and 0 <= clip[1] < clip[3] <= 1):
        raise ProjectError("clip is [x0, y0, x1, y1], fractions of the page with x0 < x1 and y0 < y1")
    with pymupdf.open(pk.pdf) as doc:
        if not 1 <= page <= doc.page_count:
            raise ProjectError(f"p.{page} does not exist, the PDF has {doc.page_count} pages")
    from .figures import fit
    png, used = fit(pk.pdf, page, zoom, clip)
    if not grid:
        with pymupdf.open(pk.pdf) as doc:
            pg = doc[page - 1]
            png = pg.get_pixmap(matrix=pymupdf.Matrix(used, used), clip=render.clip_rect(pg, clip)).tobytes("png")
    return base64.b64encode(png).decode(), used


def record_view(pk: Packet, page: int, zoom: float, clip: list[float] | None, grid: bool) -> None:
    """Keep that a page image was shown, in the packet, so finish knows after a restart which pages were viewed."""
    from datetime import datetime, timezone
    view = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "page": page, "zoom": zoom,
            "clip": clip, "grid": grid}
    with pk.views.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(view) + "\n")


def viewed_pages(pk: Packet) -> set[int]:
    out = set()
    lines = pk.views.read_text(encoding="utf-8").splitlines() if pk.views.exists() else []
    for line in lines:
        try:
            v = json.loads(line)
        except json.JSONDecodeError:
            continue   # a line cut short by a crash; the views before and after it still count
        if isinstance(v, dict) and isinstance(v.get("page"), int):
            out.add(v["page"])
    return out


def figure_gaps(pk: Packet) -> list[str]:
    """Why a reading cannot be done yet for its figures: pages holding a figure never viewed as an image, and
    figures printed in the paper that no row cites. Pages are asked for only when every view of the reading was
    recorded; a scan has no captions, so only its unviewed pages count."""
    from .figures import figure_pages
    captions, holds = figure_pages(pk.pdf)
    out = []
    if pk.meta.get("views_recorded"):
        seen = viewed_pages(pk)
        unviewed = [f"p.{p} ({why})" for p, why in sorted(holds.items()) if p not in seen]
        if unviewed:
            out.append("pages holding a figure were never viewed with reader_page_image: " + ", ".join(unviewed))
    rows = _jsonl(pk.output) if pk.output.exists() else []
    places = checker.row_places(rows)
    missing = [f"Fig. {n} (p.{', p.'.join(map(str, pages))})" for n, pages in
               sorted(captions.items(), key=lambda kv: (len(kv[0]), kv[0]))
               if not checker.points_at(checker.FIGURE_WORD, n, places)]
    if missing:
        out.append("figures with no row citing them in location: " + ", ".join(missing))
    return out


def entries_gaps(pk: Packet, note: str) -> list[str]:
    """Why a reading of the ORCHID-entries protocol cannot be done yet. Most of a paper is outside that protocol, so
    the reader shows it looked: every page viewed as an image, and every table and figure without a row named in
    the finishing note with what it holds. The two readers' lists are compared like their rows."""
    out = []
    if pk.meta.get("views_recorded"):
        with pymupdf.open(pk.pdf) as doc:
            pages = len(doc)
        unviewed = sorted(set(range(1, pages + 1)) - viewed_pages(pk))
        if unviewed:
            out.append("pages never viewed with reader_page_image: " + ", ".join(f"p.{p}" for p in unviewed))
    checker.CACHE.clear()
    paper = checker.load(pk.pdf)
    rows = _jsonl(pk.output) if pk.output.exists() else []
    # Figures by their captions, so a sentence that mentions another paper's Fig. 2 asks for nothing; a table has
    # no such test, and a mentioned table is named in the note like a printed one.
    from .figures import figure_pages
    places = checker.row_places(rows)
    silent = [f"Table {n}" for word, pat, n in checker.places_without_rows(rows, paper)
              if word == "table" and not checker.points_at(pat, n, note)]
    silent += [f"Fig. {n}" for n in sorted(figure_pages(pk.pdf)[0], key=lambda s: (len(s), s))
               if not checker.points_at(checker.FIGURE_WORD, n, places)
               and not checker.points_at(checker.FIGURE_WORD, n, note)]
    if silent:
        out.append("the note does not name these places you wrote no row for (say what each holds, as 'Table 2: "
                   "sample masses'): " + ", ".join(silent))
    return out


def write_lines(pk: Packet, path: Path, records: list[dict], mode: str) -> int:
    if pk.meta.get("finished"):
        raise ProjectError("this reading is finished; it can no longer be changed")
    if mode not in ("append", "replace"):
        raise ProjectError("mode must be append or replace")
    if mode == "replace" and pk.meta.get("rows_before") and path == pk.output:
        raise ProjectError(f"rows 1-{pk.meta['rows_before']} were compared and stay as they are; append new rows")
    # F028 A wiped seven compared misprints with an empty replace; a reader cannot read them back to rewrite them.
    if mode == "replace" and pk.meta.get("rows_before") and path == pk.misprints:
        raise ProjectError("the misprints were compared and stay as they are; append new ones")
    if mode == "replace" and not records and path.exists() and path.read_text(encoding="utf-8").strip():
        raise ProjectError("replace with nothing would empty the file; append, or give the whole new list")
    if not all(isinstance(r, dict) for r in records):
        raise ProjectError("each record must be a JSON object")
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    with path.open("w" if mode == "replace" else "a", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


def fix_lines(pk: Packet, replace: list[dict], delete: list[int]) -> dict:
    """Replace rows ({"line": n, "row": {...}}) and delete rows by line number (from 1, as reader_read_rows and the
    checker count them), all or nothing. The row field is then renumbered 1, 2, ... so a deletion leaves no gap."""
    if pk.meta.get("finished"):
        raise ProjectError("this reading is finished; it can no longer be changed")
    lines = [x for x in pk.output.read_text(encoding="utf-8").splitlines() if x.strip()] if pk.output.exists() else []
    if not replace and not delete:
        raise ProjectError("give rows to replace or lines to delete")
    for fx in replace:
        if not isinstance(fx, dict) or not isinstance(fx.get("line"), int) or not isinstance(fx.get("row"), dict):
            raise ProjectError('each replacement is {"line": <number>, "row": {...}}')
    targets = [fx["line"] for fx in replace] + list(delete)
    if len(set(targets)) != len(targets):
        raise ProjectError("a line is named twice")
    if bad := [n for n in targets if not 1 <= n <= len(lines)]:
        raise ProjectError(f"no line {bad[0]}; the file has {len(lines)} rows")
    if (fixed := pk.meta.get("rows_before")) and (old := [n for n in targets if n <= fixed]):
        raise ProjectError(f"line {old[0]} was compared and stays as it is; only lines after {fixed} can change")
    for fx in replace:
        lines[fx["line"] - 1] = json.dumps(fx["row"], ensure_ascii=False)
    gone = set(delete)
    kept = [x for n, x in enumerate(lines, 1) if n not in gone]
    out, number, renumbered = [], 0, 0
    for x in kept:
        try:
            r = json.loads(x)
        except json.JSONDecodeError:
            out.append(x)  # left for the reader to replace; the checker names it
            continue
        if isinstance(r, dict):
            number += 1
            if r.get("row") != number:
                r["row"], renumbered = number, renumbered + 1
            x = json.dumps(r, ensure_ascii=False)
        out.append(x)
    pk.output.write_text("".join(x + "\n" for x in out), encoding="utf-8", newline="\n")
    return {"rows_in_file": len(out), "replaced": len(replace), "deleted": len(gone), "renumbered": renumbered}


def check(pk: Packet) -> dict:
    """Run the row checker on the reader's file and misprints, against the PDF where it sits."""
    import contextlib
    import io

    if pk.meta["reader"] in ("S", *SCOUTS):
        res = sc.check_file(pk.output, pk.paper_list, pk.pdf) if pk.output.exists() else {
            "errors": 0, "warnings": [], "error_lines": [], "summary": "no candidates written",
            "rows_file_exists": False}
        # A discovery scout's misprints are checked whether or not it has written rows yet.
        if pk.meta["reader"] in SCOUTS:
            rec = pk.paper_list
            bad = checker.misprint_problems({rec["ledger_id"]: rec}, pk.misprints, papers=pk.pdf.parent)
            res["errors"] += len(bad)
            res["error_lines"] = (res["error_lines"] + bad)[:200]
        return res
    buf = io.StringIO()
    files = [str(pk.output)] if pk.output.exists() else []
    pdf = pk.pdf
    with contextlib.redirect_stdout(buf):
        checker.CACHE.clear()
        scope = ["--scope", pk.scope] if pk.scope else []
        checker.main(["--misprints", str(pk.misprints), *scope, *files], pk.folder, pdf.parent)
    lines = buf.getvalue().splitlines()
    errors = [x for x in lines if x.startswith("ERROR")]
    return {"errors": len(errors), "warnings": [x for x in lines if x.startswith("WARN")], "error_lines": errors[:200],
            "summary": lines[-1] if lines else "", "rows_file_exists": bool(files)}


def finish(project: Extraction, pk: Packet, status: str, note: str = "") -> dict:
    if pk.meta.get("finished"):
        raise ProjectError("this reading is already finished")
    if not pk.output.exists():
        raise ProjectError("no rows written")
    result = check(pk)
    if status == "done" and result["errors"]:
        raise ProjectError(f"{result['errors']} rows with errors; fix them or finish as partial with a note")
    # Readers called readings done with whole figure pages never viewed, or a figure without a row (four papers,
    # each a wasted comparison); a figure with nothing to read still gets its `figure only` row.
    if status == "done" and pk.scope == checker.ORCHID_ENTRIES:
        if gaps := entries_gaps(pk, note):
            raise ProjectError("not done: " + "; ".join(gaps))
    elif status == "done" and (gaps := figure_gaps(pk)):
        raise ProjectError("not done: " + "; ".join(gaps) + ". View each such page with reader_page_image and write "
                           "the rows of every figure on it; a figure with nothing to read (a schematic, a micrograph) "
                           "gets one `figure only` row with the figure in its location")
    if status == "partial" and not note.strip():
        raise ProjectError("a partial reading needs a note saying what is left (pages not viewed, last page done)")
    paper, reader = pk.meta["paper"], pk.meta["reader"]
    if reader in SCOUTS:
        try:
            project.ledger.record(Kind.SCOUT_FINISHED, paper, f"scout {reader}", scout=reader, status=status,
                                  errors=result["errors"], note=note)
        except LedgerError as e:
            raise ProjectError(str(e)) from None
        pk.meta.update(finished=status, note=note)
        pk.save_meta()
        return {"paper": paper, "reader": reader, "status": status, "errors": result["errors"], "warnings": 0}
    if reader == "S":
        try:
            project.ledger.record(Kind.SCOUT_RETURNED, paper, "scout", status=status, errors=result["errors"],
                                  note=note)
        except LedgerError as e:
            raise ProjectError(str(e)) from None
        pk.meta.update(finished=status, note=note)
        pk.save_meta()
        return {"paper": paper, "reader": "S", "status": status, "errors": result["errors"], "warnings": 0}
    try:
        project.ledger.record(Kind.RETURNED, paper, f"reader {reader}", reader=reader, status=status, note=note)
        project.ledger.record(Kind.CHECKED, paper, "parallax", reader=reader, errors=result["errors"])
    except LedgerError as e:
        raise ProjectError(str(e)) from None
    pk.meta.update(finished=status, note=note)
    pk.save_meta()
    return {"paper": paper, "reader": reader, "status": status, "errors": result["errors"],
            "warnings": len(result["warnings"])}
