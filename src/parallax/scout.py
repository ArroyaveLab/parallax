"""The scout: a third reader that lists every property of a material printed with a value.

The pair (readers A and B) extract what the prompt asks for. The scout is not given that prompt. It reads the whole
paper for any statement that gives a property of a material or phase together with a value, and writes each as one
candidate row. Candidates are then matched against the pair's rows by quote and number, or by page and numbers when
no quote can agree: a match is linked (covered) with its kind, the rest wait for the user's decision. Nothing here
discards a candidate.

A candidate row is one JSON object per line:

    paper, ledger_id, row, material, property, value_printed, location, quote, image_checked
    optional: unit, conditions, source, note, quote_unusable

The checker holds a candidate to the same standard as a pair row for what it can test: the quote is in the PDF text,
the digits of value_printed are in the quote (or on the page), the page exists.

A value read off a figure (Michael 2026-12-04: the scout reads plots too) has no printed digits: it carries `value`
and the `figure` field reader_digitise returns, with value_printed empty and the caption as its quote, and is checked
as a pair row's figure reading is.
"""
from __future__ import annotations

import json
import re
from difflib import SequenceMatcher
from pathlib import Path

from . import compare as cmp
from . import rows as checker
from .state import MatchKind

REQUIRED = ("paper", "ledger_id", "row", "material", "property", "value_printed", "location", "quote",
            "image_checked")
FIELDS = REQUIRED + ("unit", "conditions", "source", "note", "quote_unusable", "value", "figure")
# A figure reading is in the same unit as the pair's, so values within the two reading uncertainties are one point;
# the place on the other axis must agree to this fraction as well.
AT_NEAR = 0.03
# A sign printed as a word is a value too: a table of contributions marked "positive" or "negative" (oxide pilot, O967).
SIGN_WORDS = re.compile(r"\b(?:positive|negative)\b", re.I)


def candidate_id(paper: str, n: int) -> str:
    return f"{paper}-S{n}"


def is_figure(r: dict) -> bool:
    return isinstance(r, dict) and r.get("figure") not in (None, "")


def row_problems(r: dict, rec: dict, paper: dict) -> list[str]:
    """What is wrong with one candidate row; paper is rows.load of its PDF."""
    fig = is_figure(r)
    # A scan with no text for the value (F047) leaves the quote empty and says why in quote_unusable, as the readers do.
    out = [f"missing {k}" for k in REQUIRED if r.get(k) in (None, "") and not (fig and k == "value_printed")
           and not (k == "quote" and str(r.get("quote_unusable") or "").strip())]
    out += [f"unknown field {k}" for k in r if k not in FIELDS]
    if r.get("ledger_id") != rec["ledger_id"]:
        out.append(f"ledger_id should be {rec['ledger_id']}")
    pg = checker.page_of(r.get("location"))
    if pg is None:
        out.append("location must start with the PDF page, e.g. p.4")
    elif not 1 <= pg <= len(paper["pages"]):
        out.append(f"p.{pg} does not exist, the PDF has {len(paper['pages'])} pages")
    if fig:
        return out + figure_problems(r, paper)
    if is_figure_only(r):
        return out + figure_only_problems(r, paper)
    if r.get("value") not in (None, ""):
        out.append("value is only for a value read off a figure, with the figure field; a printed value goes in "
                   "value_printed")
    vp = str(r.get("value_printed", ""))
    words = {w.lower() for w in cmp.NUMBER_WORDS.findall(vp) + SIGN_WORDS.findall(vp)}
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


def is_figure_only(r: dict) -> bool:
    """A row saying a figure has nothing to read (a schematic, a micrograph), as the pair's rule 86 has it. It marks
    the figure as seen; it is not a value, so it never becomes a candidate."""
    return isinstance(r, dict) and " ".join(str(r.get("value_printed", "")).lower().split()) == "figure only"


