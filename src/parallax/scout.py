"""The scout: a third reader that lists every property of a material printed with a value.

The pair (readers A and B) extract what the prompt asks for. The scout is not given that prompt. It reads the whole
paper for any statement that gives a property of a material or phase together with a value, and writes each as one
candidate row. Candidates are then matched against the pair's rows by quote and number: a match is linked (covered),
the rest wait for the user's decision. Nothing here discards a candidate.

A candidate row is one JSON object per line:

    paper, ledger_id, row, material, property, value_printed, location, quote, image_checked
    optional: unit, conditions, source, note, quote_unusable

The checker holds a candidate to the same standard as a pair row for what it can test: the quote is in the PDF text,
the digits of value_printed are in the quote (or on the page), the page exists.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import compare as cmp
from . import rows as checker

REQUIRED = ("paper", "ledger_id", "row", "material", "property", "value_printed", "location", "quote",
            "image_checked")
FIELDS = REQUIRED + ("unit", "conditions", "source", "note", "quote_unusable")


def candidate_id(paper: str, n: int) -> str:
    return f"{paper}-S{n}"


def row_problems(r: dict, rec: dict, paper: dict) -> list[str]:
    """What is wrong with one candidate row; paper is rows.load of its PDF."""
    out = [f"missing {k}" for k in REQUIRED if r.get(k) in (None, "")]
    out += [f"unknown field {k}" for k in r if k not in FIELDS]
    if r.get("ledger_id") != rec["ledger_id"]:
        out.append(f"ledger_id should be {rec['ledger_id']}")
    pg = checker.page_of(r.get("location"))
    if pg is None:
        out.append("location must start with the PDF page, e.g. p.4")
    elif not 1 <= pg <= len(paper["pages"]):
        out.append(f"p.{pg} does not exist, the PDF has {len(paper['pages'])} pages")
    vp = str(r.get("value_printed", ""))
    if not re.search(r"\d", vp):
        out.append("value_printed holds no number; a scout candidate is a property with a printed value")
    q = checker.squash(r.get("quote"))
    if r.get("quote_unusable"):
        if len(str(r["quote_unusable"]).strip()) < 30:
            out.append("quote_unusable needs the reason in words (what the text shows instead)")
        return out
    if not q:
        return out
    where = q
    if q not in paper["raw"]:
        windows = checker.anchored(q, paper["raw"])
        if not windows:
            return out + ["quote not found in the PDF text; copy it from the page text, do not retype it"]
        where = next((w for w in windows if all(n in w for n in checker.numbers(vp))), windows[0])
    where = checker.DECIMAL_COLON.sub(r"\1.\2", where)
    out += [f"number {n} of value_printed is not in the quote" for n in checker.numbers(vp) if n not in where]
    return out


def check_file(path: Path, rec: dict, pdf: Path) -> dict:
    """The candidate file against its PDF: ERROR lines to fix, as the pair's checker gives them."""
    paper = checker.CACHE.get(pdf) or checker.load(pdf)
    checker.CACHE[pdf] = paper
    errors, total, want = [], 0, 1
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        total += 1
        try:
            r = json.loads(line)
        except json.JSONDecodeError as e:
            errors.append(f"ERROR {path.name}:{n} not JSON ({e})")
            continue
        problems = row_problems(r, rec, paper) if isinstance(r, dict) else ["not a JSON object"]
        if isinstance(r, dict) and r.get("row") != want:
            problems.append(f"row should be {want}")
        want += 1
        if problems:
            errors.append(f"ERROR {path.name}:{n} " + "; ".join(problems))
    return {"errors": len(errors), "warnings": [], "error_lines": errors[:200],
            "summary": f"{total} candidates, {len(errors)} with errors", "rows_file_exists": True}


def match(candidates: list[dict], rows_a: list[dict], rows_b: list[dict]) -> list[dict]:
    """Each candidate with covered_by: the pair rows ("A:12", "B:9") that print the same value on the same page with a
    matching quote. Quote and number must both agree, so a candidate is linked only to a row that says the same thing;
    anything else stays open."""
    out = []
    for c in candidates:
        page = str(checker.page_of(c.get("location")) or "")
        num = cmp.first_number(c.get("value_printed"))
        covered = []
        for tag, rows in (("A", rows_a), ("B", rows_b)):
            for r in rows:
                if str(checker.page_of(r.get("location")) or "") != page:
                    continue
                if cmp.quote_score(c.get("quote", ""), r.get("quote", "")) < cmp.QUOTE_MATCH:
                    continue
                printed = f"{r.get('value_printed', '')} {r.get('value', '')}"
                if num and num in cmp.numbers_in(printed):
                    covered.append(f"{tag}:{r.get('row')}")
        out.append({**c, "covered_by": covered})
    return out
