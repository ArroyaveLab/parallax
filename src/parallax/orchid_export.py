"""Settled parallax rows as ORCHID contribution records (type B, values read from a published paper).

ORCHID (orchid-data, contributions/SCHEMA.md) takes every value as an observation of a thermodynamic state: the
phases, the temperature and pressure it holds at, the composition, the reference state and the reaction, in release
units. This module converts what a reader copied from the page into that record, and lists every row it cannot
convert with the reason. It converts, it never guesses: a missing temperature, composition, reference state or unit
basis is a gap in the report, not a default. The one default ORCHID itself states is the pressure (101325 Pa when none
is printed), and that is left to ORCHID by writing no pressure.

Each printed phase label gets the model phase it names in ORCHID's phase registry (phases/systems/<SYS>.json of an
orchid-data checkout). The user's decision, kept in the project's phase_map.json, comes first; then the label the
registry files under one phase for this paper; then the way ORCHID's own phase rule maps one (the TDB phase name, a
standard structure name such as fcc, bcc, hcp, a liquid, the formula of the one registry compound with that
composition); then a label the registry files from other papers under one phase only. The report lists the labels
still unmapped. A value read off a figure has no place in an ORCHID record yet (ORCHID's figure-reading pilot will
define one), so it is converted, held apart in <stem>_figure_values.jsonl and kept out of the records.

The records are checked by ORCHID's own validator (`python contributions/tools/orchid_contrib.py validate FILE`);
the tests run it when an orchid-data checkout is present.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .compare import first_number

# The structure names ORCHID's phase rule (tools/phase_rule.py, STANDARD_NAMES) maps without a decision.
STANDARD_NAMES = {"fcc": "FCC_A1", "(fcc)": "FCC_A1", "bcc": "BCC_A2", "(bcc)": "BCC_A2", "hcp": "HCP_A3",
                  "(hcp)": "HCP_A3", "sigma": "SIGMA", "\u03c3": "SIGMA", "a1": "FCC_A1", "a2": "BCC_A2",
                  "a3": "HCP_A3"}
LIQUID_WORD = re.compile(r"(?i)liq(?!uidus)|\bmelt\b|molten|^\s*\(?L\)?\s*$")
# "Fe-0.95 at. pct Mn", "28.4 %at. Mn", "Fe-30 wt.% Ga": a sample's composition written where its phase belongs.
COMPOSITION_LABEL = re.compile(r"(?i)\d\s*(?:%|at\.?\s*(?:pct|%)|wt\.?|mol\.?\s*%|pct)|^\s*[A-Z][a-z]?\s*-\s*\d")
THOUSANDS = re.compile(r"^[-+\u2212]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")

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
STATE_PROPS = ("PHASE_COMPOSITION", "PHASE_ASSEMBLAGE")   # the value is the state itself (its compositions, phases)
ENERGY_PROPS = ("HM_FORM", "GM_FORM", "HM_MIX", "GM_MIX", "HEAT_CONTENT", "TRANSITION_ENTHALPY")
ENTROPY_PROPS = ("SM_FORM", "SM_MIX", "CPM", "SM")
MOLAR_ENERGY_PROPS = ("PARTIAL_ENTHALPY", "CHEMICAL_POTENTIAL")   # kJ/mol, no per-atom basis
NEEDS_REFERENCE = ("_FORM", "_MIX")
EV_KJ_PER_MOL = 96.48533212   # e * N_A, CODATA 2018
CAL_J = 4.184                 # thermochemical calorie
STANDARD_PRESSURE = 101325.0
QUOTE_MAX = 240
# The words of `method` that tell which evidence class a calculated or cited value belongs to (ORCHID's
# evidence_class: experimental, model, dft; unspecified only when the paper does not say).
DFT_METHOD = re.compile(r"(?i)\bDFT\b|density[- ]functional|first[- ]principles|\bab[- ]initio|\bVASP\b|"
                        r"Quantum ESPRESSO|\bPBE\b|\bLDA\b|\bGGA\b|r2SCAN|\bSCAN\b|\bSQS\b")
MODEL_METHOD = re.compile(r"(?i)CALPHAD|assess|\bSGTE\b|Thermo-?Calc|Pandat|FactSage|pycalphad|OpenCalphad|"
                          r"\bTDB\b|\bmodel|calculat|comput|estimat|fitted|optimi[sz]|Miedema|extrapolat|"
                          r"machine[- ]learn|\bMLIP\b|interatomic potential")
EXPERIMENT_METHOD = re.compile(r"(?i)measur|calorimet|\bDTA\b|\bDSC\b|thermal analysis|\bEMF\b|\belectromotive|"
                               r"Knudsen|effusion|X-?ray|\bXRD\b|diffraction|\bEPMA\b|microprobe|\bSEM\b|\bEDS\b|"
                               r"\bEDX\b|metallograph|dilatometr|resistiv|magnetometr|\bVSM\b|\bSQUID\b|"
                               r"vapou?r pressure|mass spectrometr|experiment|diffusion couple|equilibrat|"
                               r"anneal|quench")
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
PAGE_RE = re.compile(r"^[A-Za-z]{0,3}\d{1,5}$")
FORMULA_PART = re.compile(r"([A-Z][a-z]?)(\d*\.?\d*)")
REFERENCE_PHASES = {"bcc": "BCC_A2", "fcc": "FCC_A1", "hcp": "HCP_A3", "graphite": "GRAPHITE_A9",
                    "diamond": "DIAMOND_A4",
                    "liquid": "LIQUID", "gas": "GAS", "diatomic gas": "GAS", "ideal gas": "GAS", "vapor": "GAS",
                    "vapour": "GAS"}

# Energy units in kJ; amounts per mole (of what the paper's basis says), per mole of atoms or per formula unit; the
# temperature of an entropy unit (a "deg" in cal/deg mol is a kelvin of difference).
ENERGY_NUMERATOR = {"kj": 1.0, "j": 1e-3, "mj": 1e3, "kcal": CAL_J, "cal": CAL_J * 1e-3, "ev": EV_KJ_PER_MOL}
AMOUNTS = {"mol": "mol", "mole": "mol", "mol-atom": "atom", "mole-atom": "atom", "g-atom": "atom", "gatom": "atom",
           "g-at": "atom", "atom": "atom", "at": "atom", "fu": "fu", "formula-unit": "fu"}
PER_KELVIN = {"k", "deg", "\u00b0k", "degk", "\u00b0"}
PLAIN_UNITS = {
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


UNCODED_KEYS = ("paper", "ledger_id", "row", "system", "topic", "quantity", "phases", "value", "unit", "value_type",
                "source", "location")


@dataclass
class Report:
    records: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    figure_values: list[dict] = field(default_factory=list)   # converted, held out of the records
    not_observed: list[dict] = field(default_factory=list)    # phases looked for and not found, by row
    unmapped: dict[str, dict[str, int]] = field(default_factory=dict)   # system -> label -> rows
    no_registry: set[str] = field(default_factory=set)
    without_property_code: int = 0
    not_a_state_value: int = 0
    # NONE rows: values an assessment needs that ORCHID has no code for. Listed so the kinds that recur can be proposed
    # to ORCHID as new codes.
    uncoded: list[dict] = field(default_factory=list)

    def summary(self) -> dict:
        reasons: dict[str, int] = {}
        for s in self.skipped:
            for r in s["reasons"]:
                reasons[r["code"]] = reasons.get(r["code"], 0) + 1
        mapped = sum(1 for r in self.records for p in r["state"]["phases"] if p.get("model_phase"))
        labels = sum(len(r["state"]["phases"]) for r in self.records)
        return {"exported": len(self.records), "skipped": len(self.skipped), "skipped_by_reason": reasons,
                "warnings": len(self.warnings), "rows_without_property_code": self.without_property_code,
                "rows_not_a_state_value": self.not_a_state_value,
                "uncoded_by_topic": dict(sorted(Counter(u["topic"] or "(no topic)" for u in self.uncoded).items())),
                "figure_values_held": len(self.figure_values),
                "phase_labels_mapped": f"{mapped} of {labels}",
                "unmapped_phase_labels": {k: dict(sorted(v.items())) for k, v in sorted(self.unmapped.items())},
                "systems_without_registry": sorted(self.no_registry),
                "rows_with_phases_not_observed": len(self.not_observed)}


def evidence_class(row: dict) -> str:
    """ORCHID's evidence class of a row's value. A value this paper measured is experimental; a value it calculated is
    dft when the method names a first-principles calculation and model otherwise (CALPHAD, SGTE unary data, any
    other model). A cited value takes its class from the method printed for it; it stays unspecified when no method
    is printed, or when the method names both an experiment and a calculation (calculated from measured EMF)."""
    vt, method = row.get("value_type"), str(row.get("method") or "")
    if vt == "measured":
        return "experimental"
    dft, model = bool(DFT_METHOD.search(method)), bool(MODEL_METHOD.search(method))
    if vt == "calculated":
        return "dft" if dft else "model"
    if EXPERIMENT_METHOD.search(method):
        return "experimental" if not (dft or model) else "unspecified"
    return "dft" if dft else "model" if model else "unspecified"


def norm_label(label: str) -> str:
    return " ".join(str(label).split())


class PhaseRegistry:
    """The model phases of ORCHID's phase registry (phases/systems/<SYS>.json of an orchid-data checkout) and the
    user's mapping decisions ({SYSTEM: {label: {"model_phase": ..., ...}}}, the project's phase_map.json)."""

    def __init__(self, orchid_data: Path | None = None, decisions: dict | None = None):
        self.root = Path(orchid_data) if orchid_data else None
        self.decisions = {k.upper(): v for k, v in (decisions or {}).items()}
        self._systems: dict[str, dict | None] = {}

    def system(self, system: str) -> dict | None:
        """{"names": {TDB phase name}, "compounds": {composition key: [phase names]}, "paper_labels": {(doi, label):
        phase}, "labels": {label: {phases}}} or None without a registry. The paper labels are the ones the registry
        files under a phase (names of namespace "paper", "paper:<doi>:<label>")."""
        if system not in self._systems:
            f = self.root / "phases" / "systems" / f"{system}.json" if self.root else None
            if f is None or not f.exists():
                self._systems[system] = None
            else:
                names, compounds, paper_labels, labels = set(), {}, {}, {}
                for ph in json.loads(f.read_text(encoding="utf-8")).get("phases", []):
                    models = ph.get("models") or []
                    model_names = {str(m.get("phase_name", "")).upper() for m in models}
                    names |= model_names
                    preferred = str(ph.get("preferred_name") or "").upper()
                    if preferred in model_names:
                        for n in ph.get("names") or []:
                            if n.get("namespace") != "paper" or not n.get("label"):
                                continue
                            label = norm_label(n["label"])
                            doi = str(n.get("name", ""))[len("paper:"):-len(n["label"]) - 1].lower()
                            paper_labels[(doi, label)] = preferred
                            labels.setdefault(label, set()).add(preferred)
                    keys = {composition_key(m.get("composition") or {}) for m in models if m.get("stoichiometric")}
                    if models and all(m.get("stoichiometric") for m in models) and len(keys) == 1:
                        compounds.setdefault(keys.pop(), []).append(models[0]["phase_name"].upper())
                self._systems[system] = {"names": names, "compounds": compounds, "paper_labels": paper_labels,
                                         "labels": labels}
        return self._systems[system]

    def map(self, system: str, label: str, doi: str = "") -> str | None:
        reg = self.system(system)
        if reg is None:
            return None
        decided = (self.decisions.get(system) or {}).get(label)
        if decided:
            mp = str(decided["model_phase"] if isinstance(decided, dict) else decided).upper()
            return mp if mp in reg["names"] else None
        if mp := reg["paper_labels"].get((str(doi).strip().lower(), norm_label(label))):
            return mp
        key = re.sub(r"[\s-]+", "_", label.strip()).upper()
        for name in (key, STANDARD_NAMES.get(label.strip().lower())):
            if name and name in reg["names"]:
                return name
        if LIQUID_WORD.search(label) and "LIQUID" in reg["names"]:
            return "LIQUID"
        f = parse_formula(label)
        if f and sorted(f) == sorted(system.split("-")):
            hits = reg["compounds"].get(composition_key(f), [])
            if len(hits) == 1:
                return hits[0]
        hits = reg["labels"].get(norm_label(label), set())
        return next(iter(hits)) if len(hits) == 1 else None


def composition_key(c: dict) -> tuple:
    tot = sum(float(v) for v in c.values()) or 1.0
    return tuple(sorted((str(k).upper(), round(float(v) / tot, 4)) for k, v in c.items()))


class Gap(Exception):
    def __init__(self, code: str, text: str):
        super().__init__(text)
        self.code, self.text = code, text


def canon_unit(u: str) -> str:
    s = str(u or "").lower().replace("−", "-").replace("⁻¹", "-1").replace("^", "").replace("\u2103", "\u00b0c")
    return re.sub(r"[\s().·*]", "", s)


@dataclass(frozen=True)
class EnergyUnit:
    kj: float            # the numerator in kJ
    amount: str          # "mol" (basis from the paper), "atom" or "fu"
    per_kelvin: bool


def parse_energy_unit(u: str) -> EnergyUnit | None:
    """An energy or entropy unit as printed (kJ mol^-1, J/(mol K), cal/deg. mol., J/K mol, kJ/g-atom, eV/atom), or
    None when it is not one. Everything after a slash divides, as in J/mol K."""
    s = str(u or "").lower().replace("−", "-").replace("⁻¹", "-1").replace("^", "")
    s = s.replace("f.u.", "fu").replace("formula unit", "formula-unit")
    s = re.sub(r"\bmole? of atoms?\b", "mol-atom", s)
    s = re.sub(r"\bg[ .-]*atoms?\b", "g-atom", s)
    s = re.sub(r"[()\[\]·*.]", " ", s)
    s = re.sub(r"(-1)(?=[a-z°])", r"\1 ", s)                       # jmol-1k-1 -> jmol-1 k-1
    s = re.sub(r"\b(kj|kcal|cal|mj|ev|j)(?=mol|k\b|k-1|deg)", r"\1 ", s)   # jmol-1 -> j mol-1
    head, *rest = s.split("/")
    num, den = [], [t for part in rest for t in part.split()]
    for t in head.split():
        (den if t.endswith("-1") else num).append(t[:-2] if t.endswith("-1") else t)
    if len(num) != 1 or num[0] not in ENERGY_NUMERATOR:
        return None
    amounts = [AMOUNTS[t] for t in den if t in AMOUNTS]
    kelvins = [t for t in den if t in PER_KELVIN]
    if len(amounts) == 2 and "mol" in amounts and amounts != ["mol", "mol"]:   # mol f.u., mol atom
        den = [t for t in den if AMOUNTS.get(t) != "mol"]
        amounts.remove("mol")
    if len(amounts) != 1 or len(kelvins) > 1 or len(amounts) + len(kelvins) != len(den):
        return None
    if num[0] == "ev" and amounts[0] == "mol":
        return None
    return EnergyUnit(ENERGY_NUMERATOR[num[0]], amounts[0], bool(kelvins))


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
    m = re.fullmatch(r"(?:about|approx\.?|~)?\s*(-?\d+(?:\.\d+)?)\s*(K|°\s*K|°\s*C|º\s*C|deg\.?\s*C|C|\u2103)", s, re.I)
    if not m:
        raise Gap("temperature_unparsed", f"state.temperature_printed {printed!r} is not one number with K or °C")
    v, unit = float(m.group(1)), m.group(2).upper().replace(" ", "")
    if unit.endswith("C") or unit == "\u2103":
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
        if unit in ("°c", "c", "degc", "ºc", "\u2103"):
            return 1.0, 273.15, 1.0
        raise Gap("unit_unrecognised", f"unit {row.get('unit')!r} of a temperature is not K or °C")
    if code in ENERGY_PROPS + ENTROPY_PROPS + MOLAR_ENERGY_PROPS:
        eu = parse_energy_unit(row.get("unit"))
        molar = code in MOLAR_ENERGY_PROPS
        if eu is None or eu.per_kelvin != (code in ENTROPY_PROPS) or (molar and eu.amount != "mol"):
            raise Gap("unit_unrecognised", f"unit {row.get('unit')!r} is not one the export converts for {code}")
        scale = eu.kj * (1000.0 if code in ENTROPY_PROPS else 1.0)   # entropies go to J/mol-atom/K
        if molar or eu.amount == "atom":
            return scale, 0.0, 1.0
        basis = "per mole of formula unit" if eu.amount == "fu" else state.get("unit_basis")
        if basis == "per mole of atoms" or atoms == 1.0:   # a pure element: its mole is a mole of atoms
            return scale, 0.0, 1.0
        if basis == "per mole of formula unit":
            if not atoms:
                raise Gap("formula_unparsed", "per mole of formula unit needs the atoms of the formula; the phase "
                          "label is not a formula the export can count")
            return scale, 0.0, atoms
        raise Gap("unit_basis_unstated", "the paper does not say whether the energy is per mole of atoms or of "
                  "formula units (state.unit_basis); ORCHID takes kJ/mol-atom only with the basis stated")
    if code in PLAIN_UNITS:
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
    basis, raw = c.get("basis"), c.get("values") or {}
    if basis == "mass_percent":
        raise Gap("composition_mass_percent", f"{where} is printed in mass percent; the export does not convert it "
                  "(no atomic masses are read from outside the paper)")
    if basis == "formula":
        vals = {str(k).upper(): float(v) for k, v in raw.items()}
        tot = sum(vals.values())
        out = {k: v / tot for k, v in vals.items()}
    elif basis in ("atomic_percent", "mole_percent", "mole_fraction"):
        scale = 1.0 if basis == "mole_fraction" else 0.01
        out = components_to_elements({str(k): float(v) * scale for k, v in raw.items()}, where)
    else:
        raise Gap("composition_unconvertible", f"{where} has basis {basis!r}")
    return {k: round(v, 10) for k, v in out.items()}


def components_to_elements(fractions: dict[str, float], where: str) -> dict[str, float]:
    """Element mole fractions from fractions keyed by element, or by component as an oxide paper prints them
    (0.752 SiO2, 0.248 K2O). Components convert only when they make up the whole: with one left unprinted the
    export cannot tell which compound is the balance."""
    formulas = {k: parse_formula(k) for k in fractions}
    # "MN" is an element key written in capitals, not M and N; a component shows a lower-case letter or a count.
    if not any(f and len(f) > 1 and re.search(r"[a-z\d]", k) for k, f in formulas.items()):
        return {k.upper(): v for k, v in fractions.items()}
    if unparsed := [k for k, f in formulas.items() if not f]:
        raise Gap("composition_unparsed", f"{where} names {unparsed[0]!r}, which is not a formula")
    if abs(sum(fractions.values()) - 1.0) > 0.005:
        raise Gap("composition_partial_components", f"{where} prints components ({', '.join(fractions)}) that do not "
                  "add up to the whole; the export converts components to elements only when every one is printed")
    atoms: dict[str, float] = {}
    for k, x in fractions.items():
        for el, n in formulas[k].items():
            atoms[el] = atoms.get(el, 0.0) + x * n
    total = sum(atoms.values())
    return {el: a / total for el, a in atoms.items()}


def with_balance(c: dict[str, float], els: list[str]) -> tuple[dict[str, float], str | None]:
    """A printed composition names the minor elements ("Fe-0.95 at. pct Mn", "28.4 %at. Mn, 0.0 %at. Co"): an element
    printed as zero is not in the state, and the one element of the row's system left out is the balance."""
    c = {k: v for k, v in c.items() if v > 0}
    missing = [e for e in els if e not in c]
    if len(missing) == 1 and set(c) <= set(els) and sum(c.values()) < 1:
        return {**c, missing[0]: round(1.0 - sum(c.values()), 10)}, missing[0]
    return c, None


