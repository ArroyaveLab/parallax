"""A reader that is an open model behind an OpenAI-compatible endpoint (vLLM, llama.cpp server), not an agent.

The model cannot be trusted to drive tools over a whole paper, so this program does the bookkeeping a reader agent
does itself (which page is next, row numbers, writing, checking, asking for fixes) and leaves the model one job,
reading one page image and writing its rows.

It works on a job folder, which is a packet that carries its own PDF, so it can be copied to a cluster and back.

    python -m parallax.local_reader job  --project FOLDER --paper O001 --reader A --to JOBS/O001_A \
        [--profile orchid_entries] [--rules RULES.md]
    python -m parallax.local_reader read JOBS/O001_A --url http://localhost:8000/v1 --model NAME

A job touches no ledger. Its rows are a reading to score against settled rows, or to bring into a packet later.
The model names each figure; with --read-figures easy (the default) it gives the axis ticks and markers of the easy
ones and parallax's digitiser turns them into values, and the hard ones are listed in figures_to_read.jsonl for a
reader agent. Each page ends with a note on what was left out and why (page_notes.jsonl). Running on Grace and
training an adapter: local/README.md.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from . import figures as fg
from . import prohibited
from . import project as pj

END = "END OF PAGE"
ERROR_LINE = re.compile(r"^ERROR .*?:(\d+) (.*)$")
LOCAL_NOTE = """\
# How you work in this run

You are shown one page of the paper at a time, as an image, together with the text layer of that page. Where the
prompt below names files, tools or commands, ignore them. A program writes and checks your rows for you.
- Values are read from the page image. The text layer loses minus signs, plus-minus, subscripts and degree signs.
- A value is written exactly as printed, also when you think it is a misprint. Never correct it. Write a misprint
  record for it as well, saying what you think is wrong.
- Quotes are copied from the text layer of the page, exactly.
- You answer with rows only: one JSON object per line, as the prompt defines a row, no other text, no code fence.
  After the last row of the page write the page note (below), then a line that says END OF PAGE.
- A misprint record (ledger_id, location, quote, what) is also one JSON object on its own line.
- The program numbers the rows. Leave `row` at 0.

There is no volume limit. A value is a value: every printed number gets its row, also in a table of hundreds of
lines. If your answer is cut off you are asked to go on from where it stopped.

