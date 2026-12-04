"""Compare two readers' rows of one paper.

Values are matched on PDF page and the printed number, since readers label compounds differently. A matched pair is
`agreed` when the uncertainties also match and `unc_differs` when they do not; a number only one reader has is
`only_A` or `only_B`, unless the leftover rows of the two readers on a page quote the same text and one prints
the other's number (a qualifier, another dash), which is one `value_differs`. A matched pair whose compound labels
share no element is listed once more as `compound_differs`, unless both readers wrote the same label. Every line
that is not `agreed` is a disagreement to settle.

Ported from the comparison scripts of the first two-reader workflow (the "station" scripts, 2026-12-02); with
station=True the CSV files it writes are byte for byte theirs. The one departure (2026-12-02, after the first
parallax round): those scripts also flagged two identical labels that name no element (both empty, both "benzoic
acid"), 136 of its 281 compound items on 19 papers. A label only one reader gave is still a difference to settle.

A value read off a figure is never printed, so two readers' readings of one point differ in the last digits. Such
rows (those with a `figure` field) are paired apart: same page and figure, read at one place on the other axis (within
5 % of the figure's range there), the nearer value first when two series share that place; `agreed` when the two
values lie within the sum of their reading uncertainties, `value_differs` when not.
"""
from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

NUMBER = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
VALUE_COLUMNS = ["review", "pdf_page", "table", "compound_printed", "value_printed", "uncertainty_printed", "note"]
QUOTE_COLUMNS = [*VALUE_COLUMNS, "quote", "quantity", "figure", "figure_at", "reading_unc"]
COMPARE_COLUMNS = ["status", "pdf_page", "value", "compound_A", "compound_B", "unc_A", "unc_B"]
STATUSES = ("agreed", "unc_differs", "only_A", "only_B", "compound_differs", "value_differs")
QUOTE_MATCH = 0.85
FIGURE_NEAR = 0.05   # two readings of one point lie within this fraction of the figure's range on the other axis
PLACE_MATCH = 0.86   # ranks a shared place just above a bare quote match
NUMBER_WORDS = re.compile(r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|half|"
                          r"hundred|thousand|million)\b", re.I)
WORD = re.compile(r"[A-Za-z][A-Za-z-]*")


def first_number(s: str) -> str:
    s = (s or "").replace("+/-", "").replace("±", "").replace("+-", "")
    s = s.replace("−", "-").replace("–", "-").replace(" ", "")
    # "-1,826,798" is a thousands separator; a lone "2,5" is a decimal comma.
    s = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", s).replace(",", ".")
    m = NUMBER.search(s)
    return m.group().lstrip("+") if m else ""


def formula_tokens(s: str) -> set[str]:
    return set(re.findall(r"[A-Z][a-z]?", (s or "").translate(SUBSCRIPTS)))


def norm_quote(s: str) -> str:
    s = (s or "").translate(SUBSCRIPTS).replace("−", "-").replace("–", "-").replace("—", "-")
    return " ".join(s.lower().split())


def quote_score(a: str, b: str) -> float:
    """How alike two quotes are (0 to 1), 0 when either is empty. One inside the other counts as 1 when the shorter
    has 20 characters or more, since one reader may quote a clause where the other quotes the sentence."""
    a, b = norm_quote(a), norm_quote(b)
    if not a or not b:
        return 0.0
    short, long_ = sorted((a, b), key=len)
    if len(short) >= 20 and short in long_:
        return 1.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def same_place(a: dict, b: dict) -> bool:
    """Both readers name one place (location after the page: a table cell, a footnote, a section)."""
    pa, pb = norm_quote(a.get("table", "")), norm_quote(b.get("table", ""))
    return bool(pa) and pa == pb


def quote_says_words(s: str) -> bool:
    """A quote that is only the number ("32.6", "32.6 +/- 1.3", "4.184 J") tells two rows apart no better than the
    number itself, so it pairs nothing."""
    return bool(re.search(r"[A-Za-z]{2}", norm_quote(s)))


def numbers_in(s: str) -> set[str]:
    """Every number printed in s, with and without its sign, so "0.5" is found in "richer than x = 0.5"."""
    s = (s or "").replace("−", "-").replace("–", "-").replace(" ", "")
    s = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", s).replace(",", ".")
    found = {m.lstrip("+") for m in NUMBER.findall(s)}
    return found | {m.lstrip("-") for m in found}