def composition(state: dict, phases: list[str], code: str,
                els: list[str]) -> tuple[dict | None, list[dict], str | None]:
    overall, balance = None, None
    if isinstance(state.get("composition"), dict):
        overall, balance = with_balance(mole_fractions(state["composition"], "state.composition"), els)
    elif code.split("_")[0] in ("HM", "GM", "SM", "LATTICE") and phases and len(phases) == 1 \
            and (f := parse_formula(phases[0])) and sorted(f) == els:
        # a compound: its stoichiometry
        overall = mole_fractions({"basis": "formula", "values": f}, "the phase formula")
    pcs = [{"phase": pc["phase"], "composition": mole_fractions(pc, f"state.phase_compositions[{i}]")}
           for i, pc in enumerate(state.get("phase_compositions") or [])]
    return overall, pcs, balance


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


def parse_value(v: str, decimal_point: bool) -> float:
    """The row's value as a number. A comma between groups of three digits is a thousands comma only in a paper
    that prints its decimals with a point; otherwise 42,863 could as well be 42.863."""
    s = str(v).strip().replace("\u2212", "-")
    if "," in s and decimal_point and THOUSANDS.match(s):
        s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        why = " (a decimal or a thousands comma: the paper prints no decimal point to tell)" if "," in s else ""
        raise Gap("value_not_a_number", f"value {v!r} is not a single number{why}") from None