def figure_only_problems(r: dict, paper: dict) -> list[str]:
    out = []
    if not re.search(rf"\b{checker.FIGURE_WORD}\s*\.?\s+(\d{{1,2}}|[IVX]{{1,5}})", str(r.get("location", "")), re.I):
        out.append("a figure only row names the figure in location (p.4, Fig. 2)")
    q = checker.squash(r.get("quote"))
    if r.get("quote_unusable"):
        if len(str(r["quote_unusable"]).strip()) < 30:
            out.append("quote_unusable needs the reason in words (what the text shows instead)")
    elif q and q not in paper["raw"] and not checker.anchored(q, paper["raw"]):
        out.append("quote not found in the PDF text; copy the figure caption from the page text")
    return out


def figure_problems(r: dict, paper: dict) -> list[str]:
    """A value read off a figure: the pair's figure checks (calibration redone, figure named in location), value_printed
    empty, and the caption quote found in the PDF text. value_type is the pair's field; the scout reads only data
    markers and measured curves, so it is checked as measured."""
    out = []
    if str(r.get("value_printed", "")).strip():
        out.append("a value read off a figure has value_printed empty; the number goes in value")
    out += checker.figure_problems({**r, "value_type": "measured"})
    q = checker.squash(r.get("quote"))
    if r.get("quote_unusable"):
        if len(str(r["quote_unusable"]).strip()) < 30:
            out.append("quote_unusable needs the reason in words (what the text shows instead)")
    elif q and q not in paper["raw"] and not checker.anchored(q, paper["raw"]):
        out.append("quote not found in the PDF text; copy the figure caption from the page text")
    return out


def shown_value(r: dict) -> str:
    """The value as the user sees it in the candidate list: printed, or read off a figure with its place."""
    if is_figure(r):
        f = r["figure"] if isinstance(r["figure"], dict) else {}
        u = f.get("reading_uncertainty")
        read = f"{r.get('value', '')}{f' +/- {u}' if u not in (None, '') else ''} {r.get('unit', '')}".strip()
        return f"{read} (read off {f.get('figure', 'a figure')}, at {f.get('at', '?')})"
    return f"{r.get('value_printed', '')} {r.get('unit', '')}".strip()


def _float(s) -> float | None:
    n = cmp.first_number(str(s or "").replace("−", "-"))
    try:
        return float(n) if n else None
    except ValueError:
        return None


def figure_covered(c: dict, r: dict) -> bool:
    """A pair row reads the same point of the same figure: same page and figure, place on the other axis alike, values
    within the two reading uncertainties."""
    fc, fr = c.get("figure"), r.get("figure")
    if not isinstance(fc, dict) or not isinstance(fr, dict):
        return False
    if checker.page_of(c.get("location")) != checker.page_of(r.get("location")):
        return False
    if cmp.figure_name(fc.get("figure", "")) != cmp.figure_name(fr.get("figure", "")):
        return False
    vc, vr = _float(c.get("value")), _float(r.get("value"))
    uc, ur = _float(fc.get("reading_uncertainty")) or 0.0, _float(fr.get("reading_uncertainty")) or 0.0
    if vc is None or vr is None or abs(vc - vr) > uc + ur:
        return False
    xc, xr = _float(fc.get("at")), _float(fr.get("at"))
    return xc is None or xr is None or abs(xc - xr) <= AT_NEAR * max(abs(xc), abs(xr)) + 1e-12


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


# Exponents are part of how a function is written, not values: "T^-1", "x 10^-5". A reader writes the coefficient
# 1.2457117E-05 where the scout writes "1.2457117 x 10^-5", so both come down to the mantissa. Without carets a
# reader writes "x 10-7", "x 108" and "T-1" (a minus with no space after T is an exponent, "T - 24.63" an operator).
EXPONENT = re.compile(r"\s*[x\u00d7*]\s*10\s*\^?\s*\(?\s*[-+\u2212]?\s*\d+\s*\)?"
                      r"|\^\s*\(?\s*[-+\u2212]?\s*\d+\s*\)?"
                      r"|(?<=T)[-\u2212]\d+(?![\d.])")
