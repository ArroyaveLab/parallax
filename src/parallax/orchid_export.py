"""Settled parallax rows as ORCHID contribution records (type B, values read from a published paper).

ORCHID (orchid-data, contributions/SCHEMA.md) takes every value as an observation of a thermodynamic state: the
phases, the temperature and pressure it holds at, the composition, the reference state and the reaction, in release
units. This module converts what a reader copied from the page into that record, and lists every row it cannot
convert with the reason. It converts, it never guesses: a missing temperature, composition, reference state or unit
basis is a gap in the report, not a default. The one default ORCHID itself states is the pressure (101325 Pa when none
is printed), and that is left to ORCHID by writing no pressure.

The records are checked by ORCHID's own validator (`python contributions/tools/orchid_contrib.py validate FILE`);
the tests run it when an orchid-data checkout is present.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .compare import first_number

# Contributable property codes and their release units, from contributions/SCHEMA.md of orchid-data.
RELEASE_UNIT = {
    "INVARIANT_TEMPERATURE": "K", "TRANSITION_TEMPERATURE": "K", "PHASE_COMPOSITION": None, "PHASE_ASSEMBLAGE": None,
    "HM_FORM": "kJ/mol-atom", "GM_FORM": "kJ/mol-atom", "SM_FORM": "J/mol-atom/K", "HM_MIX": "kJ/mol-atom",
    "GM_MIX": "kJ/mol-atom", "SM_MIX": "J/mol-atom/K", "PARTIAL_ENTHALPY": "kJ/mol", "CHEMICAL_POTENTIAL": "kJ/mol",
    "CPM": "J/mol-atom/K", "SM": "J/mol-atom/K", "HEAT_CONTENT": "kJ/mol-atom", "TRANSITION_ENTHALPY": "kJ/mol-atom",
    "ACTIVITY": "1", "ACTIVITY_COEFFICIENT": "1", "EMF": "mV", "VAPOR_PRESSURE": "Pa", "LATTICE_A": "nm",
    "LATTICE_B": "nm", "LATTICE_C": "nm", "LATTICE_ALPHA": "°", "LATTICE_BETA": "°", "LATTICE_GAMMA": "°",
    "MOLAR_VOLUME": "cm3/mol", "BULK_MODULUS": "GPa"}
TEMPERATURE_PROPS = ("INVARIANT_TEMPERATURE", "TRANSITION_TEMPERATURE")
ENERGY_PROPS = ("HM_FORM", "GM_FORM", "HM_MIX", "GM_MIX", "HEAT_CONTENT", "TRANSITION_ENTHALPY")
ENTROPY_PROPS = ("SM_FORM", "SM_MIX", "CPM", "SM")
MOLAR_ENERGY_PROPS = ("PARTIAL_ENTHALPY", "CHEMICAL_POTENTIAL")   # kJ/mol, no per-atom basis
NEEDS_REFERENCE = ("_FORM", "_MIX")
EV_KJ_PER_MOL = 96.48533212   # e * N_A, CODATA 2018
CAL_J = 4.184                 # thermochemical calorie
STANDARD_PRESSURE = 101325.0
QUOTE_MAX = 240
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
PAGE_RE = re.compile(r"^[A-Za-z]{0,3}\d{1,5}$")
FORMULA_PART = re.compile(r"([A-Z][a-z]?)(\d*\.?\d*)")
REFERENCE_PHASES = {"bcc": "BCC_A2", "fcc": "FCC_A1", "hcp": "HCP_A3", "graphite": "GRAPHITE_A9",
                    "diamond": "DIAMOND_A4",
                    "liquid": "LIQUID", "gas": "GAS", "diatomic gas": "GAS", "ideal gas": "GAS", "vapor": "GAS",
                    "vapour": "GAS"}

# printed energy and entropy units (spaces, dots and brackets dropped, lower case)
# -> (factor to kJ/mol or J/mol/K, per atom)
ENERGY_UNITS = {"kj/mol": (1.0, False), "kjmol-1": (1.0, False), "kj/mole": (1.0, False), "kjmol^-1": (1.0, False),
                "j/mol": (1e-3, False), "jmol-1": (1e-3, False), "kcal/mol": (CAL_J, False),
                "kcal/mole": (CAL_J, False),
                "kcalmol-1": (CAL_J, False), "cal/mol": (CAL_J * 1e-3, False), "cal/mole": (CAL_J * 1e-3, False),
                "kj/mol-atom": (1.0, True), "kj/g-atom": (1.0, True), "kj/molofatoms": (1.0, True),
                "ev/atom": (EV_KJ_PER_MOL, True), "j/mol-atom": (1e-3, True), "kcal/g-atom": (CAL_J, True),
                "kcal/mol-atom": (CAL_J, True)}
ENTROPY_UNITS = {"j/molk": (1.0, False), "j/mol/k": (1.0, False), "jmol-1k-1": (1.0, False),
                 "jmol^-1k^-1": (1.0, False),
                 "cal/molk": (CAL_J, False), "cal/mol/k": (CAL_J, False), "calmol-1k-1": (CAL_J, False),
                 "j/mol-atom/k": (1.0, True), "j/g-atom/k": (1.0, True), "j/g-atomk": (1.0, True),
                 "cal/g-atom/k": (CAL_J, True), "cal/g-atomk": (CAL_J, True), "cal/mol-atom/k": (CAL_J, True)}
PLAIN_UNITS = {
    "PARTIAL_ENTHALPY": {"kj/mol": 1.0, "kj/mole": 1.0, "j/mol": 1e-3, "kcal/mol": CAL_J, "kcal/mole": CAL_J},
    "CHEMICAL_POTENTIAL": {"kj/mol": 1.0, "kj/mole": 1.0, "j/mol": 1e-3, "kcal/mol": CAL_J, "kcal/mole": CAL_J},
    "ACTIVITY": {"": 1.0, "1": 1.0}, "ACTIVITY_COEFFICIENT": {"": 1.0, "1": 1.0},
    "EMF": {"mv": 1.0, "v": 1000.0},
    "VAPOR_PRESSURE": {"pa": 1.0, "kpa": 1e3, "bar": 1e5, "atm": 101325.0, "mbar": 100.0,
                       "torr": 133.322368, "mmhg": 133.322368},
    "MOLAR_VOLUME": {"cm3/mol": 1.0, "cm^3/mol": 1.0, "m3/mol": 1e6},
    "BULK_MODULUS": {"gpa": 1.0, "mpa": 1e-3, "kbar": 0.1, "mbar": 100.0}}
LATTICE = {"nm": 1.0, "å": 0.1, "a": 0.1, "angstrom": 0.1, "pm": 1e-3}
ANGLE = {"°": 1.0, "deg": 1.0, "degree": 1.0, "degrees": 1.0}
PRESSURE_UNITS = {"pa": 1.0, "kpa": 1e3, "mpa": 1e6, "gpa": 1e9, "bar": 1e5, "atm": 101325.0, "torr": 133.322368,
                  "mmhg": 133.322368}


@dataclass
class Report:
    records: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    without_property_code: int = 0
    not_a_state_value: int = 0

    def summary(self) -> dict:
        reasons: dict[str, int] = {}
        for s in self.skipped:
            for r in s["reasons"]:
                reasons[r["code"]] = reasons.get(r["code"], 0) + 1
        return {"exported": len(self.records), "skipped": len(self.skipped), "skipped_by_reason": reasons,
                "warnings": len(self.warnings), "rows_without_property_code": self.without_property_code,
                "rows_not_a_state_value": self.not_a_state_value}


class Gap(Exception):
    def __init__(self, code: str, text: str):
        super().__init__(text)
        self.code, self.text = code, text


def canon_unit(u: str) -> str:
    return re.sub(r"[\s().·*]", "", str(u or "").lower().replace("−", "-").replace("⁻¹", "-1"))


def parse_formula(label: str) -> dict[str, float] | None:
    """Element counts of a formula label as printed ("TaC0.724", "LaPO4 (monazite)"), or None when it is not one."""
    s = re.sub(r"\s*[\[(][^\])]*[\])]\s*$", "", str(label or "")).strip().replace(" ", "")
    if not s:
        return None
    pos, out = 0, {}
    for m in FORMULA_PART.finditer(s):
        if m.start() != pos:
            return None
        pos = m.end()
        n = float(m.group(2)) if m.group(2) else 1.0
        out[m.group(1).upper()] = out.get(m.group(1).upper(), 0.0) + n
    return out if pos == len(s) and out else None


def system_of(row: dict) -> list[str]:
    parts = [p for p in str(row.get("system", "")).split(";") if p.strip()]
    if len(parts) != 1:
        raise Gap("several_systems", f"system is {row.get('system')!r}; a record has one chemical system")
    return sorted({e.strip().upper() for e in parts[0].split("-") if e.strip()})


def parse_temperature(printed: str) -> float:
    s = str(printed or "").strip()
    m = re.fullmatch(r"(?:about|approx\.?|~)?\s*(-?\d+(?:\.\d+)?)\s*(K|°\s*K|°\s*C|º\s*C|deg\.?\s*C|C)", s, re.I)
    if not m:
        raise Gap("temperature_unparsed", f"state.temperature_printed {printed!r} is not one number with K or °C")
    v, unit = float(m.group(1)), m.group(2).upper().replace(" ", "")
    if unit.endswith("C"):
        return round(v + 273.15, 6)
    return 298.15 if v == 298.0 else v   # ORCHID stores a printed 298 K as 298.15 K


def parse_pressure(printed: str) -> float:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*([A-Za-z]+)\s*", str(printed or ""))
    if not m or m.group(2).lower() not in PRESSURE_UNITS:
        raise Gap("pressure_unparsed", f"state.pressure_printed {printed!r} is not one number with a pressure unit")
    return float(m.group(1)) * PRESSURE_UNITS[m.group(2).lower()]


def convert_value(code: str, row: dict, state: dict, atoms: float | None) -> tuple[float, float, float]:
    """(scale, offset, divisor) so that release value = printed value * scale / divisor + offset, and the same scale
    without the offset applies to an uncertainty. atoms is the formula's atom count, for a per-formula-unit basis."""
    unit = canon_unit(row.get("unit"))
    if code in TEMPERATURE_PROPS:
        if unit in ("k", "°k"):
            return 1.0, 0.0, 1.0
        if unit in ("°c", "c", "degc", "ºc"):
            return 1.0, 273.15, 1.0
        raise Gap("unit_unrecognised", f"unit {row.get('unit')!r} of a temperature is not K or °C")
    if code in ENERGY_PROPS + ENTROPY_PROPS:
        table = ENERGY_UNITS if code in ENERGY_PROPS else ENTROPY_UNITS
        if unit not in table:
            raise Gap("unit_unrecognised", f"unit {row.get('unit')!r} is not one the export converts for {code}")
        scale, per_atom = table[unit]
        if code in ENTROPY_PROPS and unit.startswith(("j/mol-atom", "j/g-atom", "cal/g", "cal/mol-atom")):
            per_atom = True
        if per_atom:
            return scale, 0.0, 1.0
        basis = state.get("unit_basis")
        if basis == "per mole of atoms":
            return scale, 0.0, 1.0
        if basis == "per mole of formula unit":
            if not atoms:
                raise Gap("formula_unparsed", "per mole of formula unit needs the atoms of the formula; the phase "
                          "label is not a formula the export can count")
            return scale, 0.0, atoms
        raise Gap("unit_basis_unstated", "the paper does not say whether the energy is per mole of atoms or of "
                  "formula units (state.unit_basis); ORCHID takes kJ/mol-atom only with the basis stated")
    if code in MOLAR_ENERGY_PROPS or code in PLAIN_UNITS:
        table = PLAIN_UNITS[code]
        if unit not in table:
            raise Gap("unit_unrecognised", f"unit {row.get('unit')!r} is not one the export converts for {code}")
        return table[unit], 0.0, 1.0
    if code.startswith("LATTICE_"):
        table = ANGLE if code.split("_")[1] in ("ALPHA", "BETA", "GAMMA") else LATTICE
        if unit not in table:
            raise Gap("unit_unrecognised", f"unit {row.get('unit')!r} is not one the export converts for {code}")
        return table[unit], 0.0, 1.0
    raise Gap("property_not_exportable", f"{code} has no conversion in the export")