def convert_row(row: dict, contributor: dict, decimal_point: bool = True,
                registry: PhaseRegistry | None = None) -> tuple[dict, list[str]]:
    """One ORCHID record from one row, and warnings. Raises Gap for the first thing the row lacks."""
    code = row["property_code"]
    warns: list[str] = []
    if row.get("value_type") not in ("measured", "calculated", "cited"):
        raise Gap("value_type_not_exportable", f"value_type {row.get('value_type')!r} is not a value of a state")
    if row.get("figure") and row.get("value_type") == "cited":
        raise Gap("figure_value_cited", "a value read off a figure that shows another study's data is taken from "
                  "that study's own paper, never from the figure that reprints it")
    state = row.get("state")
    if not isinstance(state, dict):
        raise Gap("no_state", "the row has no state (temperature, composition, reference state, unit basis)")
    in_state = code in STATE_PROPS
    value = None if in_state else parse_value(row.get("value"), decimal_point)
    phases = [str(p) for p in (row.get("phases") or []) if str(p).strip()]
    if not phases:
        raise Gap("no_phase", "the row names no phase; ORCHID needs the phase(s) of the state as printed")
    if bad := [p for p in phases if COMPOSITION_LABEL.search(p)]:
        raise Gap("phase_is_a_composition", f"{bad[0]!r} is a sample composition, not a phase; the phase it was "
                  "measured in is named in phases and the composition goes in state.composition")
    els = system_of(row)
    overall, pcs, balance = composition(state, phases, code, els)
    if overall:
        els = sorted(e for e, x in overall.items() if x > 0)   # the record's own system is the state's
    if balance:
        warns.append(f"{balance} is the balance of the printed composition ({state['composition'].get('printed', '')})")
    atoms = None
    if len(phases) == 1 and (f := parse_formula(phases[0])):
        atoms = sum(f.values())
    if in_state:
        scale, offset, divisor, release = 1.0, 0.0, 1.0, None
    else:
        scale, offset, divisor = convert_value(code, row, state, atoms)
        release = round(value * scale / divisor + offset, 10)
    st: dict = {}
    system = "-".join(els)
    if registry is not None:
        st["phases"] = []
        for p in phases:
            mp = registry.map(system, p, str(row.get("doi") or ""))
            st["phases"].append({"label": p, **({"model_phase": mp} if mp else {})})
    else:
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
        # ORCHID's validator refuses one phase for any transition of an alloy, a magnetic one included
        raise Gap("reaction_phases", "a reaction or transition needs the phases taking part, also a magnetic or "
                  "structural one of one substance (Mn3Ga (ferromagnetic) and Mn3Ga (paramagnetic))")
    if code in TEMPERATURE_PROPS and len(els) >= 2 and sorted(p.strip().upper() for p in phases) == els:
        raise Gap("phases_are_elements", "the phases are the system's elements, not the phases taking part in the "
                  "transition; ORCHID would read them as the pure elements")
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
        "contribution_type": "B", "system": system, "property": code, "value": release,
        "unit": RELEASE_UNIT[code], "value_printed": str(row.get("value_printed", "")),
        "unit_printed": row.get("unit", ""),
        "state": st,
        "evidence_class": evidence_class(row),
        "provenance": prov, "contributor": contributor, "licence_consent": "CC-BY-4.0"}
    if rec["unit"] is None:
        del rec["unit"]
    if in_state:
        del rec["value"]
    method = str(row.get("method") or "").strip()
    if method and method.lower() != "not stated":
        rec["method"] = {"kind": method}
    sigma = first_number(str(row.get("uncertainty_printed") or ""))
    if sigma and in_state:
        warns.append(f"the printed uncertainty {row.get('uncertainty_printed')!r} of a composition is not carried; "
                     "ORCHID takes a composition's uncertainty as sigma_composition, which the export does not fill")
    elif sigma:
        s = abs(float(sigma)) * scale / divisor
        kind = str(row.get("uncertainty_meaning") or "not stated")
        rec["uncertainty"] = {"sigma_printed": {"value": round(s, 10), "kind": kind}}
    return rec, warns