def quote_pairs(a_rows: list[dict], b_rows: list[dict], need_number: bool = True) -> list[tuple[int, int]]:
    """Index pairs (into a_rows, into b_rows) of rows on one page whose quotes match, or that name one place. With
    need_number, the first number of one reader's value_printed must also be printed in the other's, so two values
    read from one long table-row quote are not taken for one value. Best score first, each row used once."""
    cands = []
    for i, a in enumerate(a_rows):
        for j, b in enumerate(b_rows):
            if a.get("pdf_page", "").strip() != b.get("pdf_page", "").strip():
                continue
            sc = quote_score(a.get("quote", ""), b.get("quote", ""))
            if sc < QUOTE_MATCH and same_place(a, b):
                sc = PLACE_MATCH   # "4.184" and "1 cal = 4.184 J" in one footnote, quotes too short to match
            if sc < QUOTE_MATCH:
                continue
            na, nb = first_number(a.get("value_printed")), first_number(b.get("value_printed"))
            shared = (na in numbers_in(b.get("value_printed")) or
                      nb in numbers_in(a.get("value_printed")))
            if need_number and not shared:
                continue
            cands.append((-sc, i, j))
    out, used_a, used_b = [], set(), set()
    for _, i, j in sorted(cands):
        if i not in used_a and j not in used_b:
            out.append((i, j))
            used_a.add(i)
            used_b.add(j)
    return sorted(out)


def value_rows(jsonl: Path, paper: str, note: str = "row") -> list[dict]:
    """A reader's JSONL rows as value rows: page from location, value and uncertainty split apart. note labels each
    row's number in the note column ("row 12")."""
    records = [json.loads(line) for line in Path(jsonl).open(encoding="utf-8") if line.strip()]
    return value_rows_from(records, paper, note)


def value_rows_from(records: list[dict], paper: str, note: str = "row") -> list[dict]:
    rows = []
    for r in records:
        m = re.match(r"\s*p\.?\s*(\d+)", r.get("location", ""))
        phases = r.get("phases")
        # A reader that keeps "-105.26 ± 2.48" in one cell would otherwise read as -105.262.
        printed = str(r.get("value_printed") or r.get("value", ""))
        parts = re.split(r"±|\+/-|\+-", printed, maxsplit=1)
        fig = r.get("figure") if isinstance(r.get("figure"), dict) else {}
        rows.append({
            "figure": figure_name(fig.get("figure", "")) if fig else "",
            "figure_at": str(fig.get("at", "")) if fig else "",
            "reading_unc": str(fig.get("reading_uncertainty", "")) if fig else "",
            "review": paper,
            "pdf_page": m.group(1) if m else "",
            "table": r.get("location", ""),
            "compound_printed": "; ".join(phases) if isinstance(phases, list) else str(phases or ""),
            "value_printed": parts[0],
            "uncertainty_printed": r.get("uncertainty_printed") or (parts[1].strip() if len(parts) > 1 else ""),
            "note": f"{note} {r.get('row')}",
            "quote": r.get("quote", ""),
            "quantity": r.get("quantity", ""),
        })
    return rows


def figure_name(s: str) -> str:
    return re.sub(r"\s+|\.", "", str(s).lower()).replace("figure", "fig")


def _num(s: str) -> float | None:
    n = first_number(s)
    try:
        return float(n) if n else None
    except ValueError:
        return None


def pair_figures(fa: list[dict], fb: list[dict]) -> tuple[list[tuple[dict, dict]], list[dict], list[dict]]:
    """Pair the figure readings of two readers: one page and figure, one place on the other axis (the first number
    of figure_at, against the figure's range), then the nearer value. Without a place, the nearer value within the
    same fraction of the range pairs. Returns the pairs and the leftovers."""
    cands = []
    for key in {(r.get("pdf_page", ""), r.get("figure", "")) for r in fa + fb}:
        ra = [r for r in fa if (r.get("pdf_page", ""), r.get("figure", "")) == key]
        rb = [r for r in fb if (r.get("pdf_page", ""), r.get("figure", "")) == key]
        xs = [x for x in (_num(r.get("figure_at", "")) for r in ra + rb) if x is not None]
        vs = [v for v in (_num(r.get("value_printed", "")) for r in ra + rb) if v is not None]
        rx = (max(xs) - min(xs)) if len(xs) > 1 and max(xs) > min(xs) else 1.0
        rv = (max(vs) - min(vs)) if len(vs) > 1 and max(vs) > min(vs) else 1.0
        for a in ra:
            for b in rb:
                xa, xb = _num(a.get("figure_at", "")), _num(b.get("figure_at", ""))
                va, vb = _num(a.get("value_printed", "")), _num(b.get("value_printed", ""))
                if va is None or vb is None:
                    continue
                dv = abs(va - vb) / rv
                if xa is not None and xb is not None:
                    dx = abs(xa - xb) / rx
                elif xa is None and xb is None:
                    dx = dv   # no place given: only the value can pair them
                else:
                    continue
                if dx <= FIGURE_NEAR:
                    cands.append(((dx, dv), id(a), id(b), a, b))
    pairs, used = [], set()
    for _, ia, ib, a, b in sorted(cands, key=lambda c: c[0]):
        if ia not in used and ib not in used:
            pairs.append((a, b))
            used |= {ia, ib}
    return pairs, [r for r in fa if id(r) not in used], [r for r in fb if id(r) not in used]


