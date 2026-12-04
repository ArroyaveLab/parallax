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
from difflib import SequenceMatcher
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
    words = {w.lower() for w in cmp.NUMBER_WORDS.findall(vp)}
    if not re.search(r"\d", vp) and not words:
        out.append("value_printed holds no number; a scout candidate is a property with a printed value")
    # A value printed as a word ("zero magnetic moment") is a candidate as the pair's rule 24 has it; its word must
    # be in the quote as the digits must.
    out += [f"word {w} of value_printed is not in the quote" for w in sorted(words)
            if r.get("quote") and not r.get("quote_unusable") and w not in str(r["quote"]).lower()]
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


# The scout has no uncertainty field, so it prints "415 ± 5" in value_printed; the text layer often turns the ± into a
# replacement character.
UNCERTAINTY_MARK = re.compile(r"±|\+/-|\+-|�")


def value_number(value_printed: str) -> str:
    """The first number of a candidate's value, read before any uncertainty ("415 ± 5" is 415, not 4155)."""
    return cmp.first_number(UNCERTAINTY_MARK.split(str(value_printed or ""))[0])


def skeleton(quote: str) -> str:
    """A quote reduced to its words and numbers, so a table cell "415 ± 5" is found in the text-layer line
    "28.4 0.0 415 � 5 3.22 � 0.29", and "2:51" (a decimal point the text layer gives as a colon) reads as 2.51."""
    s = checker.DECIMAL_COLON.sub(r"\1.\2", cmp.norm_quote(quote))
    return " ".join(re.sub(r"[^a-z0-9.]+", " ", s).replace(". ", " ").split()).strip(".")


def shared_run(ta: list[str], tb: list[str], number: str) -> int:
    """The longest run of words two quotes share that holds the number."""
    best = 0
    for i in range(len(ta)):
        for j in range(len(tb)):
            k = 0
            while i + k < len(ta) and j + k < len(tb) and ta[i + k] == tb[j + k]:
                k += 1
            if k > best and number in ta[i:i + k]:
                best = k
    return best


def quotes_agree(a: str, b: str, number: str = "") -> bool:
    """One quote inside the other, word for word, or the two alike, or (given the number) three words in a row
    around it. The scout quotes whole text-layer lines where a reader quotes a cell or a clause, and the two may break
    a sentence at different lines, so a short quote counts once it holds two words or numbers."""
    sa, sb = skeleton(a), skeleton(b)
    if not sa or not sb:
        return False
    short, long_ = sorted((sa, sb), key=len)
    if len(short.split()) >= 2 and f" {short} " in f" {long_} ":
        return True
    # A reader quotes one table cell; it counts once it is a cell of the scout's line and holds the number, with at
    # most the minus sign before it, which the text layer may print as "2" (25.826 for -5.826).
    n = number.lstrip("-")
    signs = ("", "-", "2") if number.startswith("-") else ("",)
    if n and len(short.split()) == 1 and short in long_.split() and any(short == s + n for s in signs):
        return True
    if number and shared_run(sa.split(), sb.split(), number.lstrip("-")) >= 3:
        return True
    # Likeness only between quotes long enough to say something: "15 5" and "415 5" are alike and say different things.
    return len(short) >= 20 and SequenceMatcher(None, sa, sb, autojunk=False).ratio() >= cmp.QUOTE_MATCH


def match(candidates: list[dict], rows_a: list[dict], rows_b: list[dict]) -> list[dict]:
    """Each candidate with covered_by: the pair rows ("A:12", "B:9") that print the same value on the same page with a
    matching quote. Quote and number must both agree, so a candidate is linked only to a row that says the same thing;
    anything else stays open."""
    out = []
    for c in candidates:
        page = str(checker.page_of(c.get("location")) or "")
        num = value_number(c.get("value_printed"))
        covered = []
        for tag, rows in (("A", rows_a), ("B", rows_b)):
            for r in rows:
                if not num or str(checker.page_of(r.get("location")) or "") != page:
                    continue
                if not quotes_agree(c.get("quote", ""), r.get("quote", ""), num):
                    continue
                # value_printed and value apart: numbers_in drops spaces, so "close to 8" and "8" together read as 88.
                if num in cmp.numbers_in(str(r.get("value_printed", ""))) | cmp.numbers_in(str(r.get("value", ""))):
                    covered.append(f"{tag}:{r.get('row')}")
        out.append({**c, "covered_by": covered})
    return out