def export_rows(rows: list[dict], contributor: dict, registry: PhaseRegistry | None = None) -> Report:
    """Convert settled rows. A row without a property code is counted, not reported; a row with one is converted or
    listed with the reasons it could not be. With a registry every phase label gets its model phase where one is
    known, and the labels left unmapped are counted by system."""
    rep = Report()
    kept: dict[tuple, tuple[int, dict]] = {}   # one ORCHID datum per paper: the same value and state printed twice
    point = {r.get("paper") for r in rows if re.search(r"\d\.\d", f"{r.get('value', '')} {r.get('value_printed', '')}")}
    for row in rows:
        st = row.get("state") if isinstance(row.get("state"), dict) else {}
        if st.get("phases_not_observed"):
            rep.not_observed.append({"paper": row.get("paper"), "ledger_id": row.get("ledger_id"),
                                     "row": row.get("row"), "system": row.get("system"), "phases": row.get("phases"),
                                     "phases_not_observed": st["phases_not_observed"],
                                     "temperature_printed": st.get("temperature_printed")})
        code = row.get("property_code")
        if code is None:
            rep.without_property_code += 1
            continue
        if code == "NONE":
            rep.not_a_state_value += 1
            rep.uncoded.append({k: row.get(k) for k in UNCODED_KEYS})
            continue
        where = {"paper": row.get("paper"), "ledger_id": row.get("ledger_id"), "row": row.get("row"),
                 "property_code": code}
        if code not in RELEASE_UNIT:
            rep.skipped.append({**where, "reasons": [{"code": "property_not_exportable",
                                                      "text": f"{code} is not a contributable ORCHID property"}]})
            continue
        try:
            rec, warns = convert_row(row, contributor, row.get("paper") in point, registry)
        except Gap as g:
            rep.skipped.append({**where, "reasons": [{"code": g.code, "text": g.text}]})
            continue
        if registry is not None:
            if registry.system(rec["system"]) is None:
                rep.no_registry.add(rec["system"])
            else:
                for p in rec["state"]["phases"]:
                    if not p.get("model_phase"):
                        n = rep.unmapped.setdefault(rec["system"], {})
                        n[p["label"]] = n.get(p["label"], 0) + 1
        if row.get("figure"):
            rep.figure_values.append({**where, "figure": row["figure"], "record": rec})
            continue
        key = datum_key(rec)
        if key in kept:
            i, first = kept[key]
            # a table row is the paper's own record of the value; keep it before a sentence that repeats it
            if "table" in rec["provenance"] and "table" not in rep.records[i]["provenance"]:
                rep.records[i], kept[key] = rec, (i, where)
                rep.warnings = [w for w in rep.warnings
                                if w["row"] != first["row"] or w["ledger_id"] != first["ledger_id"]]
                rep.warnings += [{**where, "text": w} for w in warns]
                where, first = first, where
            rep.skipped.append({**where, "reasons": [{"code": "same_datum", "text": (
                f"the same value and state as row {first['row']} of the paper, which is exported; "
                "ORCHID takes one record per datum")}]})
            continue
        kept[key] = (len(rep.records), where)
        rep.records.append(rec)
        rep.warnings += [{**where, "text": w} for w in warns]
    return rep