# A thousands group set off by a space, as tables print "369 519.198" and "67 034 516".
SPACED_THOUSANDS = re.compile(r"(?<![\d.])(\d{1,3})((?:[ \u2009\u202f]\d{3})+)(?!\d)")
# A digit glued to a letter is a formula or a label (TiB2, B4C, e2), not a value. A bound or "about" stays with its
# number: "~34", "<1" and ">64" are other values than 34, 1 and 64.
PRINTED_NUMBER = re.compile(r"([~<>\u2248\u2264\u2265]?)\s*(?<![A-Za-z\d.])(\d+(?:\.\d+)?)(?:[eE][-+]?\d+)?")
BOUND = str.maketrans({"\u2248": "~", "\u2264": "<", "\u2265": ">"})


def _key(mark: str, n: str) -> str:
    """One spelling per number: no exponent part, no trailing zeros, no leading zeros (11.0 is 11, 0.30 is 0.3)."""
    whole, _, frac = n.partition(".")
    whole, frac = whole.lstrip("0") or "0", frac.rstrip("0")
    return mark.translate(BOUND) + (f"{whole}.{frac}" if frac else whole)


def printed_numbers(s) -> list[set[str]]:
    """The numbers printed in s, without sign, in each way the spaces can be read: as separators ("921 934" is two
    temperatures) and as thousands groups ("52 656.13" is one number). Signs are left out because a function prints
    "- 2553.9505 T" with the minus as an operator where a reader writes the coefficient -2553.9505."""
    s = EXPONENT.sub(" ", str(s or "").replace("\u2212", "-").replace("\u2013", "-"))
    s = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", s)          # 1,826,798
    s = re.sub(r"(?<=\d),(?=\d)", ".", s)                      # a decimal comma, 2,5
    split = {_key(*m) for m in PRINTED_NUMBER.findall(s)}
    joined = {_key(*m) for m in PRINTED_NUMBER.findall(
        SPACED_THOUSANDS.sub(lambda m: m.group(1) + re.sub(r"\D", "", m.group(2)), s))}
    return [split] if joined == split else [split, joined]


def _row_readings(r: dict) -> list[set[str]]:
    """What a pair row holds as values, each way its value and value_printed can be read, with its uncertainty. The
    quote is left out, since a table-line quote prints its neighbours too."""
    unc = set().union(*printed_numbers(r.get("uncertainty_printed", "")))
    return [v | unc for k in ("value_printed", "value") for v in printed_numbers(r.get(k, ""))]


def _row_numbers(r: dict) -> set[str]:
    return set().union(*_row_readings(r))


def _context(text) -> set[str]:
    return set().union(*printed_numbers(text))


def context_contradicts(c: dict, r: dict) -> bool:
    """The candidate and the row each name the sample or the conditions with numbers, and share none of them: the
    921 C of the 95.1 at.% Mn alloy is not the 921 C of the 89.6 at.% Mn one. Either side silent is no contradiction."""
    mine = _context(f"{c.get('material', '')} ; {c.get('conditions', '')}")
    theirs = _context(f"{r.get('conditions', '')} ; {r.get('quantity', '')} ; "
                      f"{json.dumps(r.get('state') or {}, ensure_ascii=False)}")
    return bool(mine) and bool(theirs) and not mine & (theirs | _row_numbers(r))


def line_contradicts(want: set[str], have: set[str]) -> bool:
    """Two readings of one table line that disagree: they share two or more numbers, and each holds a number the
    other lacks ("29 | 37 | 34" against "29 | 37 | 35")."""
    return len(want & have) >= 2 and bool(want - have) and bool(have - want)


