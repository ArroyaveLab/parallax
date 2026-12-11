"""The first pass: what ORCHID's route read from a paper, as rows parallax can match its scouts against.

The input is ORCHID's public literature records (orchid-data `literature/orchid-literature.jsonl.gz` or
`systems/<SYS>.json`), read as written and never changed: one value per record, with its paper DOI, page and table
or passage label, and the quote for running text. Records are tied to the paper by its DOI; a file for another paper
is refused, not filtered to nothing.

One first-pass row:

    ref, source, page, label, location, property, material, value_printed, unit, quote, numbers
    optional: figure {figure, at, reading_uncertainty} and value, for a point read off a figure

`numbers` holds every way the printed value can be read (see scout.printed_numbers), so a scout's "1 053 K" and
ORCHID's 1053 meet. A composition ORCHID stores as a mole fraction also carries the percent spelling the page prints.
"""
from __future__ import annotations

import gzip
import json
import re
from pathlib import Path

from . import scout as sc

ORCHID = "orchid"
LABEL_WORD = {"table": "Table", "figure": "Fig.", "text_passage": "text", "supplement_file": "supplement"}
TEMPERATURE_PROPS = ("INVARIANT_TEMPERATURE", "TRANSITION_TEMPERATURE")


class FirstPassError(ValueError):
    pass


def load(path: Path) -> object:
    """A .json, .jsonl or either gzipped, as the parsed object (a .jsonl as a list of objects)."""
    path = Path(path)
    if not path.is_file():
        raise FirstPassError(f"{path} is not a file")
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        text = f.read()
    stem = path.name[:-3] if path.suffix == ".gz" else path.name
    if stem.endswith(".jsonl"):
        return [json.loads(x) for x in text.splitlines() if x.strip()]
    return json.loads(text)


def kind_of(obj: object) -> str:
    """Whether an object is an ORCHID literature record file, from its own fields."""
    if isinstance(obj, dict) and "records" in obj:
        return ORCHID
    if isinstance(obj, list) and obj and all(isinstance(r, dict) for r in obj):
        if all("locator" in r and ("paper" in r or "paper_id" in r) for r in obj):
            return ORCHID
    raise FirstPassError("not an ORCHID record file (no literature records with a locator and a paper found)")


def keys_of(printed: object) -> list[str]:
    s = str(printed if printed is not None else "")
    return sorted(set().union(*sc.printed_numbers(s))) if s.strip() else []


def _num_text(v: object) -> str:
    """A stored number as the shortest text that gives it back (0.40861, 1053)."""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v) if v is not None else ""


def _location(page: int | None, label: str) -> str:
    return f"p.{page}" + (f", {label}" if label else "") if page else label


def _label(kind: str, label: object) -> str:
    """'Table 4' from ("table", "4"); a label that already names its kind is kept."""
    label = str(label or "").strip()
    word = LABEL_WORD.get(str(kind or ""), "")
    if not label or word == "text":
        return word if word == "text" else label
    if re.match(r"(?i)^(table|fig|figure|text|page|supp)", label):
        return label
    return f"{word} {label}".strip()


def _row(ref, source, page, label, prop, material, printed, unit="", quote="", extra_keys=()) -> dict:
    keys = set(keys_of(printed)) | set(extra_keys)
    return {"ref": str(ref), "source": source, "page": int(page) if page else None, "label": label,
            "location": _location(int(page) if page else None, label), "property": str(prop or ""),
            "material": str(material or ""), "value_printed": str(printed), "unit": str(unit or ""),
            "quote": str(quote or ""), "numbers": sorted(keys)}


# ------------------------------------------------------------------ ORCHID literature records
def _doi(s: object) -> str:
    return re.sub(r"(?i)^(doi:|https?://(dx\.)?doi\.org/)", "", str(s or "").strip()).lower()


def _composition_keys(c: object) -> list[str]:
    """A mole fraction as stored (0.178) and as a percent (17.8), since a table prints either."""
    out: set[str] = set()
    for v in (c or {}).values() if isinstance(c, dict) else []:
        if isinstance(v, (int, float)):
            out |= set(keys_of(_num_text(round(float(v), 9))))
            out |= set(keys_of(_num_text(round(float(v) * 100, 7))))
    return sorted(out)


def from_orchid(obj: object, doi: str) -> list[dict]:
    """Rows from ORCHID literature records of the paper with this DOI. A record whose value was not printed (an
    invariant's temperature is) gives its stored value; each printed phase composition is a row of its own."""
    if isinstance(obj, dict):
        artifacts, records = obj.get("artifacts") or {}, obj.get("records") or []
    else:
        artifacts, records = {}, obj
    want = _doi(doi)
    if not want:
        raise FirstPassError("the paper has no DOI; ORCHID records are matched to a paper by its DOI")
    mine = [r for r in records if _doi(r.get("paper") or r.get("paper_id")) == want]
    if not mine:
        raise FirstPassError(f"no ORCHID record of doi:{want} in this file")
    out = []
    for r in mine:
        loc = dict(r.get("locator") or {})
        if "ref" in loc and loc["ref"] in artifacts:   # systems/<SYS>.json keeps the artifact once per file
            loc = {**artifacts[loc["ref"]], **loc}
        page = loc.get("page") or r.get("quote_page")
        label = _label(loc.get("artifact", ""), loc.get("label", ""))
        prop = r.get("property", "")
        if r.get("property_printed"):
            prop = f"{prop} ({r['property_printed']})"
        phases = ", ".join(str(p.get("label", "")) for p in r.get("phases") or [] if isinstance(p, dict))
        material = phases or r.get("system", "")
        if r.get("property") in TEMPERATURE_PROPS and r.get("temperature_printed"):
            printed, unit = r["temperature_printed"], ""
        elif r.get("value_printed") not in (None, ""):
            printed, unit = r["value_printed"], r.get("unit_printed", r.get("unit", ""))
        elif r.get("value_stored") is not None:
            printed, unit = _num_text(r["value_stored"]), r.get("unit_stored", r.get("unit", ""))
        elif r.get("value") is not None:
            printed, unit = _num_text(r["value"]), r.get("unit", "")
        elif r.get("temperature_printed"):
            printed, unit = r["temperature_printed"], ""
        else:
            printed, unit = "", ""
        if printed:
            out.append(_row(r.get("id", ""), ORCHID, page, label, prop, material, printed, unit, r.get("quote", "")))
        for n, pc in enumerate(r.get("phase_compositions") or [], 1):
            if not isinstance(pc, dict) or pc.get("composition_source", "printed") != "printed":
                continue
            comp = pc.get("composition") or {}
            text = ", ".join(f"{el} {_num_text(v)}" for el, v in comp.items() if v is not None)
            if text:
                out.append(_row(f"{r.get('id', '')}#x{n}", ORCHID, page, label, "PHASE_COMPOSITION",
                                pc.get("phase", material), text, "mole fraction", r.get("quote", ""),
                                _composition_keys(comp)))
    return out


def import_rows(path: Path, doi: str, sha256: str) -> tuple[str, list[dict]]:
    """The first-pass rows a file holds for one paper, and which kind of file it was."""
    obj = load(path)
    kind = kind_of(obj)
    rows = from_orchid(obj, doi)
    if not rows:
        raise FirstPassError(f"{Path(path).name} holds no value for this paper")
    if bad := [r["ref"] for r in rows if not r["page"]]:
        raise FirstPassError(f"{len(bad)} first-pass rows name no page (first: {bad[0]}); a row is matched on its page")
    return kind, rows