def datum_key(rec: dict) -> tuple:
    """What ORCHID's validator counts as one datum (orchid_contrib.dup_key): system, property, value, temperature,
    phase labels, paper and compositions."""
    st = rec["state"]
    comp = json.dumps({k: round(v, 4) for k, v in sorted((st.get("overall_composition") or {}).items())})
    pcs = json.dumps(sorted(json.dumps({k: round(v, 4) for k, v in sorted(pc["composition"].items())})
                            for pc in st.get("phase_compositions") or []))
    return (rec["system"], rec["property"], round(rec.get("value") or 0.0, 6), round(st.get("temperature_K") or 0.0, 2),
            tuple(sorted(p["label"] for p in st["phases"])), rec["provenance"]["doi"].lower(), comp, pcs)


def load_decisions(path: Path) -> dict:
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def record_decisions(path: Path, system: str, labels: list[str], model_phase: str, by: str, words: str) -> int:
    """Write the user's mapping of printed labels to a model phase into phase_map.json; returns the labels decided
    for the system. A label decided again takes the new decision; the old one is kept under `superseded`."""
    from datetime import datetime, timezone
    data = load_decisions(path)
    sysmap = data.setdefault(system, {})
    when = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for label in labels:
        new = {"model_phase": model_phase, "by": by, "words": words, "at": when}
        if label in sysmap:
            old = sysmap[label]
            new["superseded"] = [*old.pop("superseded", []), old]
        sysmap[label] = new
    Path(path).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return len(sysmap)