def reference_state(state: dict, els: list[str]) -> dict:
    rs = state.get("reference_state")
    if not isinstance(rs, dict) or not rs:
        raise Gap("reference_state_missing", "state.reference_state is not given; ORCHID needs the phase of every "
                  "element the quantity is relative to")
    if "printed" in rs:
        raise Gap("reference_state_free_text", f"the reference state is free text ({rs['printed']!r}); ORCHID needs "
                  "{ELEMENT: phase} for every element")
    out = {el.upper(): v for el, v in rs.items()}
    if missing := [e for e in els if e not in out]:
        raise Gap("reference_state_incomplete", "the reference state names no phase for " + ", ".join(missing))
    def phase(e):
        name = str(out[e]).strip()
        return REFERENCE_PHASES.get(name.lower(), name.upper().replace(" ", "_"))

    return {e: {"phase": phase(e)} for e in els}


def mole_fractions(c: dict, where: str) -> dict[str, float]:
    basis, vals = c.get("basis"), c.get("values") or {}
    vals = {str(k).upper(): float(v) for k, v in vals.items()}
    if basis == "mass_percent":
        raise Gap("composition_mass_percent", f"{where} is printed in mass percent; the export does not convert it "
                  "(no atomic masses are read from outside the paper)")
    if basis == "atomic_percent":
        out = {k: v / 100.0 for k, v in vals.items()}
    elif basis == "formula":
        tot = sum(vals.values())
        out = {k: v / tot for k, v in vals.items()}
    elif basis == "mole_fraction":
        out = vals
    else:
        raise Gap("composition_unconvertible", f"{where} has basis {basis!r}")
    return {k: round(v, 10) for k, v in out.items()}