def figure_lines(fa: list[dict], fb: list[dict]) -> list[Line]:
    pairs, la, lb = pair_figures(fa, fb)
    out = []
    for a, b in pairs:
        va, vb = _num(a["value_printed"]), _num(b["value_printed"])
        ua, ub = _num(a.get("reading_unc", "")) or 0.0, _num(b.get("reading_unc", "")) or 0.0
        status = "agreed" if abs(va - vb) <= ua + ub else "value_differs"
        out.append(Line(status, a["pdf_page"], first_number(a["value_printed"]), a.get("compound_printed", ""),
                        b.get("compound_printed", ""), a.get("reading_unc", ""), b.get("reading_unc", ""),
                        first_number(b["value_printed"]) if status == "value_differs" else ""))
    out += [Line("only_A", r["pdf_page"], first_number(r["value_printed"]), r.get("compound_printed", ""), "",
                 r.get("reading_unc", ""), "") for r in la]
    out += [Line("only_B", r["pdf_page"], first_number(r["value_printed"]), "", r.get("compound_printed", ""),
                 "", r.get("reading_unc", "")) for r in lb]
    return sorted(out, key=lambda x: (x.page.zfill(4), x.value))


def write_values(rows: list[dict], out: Path, columns: list[str] | None = None) -> None:
    with Path(out).open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns or VALUE_COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def read_values(path: Path) -> list[dict]:
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


@dataclass(frozen=True)
class Line:
    status: str
    page: str
    value: str
    compound_a: str
    compound_b: str
    unc_a: str
    unc_b: str
    value_b: str = ""   # value_differs only: the number the other reader printed

    def row(self) -> list[str]:
        return [self.status, self.page, self.value, self.compound_a, self.compound_b, self.unc_a, self.unc_b]


def _group(rows: list[dict]) -> dict:
    g = defaultdict(list)
    for r in rows:
        if first_number(r.get("value_printed")):
            g[(r.get("pdf_page", "").strip(), first_number(r["value_printed"]))].append(r)
    return g


def pair_group(ra: list[dict], rb: list[dict], station: bool = False) -> tuple[list, list, list]:
    """Pair the rows of two readers that print one number on one page. Several rows can share the number, so pair by
    place, quote and quantity text first (unless station), then formula (the station's rule). A quote that is only
    the number does not count, since a row in the text and one in a table both quote "32.6". Two different quantities
    are then not paired just because they name one compound or sit at one place in the list. Returns the pairs and
    the rows of each reader left over, which the caller pairs by position or reports as only_A / only_B."""
    ra, rb = list(ra), list(rb)
    pairs = []

    def take(match) -> None:
        for a in list(ra):
            hit = next((b for b in rb if match(a, b)), None)
            if hit is not None:
                pairs.append((a, hit))
                ra.remove(a)
                rb.remove(hit)

    def quoted(a, b) -> bool:
        qa, qb = a.get("quote", ""), b.get("quote", "")
        return quote_says_words(qa) and quote_says_words(qb) and quote_score(qa, qb) >= QUOTE_MATCH

    if not station:   # a shared place, quote or quantity says more than two rows naming the same compound
        take(lambda a, b: same_place(a, b) and quoted(a, b))
        take(quoted)
        take(same_place)
        take(lambda a, b: bool(norm_quote(a.get("quantity", ""))) and
             norm_quote(a.get("quantity", "")) == norm_quote(b.get("quantity", "")))
    take(lambda a, b: formula_tokens(a.get("compound_printed")) == formula_tokens(b.get("compound_printed")))
    return pairs, ra, rb


