"""The three-way match of the discovery pass: scout 1, scout 2 and the first pass.

Two scouts read the paper independently, sealed from each other and from the first pass, and each lists every
property printed with a value. Their rows are paired first, scout against scout, then each pair or lone row is held
against the first pass:

- the same value at the same place in the first pass: the cross-check passed, nothing to do;
- the same property at the same place with another value: a conflict, settled on the page image;
- nothing in the first pass: a property ORCHID did not read, a candidate the user decides.

A row only one scout listed, or two scout rows at one place that disagree, is settled on the image before anything
reaches the user, so one scout's miss or misreading does not pass unseen. A first-pass value neither scout listed is
settled on the image too. That is the cross-check of the first pass.

Places are judged on what each side prints: the page, then the quote, the table or figure label and the material.
Properties are judged on words, since a scout writes "melting temperature" where ORCHID writes a property code.
Nothing here decides; it sorts rows into what is agreed and what a person must look at.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum

from . import compare as cmp
from . import rows as checker
from . import scout as sc


class Line(str, Enum):
    CROSS_CHECKED = "cross_checked"   # the first pass holds the value at that place
    CONFLICT = "conflict"             # the first pass holds the property there with another value
    NEW = "new"                       # the first pass does not hold it


class CheckKind(str, Enum):
    """What the reviewer settles on the page image, and the findings each allows."""
    CONFLICT = "conflict"                  # scout and first pass read one place differently
    SCOUT_CONFLICT = "scout_conflict"      # the two scouts read one place differently
    SINGLE_SCOUT = "single_scout"          # one scout listed a value the first pass does not hold
    FIRST_PASS_ONLY = "first_pass_only"    # a first-pass value neither scout listed


FINDINGS = {
    CheckKind.CONFLICT: ("first_pass", "scout", "both", "neither"),
    CheckKind.SCOUT_CONFLICT: ("S1", "S2", "both", "neither"),
    CheckKind.SINGLE_SCOUT: ("present", "absent"),
    CheckKind.FIRST_PASS_ONLY: ("present", "absent"),
}

# ORCHID property codes and the words a scout would write for them. A code absent here is matched by its own words
# ("LATTICE_A" by "lattice").
PROPERTY_WORDS = {
    "INVARIANT_TEMPERATURE": {"temperature", "eutectic", "peritectic", "eutectoid", "peritectoid", "monotectic",
                              "invariant", "reaction", "melting", "congruent", "metatectic", "catatectic"},
    "TRANSITION_TEMPERATURE": {"temperature", "melting", "transition", "transformation", "curie", "neel", "liquidus",
                               "solidus", "solvus", "order", "disorder", "martensite", "austenite", "onset"},
    "PHASE_COMPOSITION": {"composition", "content", "solubility", "fraction", "concentration", "at", "wt", "mol"},
    "HM_FORM": {"enthalpy", "formation", "heat"},
    "HM_MIX": {"enthalpy", "mixing", "heat"},
    "GM_FORM": {"gibbs", "energy", "formation", "free"},
    "GM_MIX": {"gibbs", "energy", "mixing", "free"},
    "SM_FORM": {"entropy", "formation"},
    "SM_MIX": {"entropy", "mixing"},
    "SM": {"entropy"},
    "CPM": {"heat", "capacity", "cp", "specific"},
    "HEAT_CONTENT": {"heat", "content", "enthalpy", "increment", "drop"},
    "TRANSITION_ENTHALPY": {"enthalpy", "heat", "transition", "fusion", "transformation", "latent"},
    "EMF": {"emf", "electromotive", "potential"},
}
STOP = {"of", "the", "a", "an", "in", "at", "for", "and", "to", "on", "by", "with", "value", "property", "is"}


def _words(s: object) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", str(s or "").lower()) if w not in STOP and len(w) > 1}


def property_words(prop: str) -> set[str]:
    """The words a property is known by: a scout's own words, or an ORCHID code's words and the printed name ORCHID
    keeps beside it ("HM_FORM (enthalpy of formation)")."""
    code = str(prop or "").split(" ")[0]
    words = _words(prop.replace("_", " ") if isinstance(prop, str) else prop)
    return words | PROPERTY_WORDS.get(code, set())


def same_property(a: str, b: str) -> bool:
    """One property under the two names, or a side that names none (a table column with no header)."""
    wa, wb = property_words(a), property_words(b)
    return not wa or not wb or bool(wa & wb)


def label_of(location: object) -> str:
    """The table or figure a location names, as one key: "Table 4", "Fig. 2" are "table 4", "figure 2"."""
    s = str(location or "")
    if m := re.search(r"(?i)\btab(?:le)?\.?\s*([0-9IVX]+[a-z]?)", s):
        return f"table {m.group(1).lower()}"
    if m := re.search(rf"(?i)\b{checker.FIGURE_WORD}\s*\.?\s*([0-9IVX]+[a-z]?)", s):
        return f"figure {m.group(1).lower()}"
    return ""


def _names(s: object) -> set[str]:
    """A material's name as whole words, formulas kept whole (ScPO4 and LuPO4 are two names, not shared P and O)."""
    s = str(s or "").translate(cmp.SUBSCRIPTS).lower()
    return {w for w in re.findall(r"[a-z0-9]+", s) if w not in STOP}