def composition(state: dict, phases: list[str], code: str, els: list[str]) -> tuple[dict | None, list[dict]]:
    overall = None
    if isinstance(state.get("composition"), dict):
        overall = mole_fractions(state["composition"], "state.composition")
    elif code.split("_")[0] in ("HM", "GM", "SM", "LATTICE") and phases and len(phases) == 1 \
            and (f := parse_formula(phases[0])) and sorted(f) == els:
        # a compound: its stoichiometry
        overall = mole_fractions({"basis": "formula", "values": f}, "the phase formula")
    pcs = [{"phase": pc["phase"], "composition": mole_fractions(pc, f"state.phase_compositions[{i}]")}
           for i, pc in enumerate(state.get("phase_compositions") or [])]
    return overall, pcs


def clip_quote(quote: str, printed: str) -> str:
    """At most 240 characters, a contiguous piece of the quote that still holds the printed value."""
    q = " ".join(str(quote).split())
    if len(q) <= QUOTE_MAX:
        return q
    n = first_number(printed)
    at = max(q.find(n), 0) if n else 0
    start = max(0, min(at - QUOTE_MAX // 2, len(q) - QUOTE_MAX))
    piece = q[start:start + QUOTE_MAX]
    if start > 0 and " " in piece:
        piece = piece.split(" ", 1)[1]
    if start + QUOTE_MAX < len(q) and " " in piece:
        piece = piece.rsplit(" ", 1)[0]
    return piece


def printed_page(location: str) -> tuple[str, bool]:
    """(page, is_the_printed_page): "p.2 (1437), Table II" gives 1437; without a bracket the PDF page is used."""
    m = re.match(r"\s*p\.?\s*(\d+)\s*\((\w+)\)", str(location))
    if m:
        return m.group(2), True
    m = re.match(r"\s*p\.?\s*(\d+)", str(location))
    return (m.group(1) if m else ""), False


def convert_row(row: dict, contributor: dict) -> tuple[dict, list[str]]:
    """One ORCHID record from one row, and warnings. Raises Gap for the first thing the row lacks."""
    code = row["property_code"]
    warns: list[str] = []
    if row.get("value_type") not in ("measured", "calculated", "cited"):
        raise Gap("value_type_not_exportable", f"value_type {row.get('value_type')!r} is not a value of a state")
    state = row.get("state")
    if not isinstance(state, dict):
        raise Gap("no_state", "the row has no state (temperature, composition, reference state, unit basis)")
    try:
        value = float(str(row.get("value")).replace("−", "-"))
    except ValueError:
        raise Gap("value_not_a_number", f"value {row.get('value')!r} is not a single number") from None
    phases = [str(p) for p in (row.get("phases") or []) if str(p).strip()]
    if not phases:
        raise Gap("no_phase", "the row names no phase; ORCHID needs the phase(s) of the state as printed")
    els = system_of(row)
    overall, pcs = composition(state, phases, code, els)
    if overall:
        els = sorted(e for e, x in overall.items() if x > 0)   # the record's own system is the state's
    atoms = None
    if len(phases) == 1 and (f := parse_formula(phases[0])):
        atoms = sum(f.values())
    scale, offset, divisor = convert_value(code, row, state, atoms)
    release = round(value * scale / divisor + offset, 10)
    st: dict = {}
    st["phases"] = [{"label": p} for p in phases]
    if code in TEMPERATURE_PROPS:
        st["temperature_K"] = release
    else:
        if not state.get("temperature_printed") or str(state["temperature_printed"]).strip().lower() == "not printed":
            raise Gap("temperature_missing",
                      "the paper prints no temperature for this value (state.temperature_printed)")
        st["temperature_K"] = parse_temperature(state["temperature_printed"])
    if state.get("pressure_printed") and str(state["pressure_printed"]).strip().lower() != "not printed":
        st["pressure_Pa"] = parse_pressure(state["pressure_printed"])
    if overall:
        st["overall_composition"] = overall
    if pcs:
        st["phase_compositions"] = pcs
    if len(els) >= 2 and not overall and not pcs and code not in TEMPERATURE_PROPS and code != "PHASE_ASSEMBLAGE":
        raise Gap("composition_missing", "no composition: ORCHID needs overall_composition or phase_compositions")
    if code == "PHASE_COMPOSITION" and not pcs:
        raise Gap("composition_missing", "PHASE_COMPOSITION needs state.phase_compositions")
    if any(code.endswith(s) for s in NEEDS_REFERENCE) or code in MOLAR_ENERGY_PROPS:
        st["reference_state"] = reference_state(state, els)
    rx = state.get("reaction")
    if isinstance(rx, dict):
        st["reaction"] = {"printed": rx["printed"], **({"type": rx["type"]} if rx.get("type") else {})}
    if code in TEMPERATURE_PROPS and len(els) >= 2 and len(phases) < 2:
        raise Gap("reaction_phases", "a reaction or transition needs the phases taking part")
    doi = str(row.get("doi") or "").strip()
    if not DOI_RE.match(doi):
        raise Gap("doi_missing", f"the paper's DOI {doi!r} is not a DOI")
    page, is_printed = printed_page(row.get("location", ""))
    if not PAGE_RE.match(page):
        raise Gap("page_missing", f"location {row.get('location')!r} gives no page")
    if not is_printed:
        warns.append("page is the PDF page; the location has no printed page in brackets")
    quote = clip_quote(row.get("quote", ""), str(row.get("value_printed", "")))
    if not quote:
        raise Gap("quote_missing", "the row has no usable quote (quote_unusable rows rest on the page image)")
    prov: dict = {"doi": doi, "page": page, "quote": quote}
    if m := re.search(r"Table\s+([A-Za-z0-9.]+)", str(row.get("location", ""))):
        prov["table"] = m.group(1)
    rec: dict = {
        "contribution_type": "B", "system": "-".join(els), "property": code, "value": release,
        "unit": RELEASE_UNIT[code], "value_printed": str(row.get("value_printed", "")),
        "unit_printed": row.get("unit", ""),
        "state": st,
        "evidence_class": "experimental" if row["value_type"] == "measured" else "unspecified",
        "provenance": prov, "contributor": contributor, "licence_consent": "CC-BY-4.0"}
    if rec["unit"] is None:
        del rec["unit"]
    method = str(row.get("method") or "").strip()
    if method and method.lower() != "not stated":
        rec["method"] = {"kind": method}
    sigma = first_number(str(row.get("uncertainty_printed") or ""))
    if sigma:
        s = abs(float(sigma)) * scale / divisor
        kind = str(row.get("uncertainty_meaning") or "not stated")
        rec["uncertainty"] = {"sigma_printed": {"value": round(s, 10), "kind": kind}}
    return rec, warns


def export_rows(rows: list[dict], contributor: dict) -> Report:
    """Convert settled rows. A row without a property code is counted, not reported; a row with one is converted or
    listed with the reasons it could not be."""
    rep = Report()
    for row in rows:
        code = row.get("property_code")
        if code is None:
            rep.without_property_code += 1
            continue
        if code == "NONE":
            rep.not_a_state_value += 1
            continue
        where = {"paper": row.get("paper"), "ledger_id": row.get("ledger_id"), "row": row.get("row"),
                 "property_code": code}
        if code not in RELEASE_UNIT:
            rep.skipped.append({**where, "reasons": [{"code": "property_not_exportable",
                                                      "text": f"{code} is not a contributable ORCHID property"}]})
            continue
        try:
            rec, warns = convert_row(row, contributor)
        except Gap as g:
            rep.skipped.append({**where, "reasons": [{"code": g.code, "text": g.text}]})
            continue
        rep.records.append(rec)
        rep.warnings += [{**where, "text": w} for w in warns]
    return rep


def export_file(path: Path, contributor: dict) -> Report:
    rows = [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]
    return export_rows(rows, contributor)


def write(report: Report, out_dir: Path, stem: str) -> dict:
    """<stem>.json (the records, for orchid_contrib.py validate), <stem>_not_exported.jsonl and <stem>_report.json."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{stem}.json").write_text(json.dumps({"records": report.records}, indent=1, ensure_ascii=False),
                                          encoding="utf-8")
    (out_dir / f"{stem}_not_exported.jsonl").write_text(
        "".join(json.dumps(s, ensure_ascii=False) + "\n" for s in report.skipped), encoding="utf-8", newline="\n")
    (out_dir / f"{stem}_report.json").write_text(json.dumps({**report.summary(), "warning_list": report.warnings},
                                                            indent=1, ensure_ascii=False), encoding="utf-8")
    return {"records": str(out_dir / f"{stem}.json"), **report.summary()}