def compare(a_rows: list[dict], b_rows: list[dict], station: bool = False) -> list[Line]:
    """Comparison lines in the station's order: by page, then value, pairs matched by formula first. Unless station,
    rows left over on a page are then paired by quote (value_differs), so a qualifier or another dash in
    value_printed is one disagreement and not an only_A plus an only_B."""
    fa, fb = [r for r in a_rows if r.get("figure")], [r for r in b_rows if r.get("figure")]
    ga = _group([r for r in a_rows if not r.get("figure")])
    gb = _group([r for r in b_rows if not r.get("figure")])
    lines: list[Line] = []
    left: dict[int, tuple[str, dict]] = {}   # line index -> reader and row of each only_A / only_B line
    for k in sorted(set(ga) | set(gb), key=lambda k: (k[0].zfill(4), k[1])):
        ra, rb = list(ga.get(k, [])), list(gb.get(k, []))
        pairs, ra, rb = pair_group(ra, rb, station)
        pairs += [(ra[i] if i < len(ra) else None, rb[i] if i < len(rb) else None)
                  for i in range(max(len(ra), len(rb)))]
        for a, b in pairs:
            ua = first_number(a.get("uncertainty_printed")) if a else ""
            ub = first_number(b.get("uncertainty_printed")) if b else ""
            ca = a.get("compound_printed", "") if a else ""
            cb = b.get("compound_printed", "") if b else ""
            if a and b:
                status = "agreed" if ua == ub else "unc_differs"
                same = " ".join(ca.split()).lower() == " ".join(cb.split()).lower()
                if not formula_tokens(ca) & formula_tokens(cb) and (station or not same):
                    lines.append(Line("compound_differs", *k, ca, cb, ua, ub))
            else:
                status = "only_A" if a else "only_B"
                left[len(lines)] = ("A", a) if a else ("B", b)
            lines.append(Line(status, *k, ca, cb, ua, ub))
    if station or not left:
        return lines + figure_lines(fa, fb)
    side_a = [(n, r) for n, (who, r) in left.items() if who == "A"]
    side_b = [(n, r) for n, (who, r) in left.items() if who == "B"]
    drop = set()
    for i, j in quote_pairs([r for _, r in side_a], [r for _, r in side_b]):
        na, nb = side_a[i][0], side_b[j][0]
        la, lb = lines[na], lines[nb]
        lines[na] = Line("value_differs", la.page, la.value, la.compound_a, lb.compound_b, la.unc_a, lb.unc_b, lb.value)
        drop.add(nb)
    return [x for n, x in enumerate(lines) if n not in drop] + figure_lines(fa, fb)


LABEL_FIELDS = ["value_type", "topic", "system", "phases", "unit", "source", "uncertainty", "uncertainty_printed",
                "uncertainty_meaning", "value_printed", "number_words", "qualifier_words", "property_code",
                "state_temperature", "state_pressure", "state_composition", "state_reference_state", "state_reaction",
                "state_unit_basis"]
STATE_LABELS = {"state_temperature": "temperature_printed", "state_pressure": "pressure_printed",
                "state_composition": "composition", "state_reference_state": "reference_state",
                "state_reaction": "reaction", "state_unit_basis": "unit_basis"}


def _derived(r: dict, name: str):
    printed = str(r.get("value_printed") or "")
    if name == "number_words":
        return sorted({w.lower() for w in NUMBER_WORDS.findall(printed)}) or None
    if name == "qualifier_words":
        return sorted({w.lower() for w in WORD.findall(printed) if not NUMBER_WORDS.fullmatch(w)}) or None
    if name in STATE_LABELS:
        st = r.get("state")
        return st.get(STATE_LABELS[name]) if isinstance(st, dict) else None
    return r.get(name)


def pair_records(a: list[dict], b: list[dict]) -> tuple[list[tuple[dict, dict]], list[dict], list[dict]]:
    """Pair two readers' raw rows: page and printed number (nth occurrence of each), then by quote for what is left.
    Returns the pairs, the rows only A has and the rows only B has."""
    def keyed(rows):
        g = defaultdict(list)
        for r in rows:
            vr = value_rows_from([r], "")[0] | {"_raw": r}
            g[(vr["pdf_page"], first_number(vr["value_printed"]))].append(vr)
        return g

    figs_a = [value_rows_from([r], "")[0] | {"_raw": r} for r in a if r.get("figure")]
    figs_b = [value_rows_from([r], "")[0] | {"_raw": r} for r in b if r.get("figure")]
    found, la, lb = pair_figures(figs_a, figs_b)
    ga, gb = keyed([r for r in a if not r.get("figure")]), keyed([r for r in b if not r.get("figure")])
    pairs = [(x["_raw"], y["_raw"]) for x, y in found]
    oa, ob = [(x["_raw"], x) for x in la], [(y["_raw"], y) for y in lb]
    for k in ga.keys() | gb.keys():
        found, ra, rb = pair_group(ga.get(k, []), gb.get(k, []))
        pairs += [(x["_raw"], y["_raw"]) for x, y in found]
        pairs += [(x["_raw"], y["_raw"]) for x, y in zip(ra, rb, strict=False)]
        oa += [(x["_raw"], x) for x in ra[len(rb):]]
        ob += [(y["_raw"], y) for y in rb[len(ra):]]
    by_quote = quote_pairs([v for _, v in oa], [v for _, v in ob])
    pairs += [(oa[i][0], ob[j][0]) for i, j in by_quote]
    gone_a, gone_b = {i for i, _ in by_quote}, {j for _, j in by_quote}
    pairs.sort(key=lambda p: p[0].get("row") if isinstance(p[0].get("row"), int) else 0)
    return (pairs, [r for n, (r, _) in enumerate(oa) if n not in gone_a],
            [r for n, (r, _) in enumerate(ob) if n not in gone_b])