def materials_meet(a: object, b: object) -> bool:
    """The two material names share a word or formula (ScPO4 and "ScPO4 (orthorhombic)"); either side empty is no
    evidence either way, so it does not decide."""
    ta, tb = _names(a), _names(b)
    return not ta or not tb or bool(ta & tb)


def _page(r: dict) -> int | None:
    p = r.get("page")
    return int(p) if isinstance(p, int) or str(p or "").isdigit() else checker.page_of(r.get("location"))


def value_key(r: dict) -> str:
    """The first number of a scout row's value, spelled one way (see scout._key), before any uncertainty."""
    n = sc.value_number(r.get("value_printed"))
    if not n:
        return ""
    keys = sc.printed_numbers(n)
    return min(keys[0]) if keys and keys[0] else ""


def row_keys(r: dict) -> set[str]:
    """Every spelling of every number a row prints as its value (a first-pass row carries them as `numbers`)."""
    if isinstance(r.get("numbers"), list):
        return set(r["numbers"])
    return set().union(*sc.printed_numbers(r.get("value_printed")))


def same_place(s: dict, f: dict) -> bool:
    """The two rows read one spot of one page when their quotes agree, or when they name the same table or figure
    and the same material. Two labels that differ, or two materials with nothing in common, are two places."""
    if _page(s) != _page(f):
        return False
    ls, lf = label_of(s.get("location")), label_of(f.get("location") or f.get("label"))
    if ls and lf and ls != lf:
        return False
    if s.get("quote") and f.get("quote") and sc.quotes_agree(s["quote"], f["quote"]):
        return True
    return bool(ls and ls == lf) and materials_meet(s.get("material"), f.get("material")) \
        and bool(str(s.get("material") or "").strip() and str(f.get("material") or "").strip())


def labels_differ(s: dict, f: dict) -> bool:
    ls, lf = label_of(s.get("location")), label_of(f.get("location") or f.get("label"))
    return bool(ls and lf and ls != lf)


def place_contradicts(s: dict, f: dict) -> bool:
    return labels_differ(s, f) or not materials_meet(s.get("material"), f.get("material"))


def same_value(s: dict, f: dict) -> bool:
    """The first pass prints the scout's value, as the same number, or for a point read off a figure as the same
    point of the same figure within the two reading uncertainties."""
    if sc.is_figure(s) or isinstance(f.get("figure"), dict):
        return sc.is_figure(s) and isinstance(f.get("figure"), dict) and sc.figure_covered(s, {
            **f, "location": f.get("location") or f"p.{f.get('page')}"})
    k = value_key(s)
    return bool(k) and k in row_keys(f)


def scouts_agree(a: dict, b: dict) -> bool:
    """Two scout rows are one reading when they share page and value, and the quote or the property and material."""
    if sc.is_figure(a) or sc.is_figure(b):
        return sc.is_figure(a) and sc.is_figure(b) and sc.figure_covered(a, b)
    if _page(a) != _page(b) or not value_key(a) or value_key(a) not in row_keys(b):
        return False
    if a.get("quote") and b.get("quote") and sc.quotes_agree(a["quote"], b["quote"], sc.value_number(
            a.get("value_printed"))):
        return True
    return same_property(a.get("property", ""), b.get("property", "")) and not place_contradicts(a, b)


