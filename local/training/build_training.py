"""Training examples for a LoRA adapter, from settled readings: pages (image and text -> rows) and figures (crop -> axis
ticks and marker positions).

    python build_training.py <out folder> --pages-from <extractor folder> --figures-from <extractor folder>
        [--settled <folder of *_settled.jsonl>] [--max-rows 30]

Pages come from the carbide project, whose settled rows carry property codes and state. Figures come from every
digitised figure view of both projects. Papers are split by ledger id: about one in ten goes to validation. The five
oxide test papers are never used. Coordinates of figure targets are 0 to 1000 of the crop's width and height, so a
model's own resizing of the image does not move them.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import pymupdf

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
from parallax import local_reader as lr  # noqa: E402
from parallax import project as pj  # noqa: E402
from parallax import render  # noqa: E402

# Set from the command line in main(): the extractor whose settled rows carry property codes (pages and figures), the
# one whose papers give figure views only, and an optional folder of settled readings for the second one.
HEC = OXIDE = STATION = Path()
TEST_PAPERS = {"O109", "O124", "O101", "O106", "O074"}
UNCODED = {"solution_enthalpy", "enthalpy_of_formation", "entropy", "heat_capacity", "gibbs_energy"}
DROP_FIELDS = {"resolution"}
PAGE = re.compile(r"^p\.?\s*(\d+)")
FIG = re.compile(r"(Fig\.?\s*\d+\s*(?:\([a-z]\)|[a-z])?)", re.I)


def split_of(ledger_id: str) -> str:
    return "val" if int(hashlib.sha256(ledger_id.encode()).hexdigest(), 16) % 10 == 0 else "train"


def half_of(ledger_id: str) -> str:
    """A or B, fixed per paper. The adapters of the two readers train on separate halves, so they do not learn the
    same papers' mistakes; validation papers serve both."""
    return "AB"[int(hashlib.sha256(("half " + ledger_id).encode()).hexdigest(), 16) % 2]


HALF = None  # set by --half