def export_file(path: Path, contributor: dict, registry: PhaseRegistry | None = None) -> Report:
    rows = [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]
    return export_rows(rows, contributor, registry)


def write(report: Report, out_dir: Path, stem: str) -> dict:
    """<stem>.json (the records, for orchid_contrib.py validate), <stem>_not_exported.jsonl, <stem>_figure_values.jsonl
    (values read off figures, held until ORCHID takes them), <stem>_uncoded.jsonl (the NONE rows, candidates for new
    codes) and <stem>_report.json."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{stem}.json").write_text(json.dumps({"records": report.records}, indent=1, ensure_ascii=False),
                                          encoding="utf-8")
    (out_dir / f"{stem}_not_exported.jsonl").write_text(
        "".join(json.dumps(s, ensure_ascii=False) + "\n" for s in report.skipped), encoding="utf-8", newline="\n")
    (out_dir / f"{stem}_figure_values.jsonl").write_text(
        "".join(json.dumps(s, ensure_ascii=False) + "\n" for s in report.figure_values), encoding="utf-8", newline="\n")
    (out_dir / f"{stem}_uncoded.jsonl").write_text(
        "".join(json.dumps(u, ensure_ascii=False) + "\n" for u in report.uncoded), encoding="utf-8", newline="\n")
    (out_dir / f"{stem}_report.json").write_text(json.dumps(
        {**report.summary(), "phases_not_observed": report.not_observed, "warning_list": report.warnings},
        indent=1, ensure_ascii=False), encoding="utf-8")
    return {"records": str(out_dir / f"{stem}.json"), **report.summary()}