def numbers_on_page(c: dict, tagged: list[tuple[str, dict]]) -> list[str]:
    """The pair rows on the candidate's page that together hold every number of its value, when no row contradicts
    it. This is how a value is found whose quote cannot be matched: a table with no text layer, a garbled one, one row
    per table line against one per cell, or a whole Gibbs function against one row per coefficient. Never across
    pages, and never with a row whose sample or line says otherwise; an empty list leaves the candidate open."""
    page = checker.page_of(c.get("location"))
    variants = [v for v in printed_numbers(c.get("value_printed")) if v]
    if page is None or not variants:
        return []
    rows = [(tag, r, _row_readings(r)) for tag, r in tagged
            if checker.page_of(r.get("location")) == page and not is_figure(r)]
    pool = [(tag, r, readings, set().union(*readings)) for tag, r, readings in rows
            if not context_contradicts(c, r)]
    for want in variants:
        # Numbers gathered from several rows need every row that reads the same line to agree: one that reads it
        # otherwise, however its spaces are read, is a disagreement for the user. A row holding the whole value
        # needs no such check; the neighbouring segment of a Gibbs function shares coefficients and is no
        # disagreement.
        whole = any(want <= v for _, _, readings, _ in pool for v in readings)
        if not whole and any(all(line_contradicts(want, v) for v in readings) for _, _, readings in rows):
            continue
        if not want <= set().union(*(have for *_, have in pool)):
            continue
        # A table holds "~34" in many lines, and which of them is the candidate's cannot be told from numbers. Every
        # row holding one of its numbers is linked; those holding more of them, then those sharing most words with
        # the candidate (phase, reaction, column), come first. An order only: word overlap picked the wrong line of
        # P004 Table 4 when it was let choose.
        mine = _words(f"{c.get('material', '')} {c.get('property', '')} {c.get('conditions', '')}")
        held = [(-len(want & have), -len(mine & _words(_label(r))), i) for i, (_, r, _, have) in enumerate(pool)
                if want & have]
        return [f"{pool[i][0]}:{pool[i][1].get('row')}" for *_, i in sorted(held)]
    return []


def _words(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", str(s).lower().replace("(", " ").replace(")", " ")))


def _label(r: dict) -> str:
    return " ".join(str(r.get(k, "")) for k in ("location", "quantity", "conditions", "phases", "material"))


def match(candidates: list[dict], rows_a: list[dict], rows_b: list[dict]) -> list[dict]:
    """Each candidate with covered_by, the pair rows ("A:12", "B:9") it is linked to, and match_kind, how:

    - by_quote_and_number: a row prints the same value on the same page with a matching quote;
    - by_page_and_numbers: no quote agrees, but rows of that page hold every number of the value and none
      contradicts it (see numbers_on_page). A weaker link, so it says so;
    - by_figure_reading: a figure candidate and a row read the same point of the same figure.

    A candidate with no link stays open for the user. A link is shown with its kind and the user can undo it."""
    tagged = [("A", r) for r in rows_a] + [("B", r) for r in rows_b]
    out = []
    for c in candidates:
        if is_figure(c):
            covered = [f"{tag}:{r.get('row')}" for tag, r in tagged if figure_covered(c, r)]
            out.append({**c, "covered_by": covered, "match_kind": MatchKind.FIGURE.value if covered else ""})
            continue
        page = str(checker.page_of(c.get("location")) or "")
        num = value_number(c.get("value_printed"))
        covered = []
        for tag, r in tagged:
            if not num or str(checker.page_of(r.get("location")) or "") != page:
                continue
            if not quotes_agree(c.get("quote", ""), r.get("quote", ""), num):
                continue
            # value_printed and value apart: numbers_in drops spaces, so "close to 8" and "8" together read as 88.
            if num in cmp.numbers_in(str(r.get("value_printed", ""))) | cmp.numbers_in(str(r.get("value", ""))):
                covered.append(f"{tag}:{r.get('row')}")
        kind = MatchKind.QUOTE if covered else MatchKind.PAGE_NUMBERS
        if not covered:
            covered = numbers_on_page(c, tagged)
        out.append({**c, "covered_by": covered, "match_kind": kind.value if covered else ""})
    return out
