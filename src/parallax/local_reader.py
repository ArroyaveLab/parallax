"""A reader that is an open model behind an OpenAI-compatible endpoint (vLLM, llama.cpp server), not an agent.

The model cannot be trusted to drive tools over a whole paper, so this program does the bookkeeping a reader agent
does itself (which page is next, row numbers, writing, checking, asking for fixes) and leaves the model one job,
reading one page image and writing its rows.

It works on a job folder, which is a packet that carries its own PDF, so it can be copied to a cluster and back.

    python -m parallax.local_reader job  --project FOLDER --paper O001 --reader A --to JOBS/O001_A
    python -m parallax.local_reader read JOBS/O001_A --url http://localhost:8000/v1 --model NAME

A job touches no ledger. Its rows are a reading to score against settled rows, or to bring into a packet later.
Figures are viewed but not digitised (no reader_digitise here), so a paper with plotted data is not complete.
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
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from . import project as pj

END = "END OF PAGE"
ERROR_LINE = re.compile(r"^ERROR .*?:(\d+) (.*)$")
LOCAL_NOTE = """\
# How you work in this run

You are shown one page of the paper at a time, as an image, together with the text layer of that page. Where the
prompt below names files, tools or commands, ignore them. A program writes and checks your rows for you.
- Values are read from the page image. The text layer loses minus signs, plus-minus, subscripts and degree signs.
- Quotes are copied from the text layer of the page, exactly.
- You answer with rows only: one JSON object per line, as the prompt defines a row, no other text, no code fence.
  After the last row of the page write a line that says END OF PAGE. A page with nothing to extract gets that line
  alone.
- A misprint record (ledger_id, location, quote, what) is also one JSON object on its own line.
- The program numbers the rows. Leave `row` at 0.