def load(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def in_scope(r: dict) -> bool:
    code = r.get("property_code")
    return bool(code) and (code != "NONE" or r.get("topic") in UNCODED)


def system_prompt() -> str:
    prof = HERE.parents[1] / "src/parallax/profiles/orchid_entries/PROMPT.md"
    return "\n\n".join([lr.LOCAL_NOTE, prof.read_text(encoding="utf-8"), (HERE.parent / "rules" / "oxide_rules_verbatim.md").read_text(encoding="utf-8")])


CAPTION = re.compile(r"^\s*(Table|TABLE|Fig\.?|FIG\.?|Figure|FIGURE)\s*([0-9IVX]+[a-z]?)[.:]?\s*(.*)$")
HEADINGS = [("references", "references"), ("acknowledg", "acknowledgements"), ("introduction", "introduction"),
            ("experimental", "method"), ("materials and methods", "method"), ("methods", "method"),
            ("results", "discussion"), ("discussion", "discussion"), ("conclusion", "discussion")]
KINDS = [(r"diffract|xrd|pattern|micrograph|sem\b|tem\b|image|photograph|structure of|crystal structure|spectr",
          "structure_or_image"),
         (r"calculat|model|fit|assess|optimi|comput|predict|dft|first.principles", "model_or_fit"),
         (r"schematic|apparatus|set.?up|calorimeter|cell|furnace", "method"),
         (r"sample|composition|purity|prepar|synthes|chemical analys|impurit", "samples")]


def part_of(location: str) -> str:
    m = re.search(r"(Table|Fig\.?|Figure)\s*([0-9IVX]+[a-z]?)", location)
    return f"{'Table' if m.group(1) == 'Table' else 'Fig.'} {m.group(2)}" if m else "text"


def page_note(page: int, text: str, kept: list[dict], others: list[dict], paper_parts: set[str] = frozenset(),
              other_parts: set[str] = frozenset()) -> dict:
    """What the page holds that gave no row, from its captions and headings and the settled rows: the training form
    of the note the reader writes at the end of every page."""
    # A table or figure with entries anywhere in the paper is not "left out": its caption page may hold no values.
    has_rows = {part_of(str(r.get("location", ""))) for r in kept} | (set(paper_parts) - {"text"})
    left = []
    for line in text.splitlines():
        m = CAPTION.match(line)
        if not m:
            continue
        part = f"{'Table' if m.group(1).lower().startswith('tab') else 'Fig.'} {m.group(2)}"
        if part in has_rows or any(x["part"] == part for x in left):
            continue
        caption = m.group(3).strip()
        # A label is only given when something supports it; a guess would teach the model a wrong reason.
        kind = next((k for pat, k in KINDS if re.search(pat, caption, re.I)), None)
        if kind is None:
            kind = "out_of_scope_values" if part in other_parts else "other"
        left.append({"part": part, "kind": kind, "holds": caption[:80] or "caption not in the text layer"})
    if "text" not in has_rows:
        lower = text.lower()
        kinds = [k for word, k in HEADINGS if re.search(r"(^|\n)\s*(\d+\.?\s*)?" + word, lower)]
        for k in dict.fromkeys(kinds) or ["discussion"]:
            left.append({"part": "text", "kind": k, "holds": "running text" if k == "discussion" else k})
    out_of_scope = sorted({re.sub(r"[\d.,]+", "#", str(r.get("quantity", "")))[:50] for r in others})[:3]
    if out_of_scope:
        left.append({"part": "text", "kind": "out_of_scope_values", "holds": "; ".join(out_of_scope)})
    return {"page_note": page, "rows_written": len(kept), "left_out": left}


def page_target(rows: list[dict], note: dict) -> str:
    out = []
    for r in rows:
        r = {k: v for k, v in r.items() if k not in DROP_FIELDS and k != "figure"}
        r["row"] = 0
        out.append(json.dumps(r, ensure_ascii=False))
    return "\n".join(out + [json.dumps(note, ensure_ascii=False), lr.END])


def series_of(location: str, figure: str) -> str:
    s = location.split(figure, 1)[-1].strip(" ,")
    s = re.split(r"\bmarker\b|\bpoint\b|\(T\b|, at\b|\bat [A-Za-z]", s)[0].strip(" ,")
    return s or "series"


def build(out: Path, max_rows: int, max_empty: int = 3) -> dict:
    (out / "images").mkdir(parents=True, exist_ok=True)
    files = {"train": (out / "train.jsonl").open("w", encoding="utf-8"),
             "val": (out / "val.jsonl").open("w", encoding="utf-8")}
    (out / "system_page.txt").write_text(system_prompt(), encoding="utf-8")
    counts = defaultdict(int)
    sources = [(HEC, sorted((HEC / "output").glob("*.jsonl")), True)]
    station = [p for p in sorted(STATION.glob("*_settled.jsonl")) if p.name.split("_")[0] not in TEST_PAPERS]
    sources.append((OXIDE, station, False))
    for root, paths, pages_too in sources:
        ex = pj.Extraction(root)
        papers = ex.papers()
        for path in paths:
            rows = load(path)
            lid = rows[0]["ledger_id"] if rows else ""
            rec = papers.get(lid)
            if rec is None or lid in TEST_PAPERS:
                counts["paper_not_found"] += 1
                continue
            split = split_of(lid)
            if HALF and split == "train" and half_of(lid) != HALF:
                counts["other_half"] += 1
                continue
            pdf = ex.pdf_path(rec)
            with pymupdf.open(pdf) as doc:
                n_pages = doc.page_count
                if pages_too:
                    by_page, others = defaultdict(list), defaultdict(list)
                    for r in rows:
                        m = PAGE.match(str(r.get("location", "")))
                        if m and in_scope(r) and not r.get("figure"):
                            by_page[int(m.group(1))].append(r)
                        elif m and not in_scope(r):
                            others[int(m.group(1))].append(r)
                    empty_kept = 0
                    for page in range(1, n_pages + 1):
                        got = by_page.get(page, [])
                        if not got:
                            # A few pages without entries per paper teach the note; more only cost training time.
                            empty_kept += 1
                            if empty_kept > max_empty:
                                counts["empty_pages_dropped"] += 1
                                continue
                        if len(got) > max_rows:
                            counts["page_rows_cut"] += len(got) - max_rows
                            got = got[:max_rows]
                        img = f"images/{lid}_p{page}.png"
                        pg = doc[page - 1]
                        pg.get_pixmap(matrix=pymupdf.Matrix(2, 2)).save(out / img)
                        text = pg.get_text()
                        user = (f"Paper {rec['file'][:-4]} ({lid}), page {page} of {n_pages}. Its text layer, for "
                                f"copying quotes:\n\n{text}\n\nWrite the rows of every value on this page, then {lr.END}.")
                        note = page_note(page, text, got, others.get(page, []),
                                         {part_of(str(r.get("location", ""))) for v in by_page.values() for r in v},
                                         {part_of(str(r.get("location", ""))) for v in others.values() for r in v})
                        files[split].write(json.dumps({"id": f"{lid}_p{page}", "kind": "page", "system": "page",
                                                       "images": [img], "user": user,
                                                       "assistant": page_target(got, note)}, ensure_ascii=False) + "\n")
                        counts[f"{split}_pages"] += 1
                        counts[f"{split}_page_rows"] += len(got)
                views = defaultdict(list)
                for r in rows:
                    cal = (r.get("figure") or {}).get("calibration")
                    if not cal or "pixel" not in cal:
                        continue
                    key = json.dumps([cal["page"], cal["zoom"], cal.get("clip"), cal["x_axis"], cal["y_axis"],
                                      cal.get("log_x"), cal.get("log_y")])
                    views[key].append(r)
                for k, (key, vrows) in enumerate(views.items()):
                    page, zoom, clip, xa, ya, logx, logy = json.loads(key)
                    pg = doc[page - 1]
                    pix = pg.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=render.clip_rect(pg, clip) if clip else None)
                    w, h = pix.width, pix.height
                    img = f"images/{lid}_fig{k}.png"
                    pix.save(out / img)
                    fig = (vrows[0].get("figure") or {}).get("figure", "the figure")
                    nx = lambda p: round(1000 * p / w)  # noqa: E731
                    ny = lambda p: round(1000 * p / h)  # noqa: E731
                    points, seen = [], set()
                    for r in vrows:
                        px = tuple(r["figure"]["calibration"]["pixel"])
                        series = series_of(str(r.get("location", "")), fig)
                        if (px, series) in seen:
                            continue
                        seen.add((px, series))
                        points.append({"series": series, "at": [nx(px[0]), ny(px[1])]})
                    target = {"figure": fig, "x_axis": [[nx(p), v] for p, v in xa], "y_axis": [[ny(p), v] for p, v in ya],
                              "log_x": bool(logx), "log_y": bool(logy), "points": points}
                    user = (f"This is {fig} of page {page} of the paper {rec['file'][:-4]} ({lid}). Give two labelled "
                            "ticks of each axis and the position of every data marker of the series this protocol "
                            "keeps, as one JSON object: {\"figure\", \"x_axis\": [[x, tick value], [x, tick value]], "
                            "\"y_axis\": [[y, tick value], [y, tick value]], \"log_x\", \"log_y\", \"points\": "
                            "[{\"series\": <as the legend names it>, \"at\": [x, y]}]}. Positions are 0 to 1000 of the "
                            "image width (x) and height (y), from the top left.")
                    files[split].write(json.dumps({"id": f"{lid}_fig{k}", "kind": "figure", "system": "figure",
                                                   "images": [img], "user": user,
                                                   "assistant": json.dumps(target, ensure_ascii=False)},
                                                  ensure_ascii=False) + "\n")
                    counts[f"{split}_figures"] += 1
                    counts[f"{split}_figure_points"] += len(points)
    for f in files.values():
        f.close()
    return dict(counts)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--pages-from", required=True, type=Path, help="extractor folder with coded settled rows")
    ap.add_argument("--figures-from", required=True, type=Path, help="extractor folder used for figure views")
    ap.add_argument("--settled", type=Path, help="folder of *_settled.jsonl for --figures-from")
    ap.add_argument("--max-rows", type=int, default=30)
    ap.add_argument("--half", choices=["A", "B"], help="only the training papers of one reader's half")
    ap.add_argument("--hold-out", help="comma-separated paper ids never used (default: the oxide test papers)")
    a = ap.parse_args()
    HEC, OXIDE, HALF = a.pages_from, a.figures_from, a.half
    if a.hold_out:
        TEST_PAPERS = {x.strip() for x in a.hold_out.split(",") if x.strip()}
    STATION = a.settled or a.figures_from / "output"
    print(json.dumps(build(a.out, a.max_rows), indent=1))