def label_diff(a: list[dict], b: list[dict], fields: list[str] | None = None, limit: int = 25) -> dict:
    """Field-by-field differences of two readings over the rows they share (see pair_records), and the rows only one
    reader has. Besides the label fields it itemizes value_printed, number words ("two", "half") and qualifier words
    ("about", "richer") found in value_printed. Each field lists its distinct (A, B) pairs with a count and the row
    numbers behind them, most frequent first."""
    pairs, only_a, only_b = pair_records(a, b)
    out = {"rows_A": len(a), "rows_B": len(b), "paired": len(pairs), "fields": {}}
    for f in fields or LABEL_FIELDS:
        kinds: dict[tuple[str, str], list[tuple]] = defaultdict(list)
        for x, y in pairs:
            vx, vy = _derived(x, f), _derived(y, f)
            if vx != vy:
                kinds[(json.dumps(vx, ensure_ascii=False), json.dumps(vy, ensure_ascii=False))].append(
                    (x.get("row"), y.get("row")))
        ranked = sorted(kinds.items(), key=lambda kv: -len(kv[1]))
        out["fields"][f] = {"differ": sum(len(v) for v in kinds.values()),
                            "kinds": [{"A": ka, "B": kb, "n": len(rows), "rows_A_B": rows[:12]}
                                      for (ka, kb), rows in ranked[:limit]],
                            **({"more_kinds": len(ranked) - limit} if len(ranked) > limit else {})}

    def brief(r):
        return {"row": r.get("row"), "location": r.get("location"), "value_printed": r.get("value_printed"),
                "phases": r.get("phases"), "quote": str(r.get("quote", ""))[:120]}

    out["only_A"], out["only_B"] = [brief(r) for r in only_a], [brief(r) for r in only_b]
    return out


def counts(lines: list[Line]) -> dict[str, int]:
    return {s: sum(1 for x in lines if x.status == s) for s in STATUSES}


def write_compare(lines: list[Line], out: Path) -> None:
    with Path(out).open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(COMPARE_COLUMNS)
        w.writerows(x.row() for x in lines)


def disagreements(paper: str, lines: list[Line]) -> list[dict]:
    """Ledger items: every line that is not agreed, numbered by its line in the compare file."""
    return [{"id": f"{paper}-{n:03d}", "status": x.status, "page": x.page, "value": x.value,
             **({"value_b": x.value_b} if x.value_b else {})}
            for n, x in enumerate(lines, 1) if x.status != "agreed"]


def compare_paper(paper: str, reader_a: Path, reader_b: Path, out_dir: Path,
                  note: str = "row", station: bool = False) -> tuple[dict, list[dict]]:
    """Write <paper>_readerA_values.csv, _readerB_values.csv and compare/<paper>_A_vs_B.csv into out_dir."""
    out_dir = Path(out_dir)
    (out_dir / "compare").mkdir(parents=True, exist_ok=True)
    va, vb = value_rows(reader_a, paper, note), value_rows(reader_b, paper, note)
    cols = VALUE_COLUMNS if station else QUOTE_COLUMNS   # the quote column is ours, not the station's
    write_values(va, out_dir / f"{paper}_readerA_values.csv", cols)
    write_values(vb, out_dir / f"{paper}_readerB_values.csv", cols)
    # Compare what was written, as the station did, so the CSV round trip is the same.
    lines = compare(read_values(out_dir / f"{paper}_readerA_values.csv"),
                    read_values(out_dir / f"{paper}_readerB_values.csv"), station)
    write_compare(lines, out_dir / "compare" / f"{paper}_A_vs_B.csv")
    return {"rows_A": len(va), "rows_B": len(vb), **counts(lines)}, disagreements(paper, lines)