There is no volume limit. A value is a value: every printed number gets its row, also in a table of hundreds of
lines. If your answer is cut off you are asked to go on from where it stopped.
"""


@dataclass
class Model:
    url: str
    name: str
    max_tokens: int = 8000
    temperature: float = 0.0
    timeout: int = 1800
    usage: dict = field(default_factory=lambda: {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0})

    def ask(self, messages: list[dict]) -> tuple[str, bool]:
        """The reply and whether it was cut off at max_tokens."""
        body = json.dumps({"model": self.name, "messages": messages, "max_tokens": self.max_tokens,
                           "temperature": self.temperature}).encode()
        headers = {"Content-Type": "application/json"}
        if key := os.environ.get("PARALLAX_MODEL_KEY"):
            headers["Authorization"] = f"Bearer {key}"
        req = urllib.request.Request(self.url.rstrip("/") + "/chat/completions", body, headers)
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    out = json.load(resp)
                break
            except urllib.error.HTTPError:
                raise  # the server answered and refused; asking again changes nothing
            except (urllib.error.URLError, TimeoutError):
                if attempt == 2:
                    raise
                time.sleep(10 * (attempt + 1))
        self.usage["calls"] += 1
        for k in ("prompt_tokens", "completion_tokens"):
            self.usage[k] += (out.get("usage") or {}).get(k) or 0
        choice = out["choices"][0]
        return choice["message"]["content"] or "", choice.get("finish_reason") == "length"


def make_job(ex: pj.Extraction, paper: str, reader: str, dest: Path) -> Path:
    """A job folder for one reading of one paper, with the prompt as it is now and a copy of the PDF."""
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
        for name in ("PROMPT.md", "example_rows.jsonl"):
            if (ex.prompt_dir / name).exists():
                shutil.copy2(ex.prompt_dir / name, dest / name)
    # No "pdf" entry, so the packet reads the copy in papers/ wherever the folder is moved.
    pj.Packet(dest, {"paper": paper, "reader": reader, "prompt_version": ex.prompt_version(),
                     "sha256": rec.get("sha256", ""), "finished": None, "views_recorded": True}).save_meta()
    return dest


def open_job(folder: Path) -> pj.Packet:
    folder = Path(folder)
    if not (folder / "meta.json").exists():
        raise pj.ProjectError(f"{folder} is not a job folder")
    return pj.Packet(folder, json.loads((folder / "meta.json").read_text(encoding="utf-8")))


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
            r = json.loads(line)
        except json.JSONDecodeError:
            bad.append(line)
            continue
        if isinstance(r, dict):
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
    if examples.exists():
        parts.append("# Example rows\n\n" + examples.read_text(encoding="utf-8"))
    if whole_text:
        # One page alone hides what a table's columns, a sample name or a method mean; the rest of the paper says.
        text = "\n".join(f"--- p.{p} ---\n{pj.page_text(pk, p)}" for p in range(1, pages + 1))
        parts.append("# Text layer of the whole paper, for context only\n\nNever take a value from it.\n\n" + text)
    return "\n\n".join(parts)


def _page_message(pk: pj.Packet, page: int, pages: int, zoom: float) -> dict:
    png, _ = pj.page_png(pk, page, zoom)
    pj.record_view(pk, page, zoom, None, False)
    words = (f"Page {page} of {pages} (p.{page}). Its text layer, for copying quotes:\n\n{pj.page_text(pk, page)}\n\n"
             f"Write the rows of every value on this page, then {END}.")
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


def _is_misprint(r: dict) -> bool:
    return "what" in r and "quantity" not in r and "value" not in r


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


def read_job(folder: Path, model: Model, zoom: float = 2.0, fix_rounds: int = 2, max_parts: int = 30,
             whole_text: bool = True) -> dict:
    """Read every page of a job that has not been read yet. Safe to run again after a job was cut off."""
    pk = open_job(folder)
    log_path = pk.folder / "local_reader.json"
    log = json.loads(log_path.read_text(encoding="utf-8")) if log_path.exists() else {"model": model.name, "pages": {}}
    if log["model"] != model.name:
        raise pj.ProjectError(f"this job was started with {log['model']}; one reading is one model")
    with pymupdf.open(pk.pdf) as doc:
        pages = doc.page_count
    system = {"role": "system", "content": _system(pk, pages, whole_text)}
    for page in range(1, pages + 1):
        if str(page) in log["pages"]:
            continue
        start = time.time()
        base = [system, _page_message(pk, page, pages, zoom)]
        got, bad, closed = _read_page(model, base, max_parts)
        misprints = [r for r in got if _is_misprint(r)]
        rows = [r for r in got if not _is_misprint(r)]
        before = len(pj._jsonl(pk.output)) if pk.output.exists() else 0
        for n, r in enumerate(rows, before + 1):
            r["row"] = n
        if rows:
            pj.write_lines(pk, pk.output, rows, "append")
        if misprints:
            pj.write_lines(pk, pk.misprints, misprints, "append")
        left = _fix_page(model, pk, base, before + 1, fix_rounds) if rows else 0
        log["pages"][str(page)] = {"rows": len(rows), "misprints": len(misprints), "not_json": bad,
                                   "closed": closed, "errors_left": left, "seconds": round(time.time() - start, 1)}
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
    read = sub.add_parser("read", help="read a job folder with a model")
    read.add_argument("folder", type=Path)
    read.add_argument("--url", required=True, help="e.g. http://localhost:8000/v1")
    read.add_argument("--model", required=True)
    read.add_argument("--max-tokens", type=int, default=8000)
    read.add_argument("--zoom", type=float, default=2.0)
    read.add_argument("--fix-rounds", type=int, default=2)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "job":
            print(make_job(pj.Extraction(args.project), args.paper, args.reader, args.to))
        else:
            out = read_job(args.folder, Model(args.url, args.model, args.max_tokens), args.zoom, args.fix_rounds)
            print(json.dumps(out, indent=1))
    except pj.ProjectError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