## The page note
Every page ends with one page note, also a page with rows and a page with none, one JSON object on its own line:
{"page_note": 3, "rows_written": <how many rows you wrote for this page>, "left_out": [{"part": "Table 2", "kind":
"samples", "holds": "sample masses and purities"}, {"part": "text, Sec. 2", "kind": "method", "holds": "drop solution
calorimetry at 973 K"}]}
- `left_out` names every part of the page you wrote no row from: each table, each figure, and the text by section.
  A page with no rows names all of its parts, so the note says why nothing was written.
- `kind` is one of: introduction (background, other works' results with no value this protocol keeps), method
  (apparatus, procedure, calibration), samples (preparation, purity, composition of the samples), out_of_scope_values
  (values of a property this protocol does not keep; `holds` names the property), model_or_fit (equations, fitted
  coefficients, calculated curves), structure_or_image (diffraction patterns, structure drawings, micrographs,
  photographs), discussion (argument with no new value), references, acknowledgements, other_article (a publisher
  page or the end of another article).
- `holds` is a few words in your own plain English. A part that holds values this protocol keeps is not left out:
  write its rows.

## Tables
Go through a data table column by column. Every column that holds a value this protocol keeps gets one row for every
line of the table. When a line prints several such values (a pressure and the heat of reaction computed from it, a
heat capacity and an entropy, a drop solution enthalpy and the formation enthalpy from it), each is a row of its own on
every line. An average, a mean or a "selected" value the table prints is one more row and never replaces the lines.
Columns this protocol does not keep (raw rates, counts, sample masses, free-energy functions) get no rows.

## Quotes and sources
- `quote` is a short piece copied character for character from the text layer given with the page. Never retype it
  from the image. When the text layer holds no usable copy (a garbled or missing table cell), leave `quote` empty and
  say why in `quote_unusable`.
- A value the paper takes from another work has `value_type` cited, and `source` names it as the paper does: the
  reference number as printed ("ref. 12", "[12]") or the authors and year.

## Figures: name them, the program reads them
Rule 25 and the reader tools do not exist in this run. For every figure on the page that shows values of a property
this protocol keeps, write one figure record instead of rows, one JSON object on its own line:
{"figure_to_read": "Fig. 2", "page": 4, "shows": "<property> against <axis>, <which samples or series>",
 "data": "measured" or "calculated_only", "markers": <about how many data markers>, "difficulty": "easy" or "hard",
 "why": "<a few words>", "box": [x0, y0, x1, y1]}
- `box` encloses the whole figure with its axes, tick labels and legend, in 0 to 1000 of the page image width (x) and
  height (y) from the top left. The program then shows you the figure alone and asks for its axes and markers.
- `data` is "measured" when the figure has data markers or curves the paper measured, "calculated_only" when every
  line or marker is a calculation, fit or assessment. Both get a record.
- `difficulty` is "easy" for a figure with clear axes and tick labels and few, separate markers (about 30 or fewer, not
  overlapping); "hard" for crowded or overlapping markers, many series, a phase diagram, a log scale without clear
  ticks, or a poor scan.
- No record for a micrograph, photograph, apparatus sketch, crystal-structure drawing, diffraction pattern or
  spectrum, or a figure of a property this protocol does not keep.
"""


class Refused(Exception):
    """The server refused a request for a reason other than its length."""


@dataclass
class Model:
    url: str
    name: str
    max_tokens: int = 8000
    temperature: float = 0.0
    timeout: int = 1800
    seed: int | None = None
    # Passed to the model's chat template with every request (Inkling's reasoning effort, for one).
    template_kwargs: dict | None = None
    # Settings to ask again with when the whole answer went into thinking and nothing was written (a lower effort).
    retry_kwargs: dict | None = None
    usage: dict = field(default_factory=lambda: {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0})

    def __post_init__(self):
        try:
            prohibited.check(self.name)
        except prohibited.ProhibitedModel as e:
            raise pj.ProjectError(str(e)) from None

    def ask(self, messages: list[dict], max_tokens: int | None = None) -> tuple[str, bool]:
        """The reply and whether it was cut off. A reasoning model can spend its whole answer thinking and write nothing;
        with retry_kwargs set, such a request is asked once more with them. One test reading lost whole pages this way."""
        calls = self.usage["calls"]
        text, cut = self._ask(messages, max_tokens, self.template_kwargs)
        # No call counted means the conversation left no room, which a lower effort does not change.
        if cut and not text.strip() and self.usage["calls"] > calls:
            self.usage["no_answer"] = self.usage.get("no_answer", 0) + 1
            if self.retry_kwargs:
                text, cut = self._ask(messages, max_tokens, {**(self.template_kwargs or {}), **self.retry_kwargs})
                if text.strip():
                    self.usage["answered_on_retry"] = self.usage.get("answered_on_retry", 0) + 1
        return text, cut

    def _ask(self, messages: list[dict], max_tokens: int | None, template_kwargs: dict | None) -> tuple[str, bool]:
        """The reply and whether it was cut off at max_tokens. When the conversation leaves less room than max_tokens,
        the answer gets the room there is; with almost none left the reply is empty and counts as cut off."""
        limit = max_tokens or self.max_tokens
        req_body = {"model": self.name, "messages": messages, "max_tokens": limit, "temperature": self.temperature}
        if self.seed is not None:
            req_body["seed"] = self.seed
        if template_kwargs:
            req_body["chat_template_kwargs"] = template_kwargs
        body = json.dumps(req_body).encode()
        headers = {"Content-Type": "application/json"}
        if key := os.environ.get("PARALLAX_MODEL_KEY"):
            headers["Authorization"] = f"Bearer {key}"
        req = urllib.request.Request(self.url.rstrip("/") + "/chat/completions", body, headers)
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    out = json.load(resp)
                break
            except urllib.error.HTTPError as e:
                if e.code != 400:
                    raise
                said = e.read().decode("utf-8", "replace")
                room = _room_left(said)
                if room is None:
                    # Refused for another reason; asking again changes nothing. The server's words go with it, since
                    # its own log shows only "400 Bad Request".
                    raise Refused(said[:1000]) from e
                self.usage["context_full"] = self.usage.get("context_full", 0) + 1
                if room < 1024 or max_tokens:
                    return "", True
                return self._ask(messages, room, template_kwargs)
            except (urllib.error.URLError, TimeoutError):
                if attempt == 2:
                    raise
                time.sleep(10 * (attempt + 1))
        self.usage["calls"] += 1
        for k in ("prompt_tokens", "completion_tokens"):
            self.usage[k] += (out.get("usage") or {}).get(k) or 0
        choice = out["choices"][0]
        return choice["message"]["content"] or "", choice.get("finish_reason") == "length"


def make_job(ex: pj.Extraction, paper: str, reader: str, dest: Path, profile: str | None = None,
             rules: Path | None = None) -> Path:
    """A job folder for one reading of one paper, with the prompt as it is now and a copy of the PDF. profile names a
    prompt shipped with parallax (orchid_entries) to read with instead of the project's own; rules is a file of
    project rules, copied word for word to LOCAL_RULES.md."""
    rec = ex.papers().get(paper)
    if rec is None:
        raise pj.ProjectError(f"{paper} is not entered in {ex.root}")
    if reader not in ("A", "B", "S"):
        raise pj.ProjectError("reader is A, B or S (the scout)")
    dest = Path(dest)
    if dest.exists() and any(dest.iterdir()):
        raise pj.ProjectError(f"{dest} is not empty")
    (dest / "output").mkdir(parents=True)
    (dest / "papers").mkdir()
    shutil.copy2(ex.pdf_path(rec), dest / "papers" / rec["file"])
    with (dest / "paper_list.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=pj.PAPER_COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerow({**rec, "path": ""})
    (dest / "misprints.jsonl").write_text("", encoding="utf-8")
    if reader == "S":
        own, own_rows = ex.prompt_dir / "SCOUT.md", ex.prompt_dir / "scout_example_rows.jsonl"
        shutil.copy2(own if own.exists() else pj.SCOUT_PROFILE / "PROMPT.md", dest / "PROMPT.md")
        shutil.copy2(own_rows if own_rows.exists() else pj.SCOUT_PROFILE / "example_rows.jsonl",
                     dest / "example_rows.jsonl")
    else:
        src = pj.PROFILES / profile if profile else ex.prompt_dir
        if profile and not (src / "PROMPT.md").exists():
            raise pj.ProjectError(f"parallax has no profile {profile}")
        for name in ("PROMPT.md", "example_rows.jsonl"):
            if (src / name).exists():
                shutil.copy2(src / name, dest / name)
    if rules:
        shutil.copy2(rules, dest / "LOCAL_RULES.md")
    # No "pdf" entry, so the packet reads the copy in papers/ wherever the folder is moved.
    pj.Packet(dest, {"paper": paper, "reader": reader, "prompt_version": ex.prompt_version(),
                     "sha256": rec.get("sha256", ""), "finished": None, "views_recorded": True}).save_meta()
    return dest


def open_job(folder: Path) -> pj.Packet:
    folder = Path(folder)
    if not (folder / "meta.json").exists():
        raise pj.ProjectError(f"{folder} is not a job folder")
    return pj.Packet(folder, json.loads((folder / "meta.json").read_text(encoding="utf-8")))


def _room_left(said: str) -> int | None:
    """Tokens left for the answer, from vLLM's refusal of a request longer than the model's context."""
    total = re.search(r"maximum context length is (\d+)", said)
    # vLLM fits the answer to the room left on its own; it refuses only a prompt longer than the context.
    used = re.search(r"prompt contains (?:at least )?(\d+) input tokens", said)
    if not total or not used:
        return None
    return int(total.group(1)) - int(used.group(1)) - 64


NUMBER_FIELD = re.compile(r'"(value|value_printed|uncertainty|uncertainty_printed)"\s*:\s*(-?[0-9][0-9.eE+-]*)')


def parse_reply(text: str) -> tuple[list[dict], list[str], bool]:
    """Rows, lines that are not a JSON object, and whether the page was closed with the END line."""
    rows, bad, ended = [], [], False
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("```"):
            continue
        if line.upper().startswith(END):
            ended = True
            break
        try:
            # strict=False: a quote copied exactly from a text layer can hold a control character (one test paper
            # stores its minus as byte 02), which strict JSON refuses inside a string.
            r = json.loads(line, strict=False)
        except json.JSONDecodeError:
            bad.append(line)
            continue
        if isinstance(r, dict):
            # A value written as a JSON number keeps the digits the model wrote: 4.10 stays 4.10, not 4.1.
            for k, literal in NUMBER_FIELD.findall(line):
                if not isinstance(r.get(k), str):
                    r[k] = literal
            rows.append(r)
        else:
            bad.append(line)
    return rows, bad, ended


def _system(pk: pj.Packet, pages: int, whole_text: bool) -> str:
    rec = pk.paper_list
    examples = pk.folder / "example_rows.jsonl"
    parts = [LOCAL_NOTE,
             f"# The paper\n\npaper: {rec['file'][:-4]}\nledger_id: {rec['ledger_id']}\ndoi: {rec['doi']}\n"
             f"pages: {pages}\n",
             (pk.folder / "PROMPT.md").read_text(encoding="utf-8")]
    rules = pk.folder / "LOCAL_RULES.md"
    if rules.exists():
        # The project's refined rules, condensed to fit a local model's context.
        parts.append(rules.read_text(encoding="utf-8"))
    if examples.exists():
        parts.append("# Example rows\n\n" + examples.read_text(encoding="utf-8"))
    if whole_text:
        # One page alone hides what a table's columns, a sample name or a method mean; the rest of the paper says.
        text = "\n".join(f"--- p.{p} ---\n{pj.page_text(pk, p)}" for p in range(1, pages + 1))
        parts.append("# Text layer of the whole paper, for context only\n\nNever take a value from it.\n\n" + text)
    return "\n\n".join(parts)


def _page_end(pdf: Path, page: int, length: int = 500) -> str:
    """The last running text of a page: the bottom of its rightmost column, without the header, the page number and
    captions. Empty when the page has no text layer."""
    with pymupdf.open(pdf) as doc:
        p = doc[page - 1]
        top, bottom, width = p.rect.y0 + 0.08 * p.rect.height, p.rect.y0 + 0.96 * p.rect.height, p.rect.width
        blocks = [b for b in p.get_text("blocks") if b[6] == 0 and b[3] > top and b[1] < bottom
                  and b[2] - b[0] > 0.15 * width and not re.match(r"\s*(?:Fig|FIG|Table|TABLE|Scheme)", b[4])]
    if not blocks:
        return ""
    right = max(b[0] for b in blocks)
    column = sorted((b for b in blocks if b[0] > right - 0.1 * width), key=lambda b: b[1])
    return re.sub(r"\s+", " ", " ".join(b[4] for b in column)).strip()[-length:]


def _page_message(pk: pj.Packet, page: int, pages: int, zoom: float) -> dict:
    png, _ = pj.page_png(pk, page, zoom)
    pj.record_view(pk, page, zoom, None, False)
    before = _page_end(pk.pdf, page - 1) if page > 1 else ""
    # A sentence cut by the page break hides its subject: "between bulk spha-" / "lerite and bulk wurtzite is 3.61".
    joined = (f"The page before, p.{page - 1}, ends with this text:\n\n{before}\n\nWhen the first sentence of p.{page} "
              "goes on from it, read the two parts as one sentence, and take the phases, the quantity and the "
              f"conditions of a value on p.{page} from the whole sentence. Values printed in this ending belong to "
              f"p.{page - 1}: write no row for them, and quote only from p.{page}.\n\n") if before else ""
    found, _ = _font_signs(pk.pdf, page)
    shown = [f'"{raw}" is printed {printed}' for raw, printed in list(found.items())[:20] if printed]
    fonts = ("A symbol font on this page stores signs as digits in the text layer: "
             f"{'; '.join(shown)}. Copy quotes as the text layer has them, and write value_printed and value as the "
             "page image prints them, with the sign.\n\n") if shown else ""
    words = (f"Page {page} of {pages} (p.{page}). Its text layer, for copying quotes:\n\n{pj.page_text(pk, page)}\n\n"
             f"{fonts}{joined}Write the rows of every value on this page, then {END}.")
    return {"role": "user", "content": [{"type": "text", "text": words},
                                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{png}"}}]}


def _complete_lines(text: str) -> str:
    """A cut-off reply without its last, unfinished line."""
    return text if text.endswith("\n") else text[:text.rfind("\n") + 1]


def _read_page(model: Model, base: list[dict], max_parts: int) -> tuple[list[dict], list[str], bool]:
    messages, rows, bad = list(base), [], []
    for _ in range(max_parts):
        text, cut = model.ask(messages)
        if cut:
            text = _complete_lines(text)
        got, wrong, ended = parse_reply(text)
        rows += got
        bad += wrong
        if ended or not cut:
            return rows, bad, True
        if not got:
            return rows, bad, False  # nothing whole fits in one answer; asking again would repeat it
        messages += [{"role": "assistant", "content": text},
                     {"role": "user", "content": "Your answer was cut off. Go on with the next row after the last "
                                                 f"one above. Do not repeat a row. End with {END}."}]
    return rows, bad, False


def _complete_page(model: Model, base: list[dict], rows: list[dict], max_parts: int) -> list[dict]:
    """One more pass over the page for values that have no row yet. Models tend to stop a long table early."""
    written = "\n".join(f"{r.get('location', '')} | {r.get('quantity', r.get('property', ''))} | {_value(r)}"
                        for r in rows)
    ask = ("These are the rows you wrote for this page (location | quantity | value):\n\n" + (written or "(none)") +
           "\n\nLook at the page image again. Go through every table line by line, every column this protocol keeps, "
           "and every paragraph. Write the rows still missing, whole, one JSON object per line, then "
           f"{END}. If nothing is missing, write {END} alone.")
    got, _, _ = _read_page(model, [*base, {"role": "user", "content": ask}], max_parts)
    have = {(str(r.get("location")), _value(r)) for r in rows}
    return [r for r in got if (str(r.get("location")), _value(r)) not in have]


# Words for a column that gives no entry. NONE is not among them: in the protocol it is the code of a kept value that
# has no ORCHID code yet (a heat of reaction); reading it as "not kept" once lost two whole columns of heats.
NOT_KEPT = {"state", "not_kept", "not kept"}


def _tables(model: Model, base: list[dict]) -> list[dict]:
    """The page's data tables: label, number of data lines, and every column with the property code it holds. Asking
    for every column, each with a decision, keeps a model from leaving a kept column out without saying so."""
    ask = ("Do not write rows now. List every data table on this page, one JSON object per line: "
           '{"table": "Table 2", "lines": <number of data lines>, "columns": [{"heading": "<the column heading as '
           'printed>", "code": "<the property code this protocol gives its values (NONE with the topic for a kept '
           'value without a code), or state when the column gives the condition each line was measured at '
           '(temperature, composition, sample), or not_kept when this protocol keeps none of its values>", "why": '
           '"<for state or not_kept: which rule or table of the protocol says so>"}]}. A measured or calculated '
           'pressure, heat, entropy, Gibbs energy or equilibrium constant is a value, not a state. Name every column of '
           'the table, left to right, also the ones not kept. A heading printed over two or more sub-columns gives one '
           'column for each sub-column, named "<heading>, <sub-heading>" (x over equilibrium and chemisorbed is "x, '
           'equilibrium" and "x, chemisorbed"). '
           f"Count the lines from the image. Then {END}. A page "
           f"without a data table gets {END} alone.")
    text, _ = model.ask([*base, {"role": "user", "content": ask}])
    out = []
    for t in parse_reply(text)[0]:
        if not isinstance(t.get("table"), str):
            continue
        cols = t.get("columns")
        order = []
        if isinstance(cols, list):
            order = [str(c.get("heading")) for c in cols if isinstance(c, dict) and c.get("heading")]
            keep = [str(c.get("heading")) for c in cols if isinstance(c, dict) and c.get("heading")
                    and str(c.get("code", "")).strip().lower() not in NOT_KEPT]
            left = [{"heading": str(c.get("heading")), "code": str(c.get("code")), "why": str(c.get("why", ""))}
                    for c in cols if isinstance(c, dict) and str(c.get("code", "")).strip().lower() in NOT_KEPT]
        else:
            keep, left = [str(c) for c in t.get("keep") or []], []
        if keep:
            out.append({"table": t["table"].strip(), "lines": t.get("lines"), "keep": keep, "not_kept": left,
                        "order": order or keep})
    return out


def _in_table(r: dict, label: str) -> bool:
    # "Table I" must not take "Table II" rows.
    return re.search(re.escape(label) + r"(?!\w|\.\d)", str(r.get("location", ""))) is not None


def _project_rules(folder: Path, numbers: tuple[int, ...]) -> str:
    """Project rules quoted word for word from the job's LOCAL_RULES.md, for a request where they decide the answer."""
    path = folder / "LOCAL_RULES.md"
    if not path.exists():
        return ""
    text = path.read_text(encoding="utf-8")
    found = [m.group(0).strip() for n in numbers
             if (m := re.search(rf"(?ms)^{n}\. .*?(?=^\d+\. |\Z)", text))]
    return "\n\n".join(found)


# Hyphen, minus, en dash, em dash: old typeset tables print the minus of a heading as an em dash.
MINUS_HEADING = re.compile(r"^\s*[-\u2212\u2013\u2014]")


def _second_values(rows: list[dict], page_text: str) -> str | None:
    """A cell of the column as the text layer prints it when the column's cells hold two values, the second in
    parentheses ("257 (20529)" under "m2/g (m2/mol)", "6 (8.1)" under "BET (XRD)"), else None. Gemma wrote only the
    first value of such cells, 64 of Levchenko's Table 1 values. Most rows must show the pattern, so a stray
    parenthesis does not make a column double, and a value and its uncertainty in a garbled text layer ("71.73 ( 0.72")
    has no closing parenthesis. An uncertainty in the last digits ("5.152 (2)", Radha's Table I) is a whole number of
    one or two digits below its value, and a column of those is not double."""
    found, digits = [], 0
    for r in rows:
        v = _value(r).replace(" ", "")
        if re.fullmatch(r"[-\u2212]?\d[\d.,]*", v):
            m = re.search(rf"(?<![\d.]){re.escape(v)}[ \t]*\([ \t]*([-\u2212]?\d[\d.,]*)[ \t]*\)", page_text)
            if m:
                found.append(m.group(0))
                second = m.group(1)
                try:
                    digits += re.fullmatch(r"\d{1,2}", second) is not None and \
                        float(second) < abs(float(v.replace("\u2212", "-").replace(",", "")))
                except ValueError:
                    pass
    if len(found) < 3 or len(found) < 0.6 * len(rows) or digits >= len(found) / 2:
        return None
    return found[0]


def _read_tables(model: Model, base: list[dict], tables: list[dict], max_parts: int,
                 folder: Path | None = None, page_text: str = "") -> list[dict]:
    """Every kept column of every table, asked for one column at a time, since models drop whole columns. A column whose
    heading carries a minus gets the project's rules on that sign quoted with the request: among seventy rules the
    model loses them (a test run wrote a whole column of such values without the minus). A column whose cells print a
    second value in parentheses is asked for again for that value."""
    sign_rules = _project_rules(folder, (9, 38, 52)) if folder else ""
    rows = []
    for t in tables:
        by_col = {col: _read_column(model, base, t, col, max_parts, sign_rules) for col in t["keep"]}
        for col in t["keep"]:
            cell = _second_values(by_col[col], page_text)
            if cell:
                by_col[col] = by_col[col] + _read_column(model, base, t, col, max_parts, sign_rules, second=cell)
        first = dict(by_col)
        done = set()
        for col in t["keep"]:
            twin = _twin_column(col, first)
            if twin is None or col in done:
                continue
            # Two columns with the very same values: one was read in the other's place (a reading wrote the drop
            # solution enthalpies a second time under the heading beside them). Which one is not known, so both are
            # read again, and a new reading that differs from the other column's values replaces the old one.
            for a, b in ((col, twin), (twin, col)):
                warn = (f"Your rows for \"{a}\" have the same values as your rows for \"{b}\", so one of them was "
                        f"read from the wrong column. Find \"{a}\" by its place and read it again.")
                again = _read_column(model, base, t, a, max_parts, sign_rules, warn)
                if again and _numbers(again) != _numbers(first[b]):
                    by_col[a] = again
            done |= {col, twin}
        for col in t["keep"]:
            rows += by_col[col]
    return rows


def _place_words(t: dict, col: str) -> str:
    order = t.get("order") or t["keep"]
    if col not in order or len(order) < 2:
        return ""
    i = order.index(col)
    left = f"right of \"{order[i - 1]}\"" if i > 0 else "the first column"
    right = f"left of \"{order[i + 1]}\"" if i + 1 < len(order) else "the last column"
    return f" It is column {i + 1} of {len(order)} counted from the left: {left}, {right}."


def _read_column(model: Model, base: list[dict], t: dict, col: str, max_parts: int, sign_rules: str,
                 warn: str = "", second: str = "") -> list[dict]:
    if second:
        ask = (f"Each cell of column \"{col}\" of {t['table']} on this page prints two values, the second in "
               f"parentheses, as in \"{second}\". You wrote the first values. Now write the rows of the values in "
               f"parentheses: one row for every data line of the table ({t['lines']} lines), in the order printed, "
               f"each value exactly as printed, with `quantity` and `unit` for what the value in parentheses is (the "
               f"heading names it).{_place_words(t, col)} `location` names the table, the line and the column, with "
               f"\"value in parentheses\". When this protocol keeps none of these values (a count of drops or runs, an "
               f"uncertainty already written with its value), write {END} alone. Then {END}.")
        got, _, _ = _read_page(model, [*base, {"role": "user", "content": ask}], max_parts)
        return [r for r in got if not _is_figure(r) and not _is_misprint(r) and not _is_page_note(r)]
    ask = (f"Write the rows of column \"{col}\" of {t['table']} on this page: one row for every data line of the "
           f"table ({t['lines']} lines), in the order printed, each value exactly as printed, and a row for a "
           f"printed average or selected value of the column.{_place_words(t, col)} `location` names the table, the "
           f"line and the column. Only this column. Then {END}.")
    if warn:
        ask = warn + "\n\n" + ask
    if sign_rules and MINUS_HEADING.match(col):
        ask += f"\n\nThis heading carries a minus. The project's rules on it:\n\n{sign_rules}"
    got, _, _ = _read_page(model, [*base, {"role": "user", "content": ask}], max_parts)
    return [r for r in got if not _is_figure(r) and not _is_misprint(r) and not _is_page_note(r)]


def _numbers(rows: list[dict]) -> list[str]:
    return sorted(_value(r).replace(" ", "") for r in rows)


def _twin_column(col: str, by_col: dict[str, list[dict]]) -> str | None:
    """Another column read with the same values (three or more), or None."""
    mine = _numbers(by_col[col])
    if len(mine) < 3:
        return None
    return next((other for other, rows in by_col.items() if other != col and _numbers(rows) == mine), None)


def _read_text(model: Model, base: list[dict], max_parts: int) -> list[dict]:
    """On a page with a table, the running text gets a request of its own: a model that wrote both tables of a page in
    full left out every value in the paragraphs beside them (heats of reaction, a heat of sublimation, dissociation
    energies)."""
    ask = ("Now only the running text of this page: the paragraphs, footnotes and equations, not the tables. Write a row "
           "for every value there that this protocol keeps (measured, derived, selected or cited), also a value already "
           "given in a table when the text states it again with its own words or a different number of digits. Go "
           "paragraph by paragraph to the end of each one. A value printed with ~, <, > or about, a value cited from "
           "another work, and a value used only in a calculation are values too. "
           f"`location` names the column of text. Then {END}. Text with no such value gets {END} alone.")
    got, _, _ = _read_page(model, [*base, {"role": "user", "content": ask}], max_parts)
    return [r for r in got if not _is_figure(r) and not _is_misprint(r) and not _is_page_note(r)]


FIGURE_SYSTEM = ("You read figures of scientific papers for a thermodynamic database. You give axis calibrations and "
                 "the positions of data markers as JSON, nothing else.")


def _json_object(text: str) -> dict | None:
    """The first JSON object in a reply, also when the model wraps it in a code fence or a sentence."""
    start = text.find("{")
    while start != -1:
        try:
            got, _ = json.JSONDecoder().raw_decode(text[start:])
            if isinstance(got, dict):
                return got
        except json.JSONDecodeError:
            pass
        start = text.find("{", start + 1)
    return None


def _figure_view(pk: pj.Packet, page: int, box: list, zoom: float) -> tuple[list[float], float, str, int, int]:
    """The clip of a figure box (0 to 1000 of the page) with a margin, its image, and the image size in pixels."""
    x0, y0, x1, y1 = (float(v) / 1000 for v in box)
    m = 0.02
    clip = [max(0.0, x0 - m), max(0.0, y0 - m), min(1.0, x1 + m), min(1.0, y1 + m)]
    if not (clip[0] < clip[2] and clip[1] < clip[3]):
        raise ValueError(f"figure box {box} is empty")
    png, used = pj.page_png(pk, page, zoom, clip)
    import base64
    pix = pymupdf.Pixmap(base64.b64decode(png))
    return clip, used, png, pix.width, pix.height


def _tick_position(p, axis: int) -> float:
    """A tick's place along its axis. Some models give the tick as the whole point [x, y]; the axis picks the part."""
    if isinstance(p, (list, tuple)) and len(p) == 2:
        p = p[axis]
    return float(p)


def _keep_figure_answer(pk: pj.Packet, page: int, fig: str, why: str, text: str) -> None:
    # The model's own answer, so a figure that gave no values can be diagnosed afterwards.
    with (pk.folder / "figure_answers.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"page": page, "figure": fig, "why": why, "answer": text[:20000]}, ensure_ascii=False) + "\n")


def _points(at) -> list:
    """One marker [x, y], or a series' markers [[x, y], ...]: models give both."""
    return [a for a in at] if at and isinstance(at[0], (list, tuple)) else [at]


def _panels(model: Model, png: str, fig: str) -> list[tuple[str, list[float]]]:
    """The separate plots of a figure, each with its box in 0 to 1000 of the figure image; [] when the answer is unusable."""
    image = {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{png}"}}
    ask = (f"This is {fig}. Does it hold several separate plots, each with its own axes? Answer one JSON object: "
           '{"panels": [{"panel": "<its label as printed, or a few words naming it>", "box": [x0, y0, x1, y1]}]}, '
           "each box enclosing one plot with its axes and tick labels, in 0 to 1000 of this image width (x) and height "
           "(y) from the top left. A figure of one plot gives one panel.")
    text, _ = model.ask([{"role": "system", "content": FIGURE_SYSTEM},
                         {"role": "user", "content": [image, {"type": "text", "text": ask}]}])
    got = _json_object(text) or {}
    out = []
    for i, pnl in enumerate(got.get("panels") or [], 1):
        try:
            box = [float(v) for v in pnl["box"]]
        except (KeyError, TypeError, ValueError):
            return []
        if len(box) != 4 or not (0 <= box[0] < box[2] <= 1000 and 0 <= box[1] < box[3] <= 1000):
            return []
        out.append((str(pnl.get("panel") or f"panel {i}").strip(), box))
    return out


def _page_box(clip: list[float], box: list[float]) -> list[float]:
    """A box in 0 to 1000 of a figure image, as 0 to 1000 of the page."""
    w, h = clip[2] - clip[0], clip[3] - clip[1]
    return [1000 * (clip[0] + box[0] / 1000 * w), 1000 * (clip[1] + box[1] / 1000 * h),
            1000 * (clip[0] + box[2] / 1000 * w), 1000 * (clip[1] + box[3] / 1000 * h)]


def _read_plot(model: Model, pk: pj.Packet, page: int, fig: str, box, zoom: float,
               panel: str = "") -> tuple[dict[str, list], str]:
    """The digitised series of one plot: the model gives ticks and markers, the program the values."""
    try:
        clip, used, png, w, h = _figure_view(pk, page, box or [], zoom)
    except (ValueError, TypeError, pj.ProjectError) as e:
        return {}, f"no usable box: {e}"
    pj.record_view(pk, page, used, clip, False)
    image = {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{png}"}}
    what = f"the panel \"{panel}\" of {fig}" if panel else fig
    ask = (f"This is {what} of page {page} of the paper {pk.paper_list['file'][:-4]} ({pk.paper_list['ledger_id']}). "
           "Give two labelled ticks of each axis and the position of every data marker of the series this protocol "
           'keeps, as one JSON object: {"figure", "x_axis": [[x, tick value], [x, tick value]], "y_axis": [[y, tick '
           'value], [y, tick value]], "log_x", "log_y", "points": [{"series": <as the legend names it>, "at": [x, y]}]}. '
           "Positions are 0 to 1000 of the image width (x) and height (y), from the top left. Give only markers you "
           "can see, each at the place where it is drawn. Never fill in an even spacing, a trend or a series you "
           'cannot see; a marker you cannot place is left out, and with no visible markers "points" is [].')
    text, _ = model.ask([{"role": "system", "content": FIGURE_SYSTEM},
                         {"role": "user", "content": [image, {"type": "text", "text": ask}]}])
    cal = _json_object(text)
    if not cal or not cal.get("points"):
        _keep_figure_answer(pk, page, fig, f"no axes or markers in the answer{' (' + panel + ')' if panel else ''}", text)
        return {}, "no axes or markers in the answer"
    px = lambda v: v * w / 1000  # noqa: E731
    py = lambda v: v * h / 1000  # noqa: E731
    try:
        xa = [[px(_tick_position(p, 0)), float(v)] for p, v in cal["x_axis"]]
        ya = [[py(_tick_position(p, 1)), float(v)] for p, v in cal["y_axis"]]
        series = {}
        for pt in cal["points"]:
            name = str(pt.get("series", "series"))
            name = f"{panel}: {name}" if panel else name
            for a in _points(pt["at"]):
                series.setdefault(name, []).append([px(float(a[0])), py(float(a[1]))])
        read = {s: fg.digitise(page, used, clip, xa, ya, pts, bool(cal.get("log_x")), bool(cal.get("log_y")),
                               figure=fig) for s, pts in series.items()}
    except (KeyError, TypeError, ValueError, IndexError) as e:
        _keep_figure_answer(pk, page, fig, f"axes or markers not usable: {e}", text)
        return {}, f"axes or markers not usable: {e}"
    return read, ""


def _read_figure(model: Model, page_base: list[dict], pk: pj.Packet, page: int, rec: dict,
                 zoom: float = 4.0, split_panels: bool = False) -> tuple[list[dict], str]:
    """Rows of one figure: the model gives ticks, markers and the labels of each series; values come from digitise.
    With split_panels a figure of several plots is read one plot at a time, each closer up: asked for sixty markers in
    ten small panels at once, a model gave evenly spaced positions that no panel shows."""
    fig = str(rec.get("figure_to_read", "the figure"))
    plots = [("", rec.get("box"), zoom)]
    if split_panels:
        try:
            clip, used, png, _, _ = _figure_view(pk, page, rec.get("box") or [], zoom)
        except (ValueError, TypeError, pj.ProjectError) as e:
            return [], f"no usable box: {e}"
        pj.record_view(pk, page, used, clip, False)
        panels = _panels(model, png, fig)
        if len(panels) > 1:
            plots = [(name, _page_box(clip, box), zoom * 1.5) for name, box in panels]
    read, why = {}, []
    for panel, box, z in plots:
        got, note = _read_plot(model, pk, page, fig, box, z, panel)
        read.update(got)
        if note:
            why.append(note)
    if not read:
        return [], "; ".join(dict.fromkeys(why)) or "no axes or markers in the answer"
    # The labels of each series, asked once, in the page's own conversation so the protocol and the page are known.
    listing = "\n".join(f"- {s}: {len(v)} markers" for s, v in read.items())
    ask = (f"The program read these series off {fig}:\n{listing}\n\nFor each series write one JSON object on its own "
           'line with the fields of a row except value, value_printed, uncertainty fields, location, row and figure, '
           'and two more: "series" (the name above) and "value_axis" ("y" when the property is on the y axis, "x" '
           'when it is on the x axis), and "other_axis" (what the other axis is, with its unit, e.g. "T / K"). '
           f'`quote` is the start of the figure caption copied from the text layer. Then {END}.')
    # Text only: the page image is already in this conversation, and the server takes one image per request.
    text, _ = model.ask([*page_base, {"role": "user", "content": ask}])
    labels = {str(t.get("series")): t for t in parse_reply(text)[0] if isinstance(t, dict)}
    rows = []
    for s, points in read.items():
        t = labels.get(s)
        if t is None:
            continue
        axis = "x" if t.get("value_axis") == "x" else "y"
        other = str(t.get("other_axis", "")).strip()
        for n, p in enumerate(points, 1):
            row = {k: v for k, v in t.items() if k not in ("series", "value_axis", "other_axis")}
            f = dict(p[f"figure_for_{axis}"])
            if other:
                f["at"] = f"{other} = {p['y' if axis == 'x' else 'x']}"
            row.update(value=p[axis], value_printed="", uncertainty="not stated", uncertainty_printed="",
                       uncertainty_meaning="not stated", location=f"p.{page}, {fig}, {s}, marker {n}", figure=f,
                       image_checked=f"p.{page}")
            rows.append(row)
    return rows, f"{len(rows)} values from {len(read)} series"


NOT_A_VALUE = {"", "not printed", "not stated", "not given", "n/a", "na", "none", "-", "\u2013", "\u2014", "..."}


def _split_non_values(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Reader rows kept and set aside: a row whose value is a blank, a word for a blank, or the name of the material or
    phase it belongs to is no value. A word the rules allow as a value ("zero", "two runs") stays.
    Scout notes carry only value_printed and are never set aside here."""
    keep, out = [], []
    for r in rows:
        if "value" not in r:
            keep.append(r)
            continue
        v = str(r.get("value", "")).strip()
        names = {str(x).strip().lower() for x in [*(r.get("phases") or []), r.get("material", "")] if x}
        # A single letter is a footnote mark standing in an empty cell.
        blank = (v.lower() in NOT_A_VALUE or v.lower() in names or re.fullmatch(r"[A-Za-z]", v)
                 or str(r.get("quantity", "")).strip().lower() in {"material", "phase", "sample"})
        (out if blank else keep).append(r)
    return keep, out


CAPTION = re.compile(r"(?m)^\s*(?:Figure|FIGURE|Fig\.)\s*(\d+)\s*[.:]")


def _captions(text: str) -> list[str]:
    return list(dict.fromkeys(CAPTION.findall(text)))


def _figure_number(name) -> str:
    m = re.search(r"\d+", str(name or ""))
    return m.group(0) if m else ""


def _figure_record(model: Model, base: list[dict], n: str, page: int, max_parts: int) -> list[dict]:
    ask = (f"The text layer of this page prints the caption of Figure {n}, and you wrote no figure record for it. Write "
           f"its figure record now, one JSON object as described under Figures. If it shows no value of a property this "
           f"protocol keeps (a micrograph, a structure drawing, a spectrum, a sketch), write the record with \"data\": "
           f"\"none\". Then {END}.")
    got, _, _ = _read_page(model, [*base, {"role": "user", "content": ask}], max_parts)
    return [r for r in got if _is_figure(r) and _figure_number(r.get("figure_to_read")) == n]


def _place(r: dict) -> tuple[str, str] | None:
    """Page, table and line of a table row, whatever words the model used around them."""
    loc = str(r.get("location", ""))
    page = re.search(r"p\.\s*(\d+)", loc)
    table = re.search(r"Table\s+([\w.]+?)(?=[,;\s(]|$)", loc)
    # A line is named by its number or by its label (a composition, a sample name), up to the next comma.
    line = re.search(r"\b(?:line|row)\s+([^,;(]+?)\s*(?=[,;(]|$)", loc)
    if not (page and table and line):
        return None
    # The column counts too: an end member's mixing enthalpy prints 0 in two columns of one line, two entries.
    column = re.search(r"\bcolumn\s+(.+)$", loc)
    column = re.sub(r"[^a-z0-9]", "", column.group(1).lower()) if column else ""
    return f"{page.group(1)}|{table.group(1)}|{line.group(1)}|{column}", str(r.get("value", "")).replace(" ", "")


def _on_page(tables: list[dict], page_text: str) -> list[dict]:
    """The tables the page itself prints. A model that has the whole paper's text in view lists the paper's tables
    on every page and then writes their rows from that text; a table whose label is not in this page's text layer is
    not on this page. A page with no text layer (a scan) cannot be checked, so its list stands."""
    if not page_text.strip():
        return tables
    # The label starts a line where the table is printed ("Table I", "TABLE 2. Enthalpies ..."); running text that
    # refers to it ("are shown in Table I for") does not put the table on the page.
    return [t for t in tables
            if re.search(r"(?im)^[ \t]*" + re.escape(str(t.get("table", "")).strip()) + r"(?!\w|\.\d)", page_text)]


def _drop_repeats(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """One row per place (page, table, line, column) and value, and the copies dropped. The column and check passes
    often rewrite a row the page already has; a copy that names its column differently stays, since losing a value is
    worse than keeping a copy."""
    seen, out, dropped = set(), [], []
    for r in rows:
        key = _place(r) or (re.sub(r"\s+", " ", str(r.get("location", ""))).strip().lower(),
                            _value(r).replace(" ", ""),
                            str(r.get("quantity", r.get("property", ""))).strip().lower())
        if key in seen:
            dropped.append(r)
        else:
            seen.add(key)
            out.append(r)
    return out, dropped


PRINTED_NUMBER = re.compile(r"\d[\d.,:]*(?:\s*(?:[-\u2013\u2014]|to|and)\s*\d[\d.,]*)?")


def _compact(s: str) -> str:
    """Text without blanks, hyphens and ligatures, so a quote matches the text layer across line breaks."""
    return re.sub(r"[\s\-\u00ad\u2010]", "", unicodedata.normalize("NFKC", s))


def _spot(r: dict, page: str) -> tuple[int, str] | None:
    """Where on the page (already compact) a text row's number is printed. None when that is not certain: the quote or
    the number in it is not found exactly once."""
    if re.search(r"(?i)\b(?:table|fig)", str(r.get("location", ""))):
        return None
    number = PRINTED_NUMBER.search(str(r.get("value_printed", "")))
    quote = _compact(str(r.get("quote", "")))
    if not number or not quote or page.count(quote) != 1:
        return None
    digits = _compact(number.group(0)).rstrip(".,:")
    at = [m.start() for m in re.finditer(rf"(?<![\d.]){re.escape(digits)}(?!\d|[.:]\d)", quote)]
    return (page.index(quote) + at[0], digits) if len(at) == 1 else None


def _same_material(a: dict, b: dict) -> bool:
    """Whether two rows name one phase, whatever sample code stands beside it. Nano and bulk of one phase are two."""
    def names(r):
        for p in r.get("phases") or [r.get("material", "")]:
            p = re.sub(r"\([^)]*\)", "", str(p)).lower()
            size = {w for w in ("nano", "bulk") if w in p}
            yield re.sub(r"\bnano\w*|\bbulk\b|[\s\-]", "", p), size
    return any(x and x == y and (s == t or not s or not t) for x, s in names(a) for y, t in names(b))


def _same_entry(a: dict, b: dict) -> bool:
    def plain(r, k):
        return re.sub(r"[\s^]", "", str(r.get(k, ""))).lower()
    conditions = [set(re.findall(r"\d+(?:\.\d+)?", str(r.get("conditions", "")))) for r in (a, b)]
    return (_same_material(a, b) and plain(a, "property_code") == plain(b, "property_code")
            and plain(a, "value_type") == plain(b, "value_type") and plain(a, "unit") == plain(b, "unit")
            and (not all(conditions) or bool(conditions[0] & conditions[1])))


def _drop_same_spot(rows: list[dict], page_text: str) -> tuple[list[dict], list[dict]]:
    """Text rows that give one printed number of the page twice for the same material, kept once. The free pass and the
    text pass name a place in their own words ("Sec. 3.4", "paragraph 4"), so the place is found on the page itself.
    One number given for two phases, or under two conditions, is two entries and stays."""
    page = _compact(page_text)
    out, dropped, held = [], [], {}
    for r in rows:
        spot = _spot(r, page)
        twin = next((i for i in held.get(spot, []) if _same_entry(out[i], r)), None) if spot else None
        if twin is None:
            if spot:
                held.setdefault(spot, []).append(len(out))
            out.append(r)
            continue

        def as_printed(x):
            return all(d in str(x.get("value_printed", "")) for d in re.findall(r"\d+(?:\.\d+)?", _value(x)))
        # A value turned into something else (50:50 written as 0.5) gives way to the copy that kept the digits.
        if as_printed(r) and not as_printed(out[twin]):
            out[twin], r = r, out[twin]
        dropped.append(r)
    return out, dropped


LIMIT_SIGNS = {"<": "<", "\u2264": "<=", "\u2266": "<=", "\u2a7d": "<=", "\u2272": "<=", "<=": "<=",
               ">": ">", "\u2265": ">=", "\u2267": ">=", "\u2a7e": ">=", "\u2273": ">=", ">=": ">="}
LIMIT_WORDS = [(r"(?:at least|(?:no|not) (?:less|lower|smaller) than)", ">="),
               (r"(?:at most|(?:no|not) (?:more|higher|larger|greater) than)", "<="),
               (r"(?:below|under|(?:less|lower|smaller|fewer) tha[nt])", "<"),
               (r"(?:above|over|exceed(?:s|ed|ing)?|(?:more|higher|larger|greater) than)", ">")]
SIGN = "|".join(re.escape(s) for s in sorted(LIMIT_SIGNS, key=len, reverse=True))
BARE_NUMBER = re.compile(r"[-\u2212]?\d+(?:\.\d+)?")
# What a text layer leaves of a sign it has no code for.
UNREADABLE = "[\x00-\x08\x0e-\x1f\ufffd\ue000-\uf8ff]"


def _number_pattern(value: str) -> str:
    return rf"([-\u2212\u2013]?)\s*{re.escape(value.lstrip('-' + chr(0x2212)))}(?![\d]|\.\d|\s*(?:to|[-\u2013])\s*\d)"


def _limit_sign(r: dict) -> tuple[str, bool] | None:
    """The limit printed before a row's number ("< 20", "at least 216") and whether that number is negative."""
    value = _value(r).strip()
    # A value written with its limit in it ("below 923", "\u2264 9") gets the one form the key uses.
    if m := re.fullmatch(rf"({SIGN})\s*({BARE_NUMBER.pattern})", value):
        return LIMIT_SIGNS[m.group(1)], m.group(2).startswith(("-", "\u2212"))
    for words, sign in LIMIT_WORDS:
        if m := re.fullmatch(rf"(?i){words}\s+({BARE_NUMBER.pattern})", value):
            return sign, m.group(1).startswith(("-", "\u2212"))
    if not BARE_NUMBER.fullmatch(value):
        return None
    number, printed, quote = _number_pattern(value), str(r.get("value_printed", "")), str(r.get("quote", ""))
    if m := re.match(rf"\s*({SIGN})\s*{number}", printed):
        return LIMIT_SIGNS[m.group(1)], bool(m.group(2))
    for words, sign in LIMIT_WORDS:
        if m := re.match(rf"(?i)\s*{words}\s+{number}", printed):
            return sign, bool(m.group(1))
    # Only the sign itself counts in a quote: words there ("forms below 12.2 mol.%") can belong to the quantity.
    found = re.findall(rf"(?<![\d.]){number}", quote)
    m = re.search(rf"({SIGN})\s*{number}", quote)
    if m and len(found) == 1 and not re.search(rf"\d\s*(?:{SIGN})\s*\w+\s*(?:{SIGN})\s*{number}", quote):
        return LIMIT_SIGNS[m.group(1)], bool(m.group(2))
    return None


def _keep_limits(rows: list[dict]) -> int:
    """Put a printed limit back on values written without it: "< 20" is not 20, and not -20. Returns how many."""
    n = 0
    for r in rows:
        got = _limit_sign(r)
        if got:
            sign, negative = got
            digits = BARE_NUMBER.search(_value(r)).group(0).lstrip("-\u2212")
            new = f"{sign}{'-' if negative else ''}{digits}"
            if new != _value(r).strip():
                r["value" if "value" in r else "value_printed"] = new
                n += 1
    return n


def _ask_signs(model: Model, base: list[dict], rows: list[dict]) -> dict:
    """Where the text layer holds an unreadable character before a number, ask what the page image prints there. Only a
    limit is written into the value. A minus the reader did not write is reported, never set."""
    unsure = []
    for r in rows:
        value = _value(r).strip()
        if re.fullmatch(r"\d+(?:\.\d+)?", value):
            for s in (str(r.get("value_printed", "")), str(r.get("quote", ""))):
                if m := re.search(rf"{UNREADABLE}\s*{re.escape(value)}(?![\d]|\.\d)", s):
                    # The quote shows the model where to look; the character itself is shown as [?].
                    words = str(r.get("quote", "")) or s
                    unsure.append((r, re.sub(rf"{UNREADABLE}(?=\s*{re.escape(value)}(?![\d]|\.\d))", "[?]", words), value))
                    break
    if not unsure:
        return {}
    listing = "\n".join(f"{n}: number {v} in: {re.sub(UNREADABLE, ' ', q)}" for n, (_, q, v) in enumerate(unsure, 1))
    ask = ("The text layer of this page holds an unreadable character, shown as [?], right before these numbers:\n\n"
           f"{listing}\n\nFind each one on the page image and read the character printed there. Write one JSON object "
           'per line, {"n": 1, "sign": "<"}, where sign is the character as printed: <, \u2264, >, \u2265, \u2212, ~, '
           f'\u00b1, or "none" when nothing is printed there. Then {END}.')
    text, _ = model.ask([*base, {"role": "user", "content": ask}])
    limits, minus = 0, []
    for a in parse_reply(text)[0]:
        n, sign = a.get("n"), str(a.get("sign", "")).strip()
        if not isinstance(n, int) or not 1 <= n <= len(unsure):
            continue
        r, _, value = unsure[n - 1]
        if sign in LIMIT_SIGNS:
            r["value" if "value" in r else "value_printed"] = LIMIT_SIGNS[sign] + value
            limits += 1
        elif sign in ("-", "\u2212", "\u2013"):
            minus.append(f"{r.get('location', '')}: {value}")
    return {"asked": len(unsure), "limits": limits, "minus_to_check": minus}


# Old math fonts (Mathematical Pi and its Universal and Advent copies) print operators from digit codes and carry no map
# back to the real character, so the text layer shows "20.043" for -0.043, "Å21" for Å^-1 and "6" for the plus-minus
# sign. Each code here was read off the page images of the review papers (Christensen, Lazzeri, McHale, Radha, Ricca).
_MATH_PI = {"1": "+", "2": "\u2212", "3": "\u00d7", "5": "=", "6": "\u00b1"}
SYMBOL_DIGITS = {"MathematicalPi-One": _MATH_PI, "Universal-GreekwithMathPi": _MATH_PI, "AdvMPi-One": _MATH_PI,
                 "AdvEls-ent5": {"1": "\u00b0"}, "AdvEls-ent8": {"7": "\u00b1"}}
# Advent subset fonts are named by a hash and hold real digits in some papers (Piskorz 2011), so only a "2" set apart
# from a number in the text font is read as a minus (Ricca's Table 1).
ADVENT_SUBSET = re.compile(r"AdvP[0-9A-F]{4,}$")


def _font_signs(pdf: Path, page: int) -> tuple[dict[str, str], set[str]]:
    """Words of the text layer that hold a symbol font's digit, each with what the page prints, and the words that
    stand for themselves (a real "20.043" elsewhere on the page is left alone)."""
    found: dict[str, str] = {}
    plain: set[str] = set()
    with pymupdf.open(pdf) as doc:
        if not 1 <= page <= doc.page_count:
            return found, plain
        blocks = doc[page - 1].get_text("rawdict")["blocks"]
    for b in blocks:
        for line in b.get("lines", []):
            chars = [(c["c"], s["font"].split("+")[-1]) for s in line["spans"] for c in s["chars"]]
            true = []
            for i, (c, font) in enumerate(chars):
                t = SYMBOL_DIGITS.get(font, {}).get(c, c)
                if t == c == "2" and ADVENT_SUBSET.search(font) and i + 1 < len(chars) and chars[i + 1][1] != font \
                        and (chars[i + 1][0].isdigit() or chars[i + 1][0] == "."):
                    t = "\u2212"
                true.append(t)
            for raw, printed in zip("".join(c for c, _ in chars).split(), "".join(true).split(), strict=True):
                if raw == printed:
                    plain.add(raw)
                elif found.setdefault(raw, printed) != printed:
                    found[raw] = ""  # the same word stands for two things on this page
    return found, plain


def _true_signs(rows: list[dict], found: dict[str, str], plain: set[str]) -> list[str]:
    """Put back the sign a symbol font hides in a value copied from the text layer, from the font itself."""
    by_number = {}
    for raw, printed in found.items():
        if m := re.fullmatch(r"([\u2212+])(\d[\d.,]*)", printed):
            by_number.setdefault(m.group(2), []).append(raw)
    fixed = []
    for r in rows:
        value, quote = _value(r).strip(), str(r.get("quote", ""))
        raw = value if value in found else None
        if raw is None:
            # the reader dropped the digit that stands for the sign: "0.043" from "20.043"
            hits = [w for w in by_number.get(value, []) if w in quote]
            raw = hits[0] if len(hits) == 1 else None
        if raw is None or raw in plain or raw not in quote:
            continue
        m = re.fullmatch(r"([\u2212+]?)(\d[\d.,]*)(?:\u00b1(\d[\d.,]*))?", found[raw])
        if not m:
            continue
        sign, number, spread = m.groups()
        r["value"] = {"\u2212": "-", "+": "+"}.get(sign, "") + number
        if str(r.get("value_printed", "")).strip() in (raw, value, ""):
            r["value_printed"] = sign + number
        if spread:
            r["uncertainty"] = f"+/- {spread}"
            r["uncertainty_printed"] = "\u00b1" + spread
        fixed.append(f"{r.get('location', '')}: {raw} -> {found[raw]}")
    return fixed


def _set_written_signs(pk: pj.Packet, first_line: int, page: int) -> list[str]:
    """The same for the rows of this page once written, so a corrected row cannot bring the hidden digit back."""
    found, plain = _font_signs(pk.pdf, page)
    if not found:
        return []
    lines = [x for x in pk.output.read_text(encoding="utf-8").splitlines() if x.strip()]
    replace, fixed = [], []
    for n in range(first_line, len(lines) + 1):
        r = json.loads(lines[n - 1])
        if got := _true_signs([r], found, plain):
            replace.append({"line": n, "row": r})
            fixed += got
    if replace:
        pj.fix_lines(pk, replace, [])
    return fixed


def _keep_written_limits(pk: pj.Packet, first_line: int) -> int:
    """The same for rows already written: a corrected row can come back without its sign."""
    lines = [x for x in pk.output.read_text(encoding="utf-8").splitlines() if x.strip()]
    replace = []
    for n in range(first_line, len(lines) + 1):
        r = json.loads(lines[n - 1])
        if _keep_limits([r]):
            replace.append({"line": n, "row": r})
    if replace:
        pj.fix_lines(pk, replace, [])
    return len(replace)


def _new_values(have: list[dict], more: list[dict]) -> list[dict]:
    """Rows of `more` whose value the rows in `have` do not already hold as often, counted per table and value."""
    def key(r):
        table = re.search(r"Table\s+[\w.]+?(?=[,;\s]|$)", str(r.get("location", "")))
        return (table.group(0) if table else "", _value(r).replace(" ", ""))
    left = {}
    for r in have:
        left[key(r)] = left.get(key(r), 0) + 1
    out = []
    for r in more:
        k = key(r)
        if left.get(k, 0) > 0:
            left[k] -= 1
        else:
            out.append(r)
    return out


def _value(r: dict) -> str:
    """A reader's row holds `value`; a scout's note holds the value as printed."""
    return str(r.get("value", r.get("value_printed", "")))


def _is_misprint(r: dict) -> bool:
    return "what" in r and "quantity" not in r and "value" not in r


def _is_page_note(r: dict) -> bool:
    return "page_note" in r


def _is_figure(r: dict) -> bool:
    return "figure_to_read" in r


def _page_errors(pk: pj.Packet, first_line: int) -> dict[int, str]:
    out = {}
    for line in pj.check(pk)["error_lines"]:
        m = ERROR_LINE.match(line)
        if m and int(m.group(1)) >= first_line:
            out[int(m.group(1))] = m.group(2)
    return out


def _fix_page(model: Model, pk: pj.Packet, base: list[dict], first_line: int, rounds: int) -> int:
    """Ask for corrected rows until the checker passes this page's rows or the rounds run out. Returns what is left."""
    errors = _page_errors(pk, first_line)
    for _ in range(rounds):
        if not errors:
            break
        lines = [x for x in pk.output.read_text(encoding="utf-8").splitlines() if x.strip()]
        listing = "\n".join(f"line {n}: {why}\n{lines[n - 1]}" for n, why in sorted(errors.items()))
        ask = (f"The checker refused these rows of this page:\n\n{listing}\n\nLook at the page image again and answer "
               f"with each corrected row, whole, one JSON object per line, keeping its `row` number. Then {END}.")
        text, _ = model.ask([*base, {"role": "user", "content": ask}])
        fixed = {r.get("row"): r for r in parse_reply(text)[0]}
        replace = [{"line": n, "row": fixed[n]} for n in errors if n in fixed]
        if not replace:
            break
        pj.fix_lines(pk, replace, [])
        errors = _page_errors(pk, first_line)
    return len(errors)


def _other_pages_text(pdf: Path, page: int) -> str:
    with pymupdf.open(pdf) as doc:
        return "".join(doc[i].get_text() for i in range(doc.page_count) if i != page - 1)


def _move_off_page(pk: pj.Packet, first_line: int, page: int) -> int:
    """Rows of this page that came from another page go to off_page.jsonl; that page is read in its own turn. A row
    moves only when, after the fix rounds, the checker still cannot find its printed digits on this page and they
    are printed on another page: a text layer can lose digits the image shows, and such a row stays."""
    # The checker joins a row's errors with "; ", so the message can stand anywhere in the line.
    off = re.compile(rf"(?:^|; )value_printed number (\S+) is not printed on p\.{page}\b")
    errors = {n: m.group(1) for n, why in _page_errors(pk, first_line).items() if (m := off.search(why))}
    if not errors:
        return 0
    elsewhere = re.sub(r"\s+", "", _other_pages_text(pk.pdf, page))
    moved = {n for n, digits in errors.items() if digits in elsewhere}
    if not moved:
        return 0
    lines = [x for x in pk.output.read_text(encoding="utf-8").splitlines() if x.strip()]
    with (pk.folder / "off_page.jsonl").open("a", encoding="utf-8") as f:
        for n in sorted(moved):
            f.write(json.dumps({**json.loads(lines[n - 1]), "page_seen": page,
                                "why": f"digits {errors[n]} are printed on another page, not on p.{page}"},
                               ensure_ascii=False) + "\n")
    pj.fix_lines(pk, [], sorted(moved))
    return len(moved)


# Two readings by the same model are made to differ: reader B sees the page at another zoom, reads the tables
# before the free pass, and samples (with a fixed seed, so a reading can be repeated). Independent errors come mostly
# from training the two readers' adapters on separate halves of the papers (local/training/build_training.py --half).
VARIANTS = {"A": {"zoom": 2.0, "tables_first": False, "temperature": 0.0, "seed": None},
            "B": {"zoom": 2.5, "tables_first": True, "temperature": 0.3, "seed": 7}}


def read_job(folder: Path, model: Model, zoom: float | None = None, fix_rounds: int = 2, max_parts: int = 30,
             whole_text: bool = True, complete: bool = True, by_column: bool = True,
             read_figures: str = "easy", variant: str | None = None, text_every_page: bool = False,
             figures_from_captions: bool = False, split_panels: bool = False) -> dict:
    """Read every page of a job that has not been read yet. Safe to run again after a job was cut off. The variant
    follows the job's reader (B for reader B, A otherwise) unless given."""
    pk = open_job(folder)
    # A zip or a copy can drop the empty output/ a job is made with; writing the first page then fails after the
    # page is read (the oxide pilot on Sol lost all 30 readings this way).
    (pk.folder / "output").mkdir(exist_ok=True)
    variant = variant or ("B" if pk.meta.get("reader") == "B" else "A")
    if variant not in VARIANTS:
        raise pj.ProjectError(f"variant is one of {', '.join(VARIANTS)}")
    how = VARIANTS[variant]
    zoom = zoom or how["zoom"]
    if model.temperature == 0.0 and model.seed is None:
        model.temperature, model.seed = how["temperature"], how["seed"]
    log_path = pk.folder / "local_reader.json"
    log = json.loads(log_path.read_text(encoding="utf-8")) if log_path.exists() else \
        {"model": model.name, "variant": variant, "pages": {}}
    if log["model"] != model.name:
        raise pj.ProjectError(f"this job was started with {log['model']}; one reading is one model")
    if log.setdefault("variant", "A") != variant:
        raise pj.ProjectError(f"this job was started as variant {log['variant']}; one reading is one variant")
    with pymupdf.open(pk.pdf) as doc:
        pages = doc.page_count
    system = {"role": "system", "content": _system(pk, pages, whole_text)}
    for page in range(1, pages + 1):
        if str(page) in log["pages"]:
            continue
        start = time.time()
        base = [system, _page_message(pk, page, pages, zoom)]
        refused = []

        def attempt(step, default):
            # One refused request costs that step of the page, not the paper: what the other steps read is kept and
            # the server's reason is logged with the page.
            try:
                return step()
            except Refused as e:
                refused.append(str(e))
                return default

        if how["tables_first"]:
            tables = _on_page(attempt(lambda: _tables(model, base), []), pj.page_text(pk, page)) if by_column else []
            got = attempt(lambda: _read_tables(model, base, tables, max_parts, pk.folder, pj.page_text(pk, page)),
                          []) if tables else []
            free, bad, closed = attempt(lambda: _read_page(model, base, max_parts), ([], [], False))
            got += _new_values(got, free) if tables else free
        else:
            got, bad, closed = attempt(lambda: _read_page(model, base, max_parts), ([], [], False))
            tables = _on_page(attempt(lambda: _tables(model, base), []), pj.page_text(pk, page)) if by_column else []
            if tables:
                # Both passes count: the model's list of columns can be wrong, so the column pass only adds what the
                # free pass did not write. A value printed twice in a table stays twice.
                got += _new_values(got, attempt(lambda: _read_tables(model, base, tables, max_parts, pk.folder,
                                                                     pj.page_text(pk, page)), []))
        if tables or text_every_page:
            got += _new_values(got, attempt(lambda: _read_text(model, base, max_parts), []))
        extra = attempt(lambda: _complete_page(model, base, [r for r in got if not _is_figure(r)
                                                             and not _is_page_note(r)], max_parts),
                        []) if complete else []
        if figures_from_captions:
            named = {_figure_number(r.get("figure_to_read")) for r in got + extra if _is_figure(r)}
            for n in _captions(pj.page_text(pk, page)):
                if n not in named:
                    extra += attempt(lambda n=n: _figure_record(model, base, n, page, max_parts), [])
        figure_notes = {}
        for f in [r for r in got + extra if _is_figure(r)]:
            wanted = read_figures == "all" or (read_figures == "easy" and f.get("difficulty") == "easy")
            if wanted and f.get("data") == "measured":
                try:
                    frows, figure_notes[str(f.get("figure_to_read"))] = _read_figure(model, base, pk, page, f,
                                                                                      split_panels=split_panels)
                except (urllib.error.HTTPError, Refused) as e:
                    # The figure stays flagged for a reader agent; the rest of the paper goes on.
                    why = e.code if isinstance(e, urllib.error.HTTPError) else str(e)[:300]
                    frows, figure_notes[str(f.get("figure_to_read"))] = [], f"refused by the server: {why}"
                extra += frows
                f["read_here"] = bool(frows)
        # A record with neither a quantity nor a value, nor a misprint or figure, is not a row.
        notes = [r for r in got + extra if _is_page_note(r)]
        if notes:
            # The last note of the page stands: a check pass may write a fuller one.
            with (pk.folder / "page_notes.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps({**notes[-1], "page_seen": page}, ensure_ascii=False) + "\n")
        got = [r for r in got + extra if not _is_page_note(r)
               and (_is_figure(r) or _is_misprint(r) or "quantity" in r or "value" in r or "value_printed" in r)]
        figures = list({str(r.get("figure_to_read")): r for r in got if _is_figure(r)}.values())
        misprints = [r for r in got if _is_misprint(r) and not _is_figure(r)]
        rows, repeats = _drop_repeats([r for r in got if not _is_misprint(r) and not _is_figure(r)])
        rows, not_values = _split_non_values(rows)
        limits = _keep_limits(rows)
        signs = attempt(lambda: _ask_signs(model, base, rows), {})
        rows, same_spot = _drop_same_spot(rows, pj.page_text(pk, page))
        repeats += same_spot
        if not_values:
            with (pk.folder / "not_values.jsonl").open("a", encoding="utf-8") as f:
                f.writelines(json.dumps({**r, "page_seen": page}, ensure_ascii=False) + "\n" for r in not_values)
        if repeats:
            with (pk.folder / "repeats_dropped.jsonl").open("a", encoding="utf-8") as f:
                f.writelines(json.dumps({**r, "page_seen": page}, ensure_ascii=False) + "\n" for r in repeats)
        if figures:
            # Figures are sorted, not read, in this run: easy ones for a figure step, hard ones for a reader agent.
            with (pk.folder / "figures_to_read.jsonl").open("a", encoding="utf-8") as f:
                for r in figures:
                    f.write(json.dumps({**r, "page_seen": page}, ensure_ascii=False) + "\n")
        before = len(pj._jsonl(pk.output)) if pk.output.exists() else 0
        for n, r in enumerate(rows, before + 1):
            r["row"] = n
        if rows:
            pj.write_lines(pk, pk.output, rows, "append")
        if misprints:
            pj.write_lines(pk, pk.misprints, misprints, "append")
        left = attempt(lambda: _fix_page(model, pk, base, before + 1, fix_rounds), None) if rows else 0
        if left is None:
            left = len(_page_errors(pk, before + 1))
        font_signs = []
        if rows:
            limits += _keep_written_limits(pk, before + 1)
            font_signs = _set_written_signs(pk, before + 1, page)
        moved = _move_off_page(pk, before + 1, page) if rows else 0
        left -= moved
        log["pages"][str(page)] = {"rows": len(rows), "page_note": bool(notes), "tables": tables,
                                   "added_on_check": len(extra),
                                   "figures_read": figure_notes,
                                   "misprints": len(misprints),
                                   "figures": len(figures), "not_json": bad,
                                   "closed": closed, "errors_left": left, "off_page": moved, "refused": refused,
                                   "not_values": len(not_values),
                                   "limits_put_back": limits, "unreadable_signs": signs, "signs_from_font": font_signs,
                                   "repeats": len(repeats),
                                   "seconds": round(time.time() - start, 1)}
        log["usage"] = {k: log.get("usage", {}).get(k, 0) + v for k, v in model.usage.items()}
        model.usage = dict.fromkeys(model.usage, 0)
        log_path.write_text(json.dumps(log, indent=1), encoding="utf-8")
    result = pj.check(pk)
    return {"job": str(pk.folder), "model": model.name, "pages": pages,
            "rows": sum(p["rows"] for p in log["pages"].values()), "errors": result["errors"],
            "warnings": len(result["warnings"]), "pages_not_closed": [p for p, v in log["pages"].items()
                                                                       if not v["closed"]],
            "not_json_lines": sum(len(v["not_json"]) for v in log["pages"].values()), "usage": log.get("usage", {})}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m parallax.local_reader", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    job = sub.add_parser("job", help="build a job folder for one reading of one paper")
    job.add_argument("--project", required=True, type=Path, help="the extractor folder that lists the paper")
    job.add_argument("--paper", required=True)
    job.add_argument("--reader", required=True, choices=["A", "B", "S"])
    job.add_argument("--to", required=True, type=Path)
    job.add_argument("--profile", help="read with a prompt shipped with parallax, e.g. orchid_entries")
    job.add_argument("--rules", type=Path, help="a file of project rules, copied word for word to LOCAL_RULES.md")
    read = sub.add_parser("read", help="read a job folder with a model")
    read.add_argument("folder", type=Path)
    read.add_argument("--url", required=True, help="e.g. http://localhost:8000/v1")
    read.add_argument("--model", required=True)
    read.add_argument("--max-tokens", type=int, default=8000)
    read.add_argument("--zoom", type=float, help="page image zoom (default by variant: A 2.0, B 2.5)")
    read.add_argument("--variant", choices=sorted(VARIANTS), help="default: B for a reader B job, A otherwise")
    read.add_argument("--fix-rounds", type=int, default=2)
    read.add_argument("--no-whole-text", action="store_true",
                      help="leave the whole paper's text layer out of the system prompt, for a model with a short context")
    read.add_argument("--read-figures", choices=["none", "easy", "all"], default="easy",
                      help="which named figures the model reads itself (the rest stay flagged for a reader agent)")
    read.add_argument("--chat-template-kwargs", type=json.loads, default=None,
                      help='JSON passed to the chat template with every request, e.g. \'{"reasoning_effort": "medium"}\'')
    read.add_argument("--retry-template-kwargs", type=json.loads, default=None,
                      help="JSON to ask again with when an answer was all thinking and no text")
    read.add_argument("--temperature", type=float, help="sampling temperature (default by variant: A 0.0, B 0.3)")
    read.add_argument("--seed", type=int, help="sampling seed, needed with --temperature")
    read.add_argument("--text-every-page", action="store_true",
                      help="ask for the running text on its own on every page, not only on pages with a table")
    read.add_argument("--figures-from-captions", action="store_true",
                      help="ask for a figure record for every figure caption on a page the reading gave none for")
    read.add_argument("--split-panels", action="store_true",
                      help="read a figure of several plots one panel at a time, each at a higher zoom")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "job":
            print(make_job(pj.Extraction(args.project), args.paper, args.reader, args.to, args.profile, args.rules))
        else:
            if (args.temperature is None) != (args.seed is None):
                raise pj.ProjectError("--temperature and --seed go together")
            model = Model(args.url, args.model, args.max_tokens, args.temperature or 0.0, seed=args.seed,
                          template_kwargs=args.chat_template_kwargs, retry_kwargs=args.retry_template_kwargs)
            out = read_job(args.folder, model, args.zoom, args.fix_rounds,
                           whole_text=not args.no_whole_text, read_figures=args.read_figures, variant=args.variant,
                           text_every_page=args.text_every_page, figures_from_captions=args.figures_from_captions,
                           split_panels=args.split_panels)
            print(json.dumps(out, indent=1))
    except pj.ProjectError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