def scouts_disagree(a: dict, b: dict) -> bool:
    """Two scout rows read one place and one property with different values."""
    if sc.is_figure(a) or sc.is_figure(b):
        return False   # two figure readings that are not one point are two points, not a disagreement
    return same_place(a, b) and same_property(a.get("property", ""), b.get("property", "")) \
        and not scouts_agree(a, b)


@dataclass
class Group:
    """One value as the scouts read it: by both (agreed), by one, or by both differently (scout_conflict)."""
    rows: dict[str, dict]
    disagree: bool = False
    line: Line = Line.NEW
    first_pass: list[str] = field(default_factory=list)   # refs of the first-pass rows it is linked to

    @property
    def rep(self) -> dict:
        return self.rows.get("S1") or self.rows["S2"]

    @property
    def scouts(self) -> list[str]:
        return sorted(self.rows)


def pair_scouts(s1: list[dict], s2: list[dict]) -> list[Group]:
    """Scout 1's rows against scout 2's: agreed pairs first (a quote agreeing beats property and place), then rows
    that read one place differently, then each lone row."""
    s1 = [r for r in s1 if not sc.is_figure_only(r)]
    s2 = [r for r in s2 if not sc.is_figure_only(r)]
    taken: set[int] = set()
    groups: list[Group | None] = [None] * len(s1)
    for strict in (True, False):
        for i, a in enumerate(s1):
            if groups[i] is not None:
                continue
            for j, b in enumerate(s2):
                if j in taken or not scouts_agree(a, b):
                    continue
                quoted = bool(a.get("quote") and b.get("quote") and sc.quotes_agree(
                    a["quote"], b["quote"], sc.value_number(a.get("value_printed"))))
                if strict and not quoted and not sc.is_figure(a):
                    continue
                groups[i] = Group({"S1": a, "S2": b})
                taken.add(j)
                break
    for i, a in enumerate(s1):
        if groups[i] is not None:
            continue
        j = next((j for j, b in enumerate(s2) if j not in taken and scouts_disagree(a, b)), None)
        if j is not None:
            groups[i] = Group({"S1": a, "S2": s2[j]}, disagree=True)
            taken.add(j)
        else:
            groups[i] = Group({"S1": a})
    out = [g for g in groups if g is not None]
    out += [Group({"S2": b}) for j, b in enumerate(s2) if j not in taken]
    return out


def against_first_pass(groups: list[Group], first: list[dict]) -> list[str]:
    """Set each group's line against the first pass, and return the refs of first-pass rows no scout listed. A
    disagreeing pair counts as cross-checked when the first pass holds either scout's value there."""
    seen: set[str] = set()
    for g in groups:
        # The same number on the same page is the value unless the two name different tables or figures; a
        # material named two ways (a phase label against a sample name) is no reason to doubt it.
        hits = [f for f in first for s in g.rows.values()
                if _page(s) == _page(f) and same_value(s, f) and not labels_differ(s, f)]
        if hits:
            g.line, g.first_pass = Line.CROSS_CHECKED, list(dict.fromkeys(f["ref"] for f in hits))
            seen.update(g.first_pass)
            continue
        s = g.rep
        conflicts = [f for f in first if same_place(s, f) and same_property(s.get("property", ""), f["property"])]
        if conflicts:
            g.line, g.first_pass = Line.CONFLICT, [f["ref"] for f in conflicts]
            seen.update(g.first_pass)
    return [f["ref"] for f in first if f["ref"] not in seen]


def shown(r: dict) -> str:
    return sc.shown_value(r)


def first_pass_shown(f: dict) -> str:
    if isinstance(f.get("figure"), dict):
        fg = f["figure"]
        return f"{f.get('value')} (read off {fg.get('figure')}, at {fg.get('at')})"
    return f"{f.get('value_printed', '')} {f.get('unit', '')}".strip()


def match(s1: list[dict], s2: list[dict], first: list[dict], paper: str) -> dict:
    """The whole three-way match of one paper: the lines (one per scout group and per unlisted first-pass row), the
    checks the reviewer settles, and the finds that may become candidates for the user.

    A find is held by a check when a person must look first: a lone scout's value (single_scout, shown only when
    settled present), a disagreeing pair (scout_conflict) and a conflict settled "both" (the scout's value is printed
    beside the first pass's). A find both scouts agree on is shown at once."""
    groups = pair_scouts(s1, s2)
    unlisted = against_first_pass(groups, first)
    by_ref = {f["ref"]: f for f in first}
    lines, checks, finds = [], [], []

    def check(kind: CheckKind, page, value, other, note, members) -> str:
        cid = f"{paper}-C{len(checks) + 1:03d}"
        checks.append({"id": cid, "kind": kind.value, "page": str(page or ""), "value": value, "other": other,
                       "note": note, "members": members})
        return cid

    def find(g: Group, held_by: str | None) -> str:
        nid = f"{paper}-N{len(finds) + 1:03d}"
        r = g.rep
        finds.append({"id": nid, "page": str(_page(r) or ""), "material": r.get("material", ""),
                      "property": r.get("property", ""), "value": shown(r), "scouts": g.scouts,
                      "held_by": held_by})
        return nid

    for g in groups:
        rows = {k: v.get("row") for k, v in g.rows.items()}
        entry = {"line": g.line.value, "scouts": rows, "first_pass": g.first_pass}
        page = _page(g.rep)
        if g.disagree:
            a, b = g.rows["S1"], g.rows["S2"]
            note = ("the first pass holds " + ", ".join(first_pass_shown(by_ref[x]) for x in g.first_pass)
                    if g.first_pass else "not in the first pass")
            cid = check(CheckKind.SCOUT_CONFLICT, page, shown(a), shown(b), note, {"scouts": rows,
                                                                                    "first_pass": g.first_pass})
            entry["check"] = cid
            if g.line is not Line.CROSS_CHECKED:
                entry["find"] = find(g, cid)
        elif g.line is Line.CONFLICT:
            fp = by_ref[g.first_pass[0]]
            note = "listed by one scout only" if len(g.rows) == 1 else "both scouts read it so"
            cid = check(CheckKind.CONFLICT, page, shown(g.rep), first_pass_shown(fp), note,
                        {"scouts": rows, "first_pass": g.first_pass})
            entry["check"] = cid
            entry["find"] = find(g, cid)
        elif g.line is Line.NEW and len(g.rows) == 1:
            cid = check(CheckKind.SINGLE_SCOUT, page, shown(g.rep), "",
                        f"listed by {g.scouts[0]} only, not in the first pass", {"scouts": rows, "first_pass": []})
            entry["check"] = cid
            entry["find"] = find(g, cid)
        elif g.line is Line.NEW:
            entry["find"] = find(g, None)
        lines.append(entry)
    for ref in unlisted:
        f = by_ref[ref]
        cid = check(CheckKind.FIRST_PASS_ONLY, f.get("page"), first_pass_shown(f), "",
                    f"{f.get('property', '')} of {f.get('material', '')} at {f.get('location', '')}; neither scout "
                    "listed it", {"scouts": {}, "first_pass": [ref]})
        lines.append({"line": "first_pass_only", "scouts": {}, "first_pass": [ref], "check": cid})
    counts = {"groups": len(groups), "agreed_by_both_scouts": sum(len(g.rows) == 2 and not g.disagree for g in groups),
              "cross_checked": sum(g.line is Line.CROSS_CHECKED for g in groups),
              "conflict": sum(g.line is Line.CONFLICT for g in groups),
              "new": sum(g.line is Line.NEW for g in groups), "first_pass_rows": len(first),
              "first_pass_unlisted": len(unlisted), "checks": len(checks), "finds": len(finds)}
    return {"counts": counts, "lines": lines, "checks": checks, "finds": finds}


def finding_allowed(kind: str, finding: str) -> bool:
    return finding in FINDINGS[CheckKind(kind)]


def find_shown(held_kind: str | None, finding: str | None) -> bool | None:
    """Whether a held find reaches the user once its check is settled: True shown, False closed, None still held.
    A lone scout's value is shown when present; a scout conflict always (the value is there, read one way or the
    other); a conflict only when both values are printed, since then the scout's is one the first pass lacks."""
    if held_kind is None:
        return True
    if finding is None:
        return None
    if held_kind == CheckKind.SINGLE_SCOUT.value:
        return finding == "present"
    if held_kind == CheckKind.SCOUT_CONFLICT.value:
        return True
    if held_kind == CheckKind.CONFLICT.value:
        return finding == "both"
    return False
