"""Check the extracted rows against the PDFs in this folder.

This file also runs on its own as check_rows.py in a plain extraction folder, so it imports nothing from parallax.
Ported from the checker of the first two-reader workflow (the "station" check_rows.py, 2026-12-02); `main` also takes the folder and, for a PDF kept elsewhere, the
folder that holds it.

    python check_rows.py              all rows in output/, and misprints.jsonl
    python check_rows.py FILE.jsonl   one file
    python check_rows.py --misprints misprints_batch2.jsonl [FILE.jsonl ...]   a batch's misprints, and its files

ERROR lines must be fixed. WARN lines point at tables, figures and pages without a row, flat exponents, and rows whose
page is missing from image_checked; each needs a fix or a reason in PROGRESS.md. Needs pymupdf. The row rules are those of the HEC extraction, with four checks added after the
REE run (2026-11-30): a value_printed must be printed on its page; a value and its uncertainty never share a cell; an
uncertainty printed next to a value must be in the row; every misprint in misprints.jsonl must quote the PDF.
"""
import csv
import json
import math
import re
import sys
from pathlib import Path

import pymupdf

HERE = Path(__file__).resolve().parent
KINDS = ("unit_conversion", "derivation", "figure_reading", "misprint_corrected")
TYPES = ("measured", "calculated", "assessed_parameter", "dataset_used", "cited", "sample", "method_detail", "other")
TOPICS = ("phase_formation", "phase_boundary", "miscibility_gap", "transformation", "ordering", "melting", "lattice_parameter",
          "composition", "enthalpy_of_formation", "enthalpy_increment", "heat_capacity", "entropy", "activity_or_vapor",
          "thermal_transport", "electrical", "mechanical", "density_or_microstructure", "diffusion", "synthesis", "method",
          "thermal_expansion", "calculation", "solution_enthalpy", "gibbs_energy", "solubility", "surface_energetics", "other")
REQUIRED = ("paper", "ledger_id", "row", "system", "value_type", "topic", "quantity", "value", "location", "image_checked")
# Present on every row, "not stated" when the paper prints none; uncertainty_printed may be empty then. A reader who
# leaves them out has not looked for an uncertainty at all (O149, round 9).
UNCERTAINTY = ("uncertainty", "uncertainty_meaning")
FIELDS = REQUIRED + ("doi", "phases", "conditions", "unit", "uncertainty", "uncertainty_meaning", "method", "source", "quote",
                     "value_printed", "uncertainty_printed", "resolution", "note", "difference", "quote_unusable",
                     "property_code", "state", "figure")
# The thermodynamic state of a value, as ORCHID defines it (contributions/SCHEMA.md of orchid-data): the property code,
# and in `state` the temperature, pressure, composition, reference state, reaction and the basis of the unit. A reader
# writes what the paper prints; parallax.orchid_export converts it and lists what the paper does not give.
PROPERTY_CODES = ("INVARIANT_TEMPERATURE", "TRANSITION_TEMPERATURE", "PHASE_COMPOSITION", "PHASE_ASSEMBLAGE", "HM_FORM",
                  "GM_FORM", "SM_FORM", "HM_MIX", "GM_MIX", "SM_MIX", "PARTIAL_ENTHALPY", "CHEMICAL_POTENTIAL", "CPM",
                  "SM", "HEAT_CONTENT", "TRANSITION_ENTHALPY", "ACTIVITY", "ACTIVITY_COEFFICIENT", "EMF", "VAPOR_PRESSURE",
                  "LATTICE_A", "LATTICE_B", "LATTICE_C", "LATTICE_ALPHA", "LATTICE_BETA", "LATTICE_GAMMA", "MOLAR_VOLUME",
                  "BULK_MODULUS", "NONE")
STATE_KEYS = ("temperature_printed", "pressure_printed", "composition", "phase_compositions", "reference_state",
              "reaction", "unit_basis", "phases_not_observed")
# A value read off a figure (a data point, a point on a measured curve) carries `figure`: which figure, where on the
# other axis it was read, how, and the reading uncertainty in the row's unit. A digitised reading also keeps the
# axis calibration and the pixel, so the value can be redone.
FIGURE_HOW = ("digitised", "by eye")
# "other" is a point the paper gives no origin for (no legend, no reference); its note says so. "calculated" is a
# marker the paper plots from its own calculation (first-principles points, a fitted exchange constant per sample);
# a calculated curve is still not read. Before this, such markers went in as measured.
FIGURE_TYPES = ("measured", "calculated", "cited", "other")
# "Fe-0.95 at. pct Mn", "28.4 %at. Mn": a sample composition written where its phase belongs.
COMPOSITION_LABEL = re.compile(r"(?i)\d\s*(?:%|at\.?\s*(?:pct|%)|wt\.?|mol\.?\s*%|pct)|^\s*[A-Z][a-z]?\s*-\s*\d")
TRANSITION_CODES = ("TRANSITION_TEMPERATURE", "INVARIANT_TEMPERATURE")
# mole_percent is mol% as printed, keyed by element or by component (75.2 mol% SiO2 in an oxide melt).
COMPOSITION_BASES = ("mole_fraction", "mole_percent", "atomic_percent", "mass_percent", "formula")
UNIT_BASES = ("per mole of atoms", "per mole of formula unit", "not stated")
TRANSITION_KINDS = ("eutectic", "peritectic", "monotectic", "syntectic", "eutectoid", "peritectoid", "monotectoid",
                    "quasi-peritectic", "congruent melting", "congruent transformation", "polymorphic", "magnetic",
                    "order-disorder", "critical point", "metatectic/catatectic", "other")
STATE_NEEDED = ("HM_FORM", "GM_FORM", "SM_FORM", "HM_MIX", "GM_MIX", "SM_MIX", "PARTIAL_ENTHALPY", "CHEMICAL_POTENTIAL",
                "CPM", "SM", "HEAT_CONTENT", "TRANSITION_ENTHALPY", "ACTIVITY", "ACTIVITY_COEFFICIENT", "EMF",
                "VAPOR_PRESSURE", "PHASE_COMPOSITION", "LATTICE_A", "LATTICE_B", "LATTICE_C", "LATTICE_ALPHA",
                "LATTICE_BETA", "LATTICE_GAMMA", "MOLAR_VOLUME", "BULK_MODULUS")
# A thin or no-break space between two digits is a thousands or digit-group gap of the typesetter (2.812 8, 2 391.4),
# not a break between two numbers; closing it for quote, page and paper alike keeps the verbatim match and lets the
# value (2.8128) be found in the quote.
DIGIT_GAP = re.compile(r"(?<=\d)[\u00a0\u2005\u2006\u2008\u2009\u200a\u202f](?=\d)")
# Some text layers put an ordinary space after the decimal point of a table number ("6. 571", "31. 59", O123). Only one
# to three digits before the point, so a year that ends a sentence ("in 1985. 3 samples") stays apart.
DECIMAL_GAP = re.compile(r"(?<![\d.])(\d{1,3}\.) (?=\d)")
squash = lambda s: re.sub(r"\s+", " ", DECIMAL_GAP.sub(r"\1", DIGIT_GAP.sub("", s or ""))).strip()
numbers = lambda s: re.findall(r"\d+(?:[.,]\d+)?", str(s))
DECIMAL_COLON = re.compile(r"(\d):(\d)")
# An OCR text layer can give a zero as the letter O ("8OO0C" for 800 °C, O098). A capital O between digits is read back
# as 0 when a number is looked up. A run after a letter is a formula (Al2O3) and stays as it is, and so does an O or o
# after the last digit: old scans print the degree sign as o ("25oC" is 25 °C), and reading it as 0 would pass 250.
OCR_ZERO = re.compile(r"(?<![A-Za-z])\d[\dO]*O[\dO]*\d")


def ocr_zeros(s):
    return OCR_ZERO.sub(lambda m: m.group(0).replace("O", "0"), s)


# The label cell of a cycle-table line (rule 172), written after a semicolon in value, as in "...; dH(4) = dH_DS(AO)". The
# text layer gives it apart from the reaction cell, so its digits are looked for on the page, not in the quote.
LABEL_CELL = re.compile(r";\s*(?:Δ|d|D)H[^;]*$")
MAX_PIECES, MIN_PIECE, MIN_LAST, MAX_SPAN = 6, 8, 4, 4000


# A prompt may narrow what a reading holds. The mark sits in the prompt's first lines, so the copy a packet keeps
# says which protocol its reading follows, whatever the project's prompt becomes later.
SCOPE_MARK = re.compile(r"<!--\s*parallax scope:\s*([a-z_]+)\s*-->")
ORCHID_ENTRIES = "orchid_entries"
# Calorimetric values an assessment needs that ORCHID has no code for: solution, drop solution, reaction and
# combustion enthalpies, formation from compounds. In the short protocol they carry property_code NONE. So do an
# entropy increment S(T) - S(Tref) and a mean specific heat over a range: coded SM or CPM they would enter ORCHID as
# wrong absolute values, and dropping them loses energetic data. And a reaction Gibbs energy other than formation,
# or an equilibrium constant (topic gibbs_energy). And the surface energetics of a fine-grained phase (topic
# surface_energetics): surface and interface (grain-boundary) energies and enthalpies, the excess enthalpy of a
# nanophase over its bulk, surface free energy and entropy, surface stress and tension, water adsorption and
# immersion enthalpies, crossover sizes, and the surface and interface areas, sizes, water contents and contact or
# dihedral angles these are derived from, which shift a nanophase's stability. An enthalpy increment from a reference
# other than 298.15 K (H(T) - H(0 K), a tabulated dH/RT) is NONE with topic enthalpy_increment: HEAT_CONTENT means
# H(T) - H(298.15 K) and the export carries no other reference.
UNCODED_ENTRY_TOPICS = ("solution_enthalpy", "enthalpy_of_formation", "entropy", "heat_capacity", "enthalpy_increment",
                        "gibbs_energy", "surface_energetics")
INCREMENT_TOPICS = ("entropy", "heat_capacity", "enthalpy_increment")
PRINTED_ON = re.compile(r"\s*\(p\.\s*(\d+)\)\s*$")
# The order of work (Michael, 2026-12-07): 1 what an assessment needs, settled before anything else; 2 material
# properties that cross-check thermodynamic results; 3 adjacent information, still read, sorted last.
ASSESSMENT_TOPICS = ("phase_formation", "phase_boundary", "miscibility_gap", "transformation", "ordering", "melting",
                     "enthalpy_of_formation", "enthalpy_increment", "heat_capacity", "entropy", "activity_or_vapor",
                     "solution_enthalpy", "gibbs_energy", "solubility", "surface_energetics")
CROSS_CHECK_TOPICS = ("lattice_parameter", "density_or_microstructure", "mechanical", "thermal_expansion")
CROSS_CHECK_CODES = ("LATTICE_A", "LATTICE_B", "LATTICE_C", "LATTICE_ALPHA", "LATTICE_BETA", "LATTICE_GAMMA",
                     "MOLAR_VOLUME", "BULK_MODULUS")
# Inside the cross-check topics these are adjacent information, not a check on a thermodynamic result.
ADJACENT_WORDS = re.compile(r"(?i)hardness|grain|toughness|strength|porosity|particle size|crystallite")
SETTINGS_TYPES = ("sample", "method_detail")


def prompt_scope(text):
    m = SCOPE_MARK.search(text[:400])
    return m.group(1) if m else None


def scope_problems(r, scope):
    """What keeps a row out of a narrowed reading. The short protocol holds what an assessment needs: values with
    an ORCHID code, and the calorimetric values ORCHID has no code for (code NONE with one of a few topics)."""
    if scope != ORCHID_ENTRIES:
        return []
    code = r.get("property_code")
    if code in (None, ""):
        return ["this protocol holds assessment values only: give the row its ORCHID property_code, or NONE for a "
                "solution, drop solution, reaction or combustion enthalpy, a formation value from compounds, a "
                "reaction Gibbs energy or equilibrium constant, or a surface energetics value; delete the row if the "
                "value is none of these"]
    if code == "NONE" and (r.get("topic") not in UNCODED_ENTRY_TOPICS or r.get("value_type") in SETTINGS_TYPES):
        return ["property_code NONE is only for a calorimetric value ORCHID has no code for (topic solution_enthalpy "
                "or enthalpy_of_formation, a reaction Gibbs energy or equilibrium constant with topic gibbs_energy, "
                "an entropy increment or mean specific heat with topic entropy or heat_capacity, an enthalpy "
                "increment from a reference other than 298.15 K with topic enthalpy_increment, or a surface or "
                "interface energetics value (or the area, size, water content or angle behind one) with topic "
                "surface_energetics; never a sample or "
                "method_detail row); delete the row if the value is not one (what an entry needs from it goes in "
                "that entry's method, conditions, state or uncertainty)"]
    if code == "NONE" and r.get("topic") in INCREMENT_TOPICS:
        st = r.get("state")
        tp = str(st.get("temperature_printed") or "").strip() if isinstance(st, dict) else ""
        # A value cited from another article may truly come without its range; this paper's own may not.
        if not tp or (tp.lower() == "not printed" and r.get("value_type") != "cited"):
            return ["an entropy, increment, mean specific heat or heat-capacity parameter with property_code NONE "
                    "carries its temperature range in state.temperature_printed, reference temperature included, as "
                    "printed (e.g. '1200 to 2500 K'); a range printed on another page names it at the end "
                    "('1.2 to 4.5 K (p.2)')"]
    return []


def priority(r):
    """Michael's order of work for one row. Decided from the reader's own labels, so the two readers never have to
    agree on it and settled files from before the tiers get one too."""
    if r.get("value_type") in SETTINGS_TYPES:
        return 3
    code = r.get("property_code")
    if code in CROSS_CHECK_CODES:
        return 2
    if code not in (None, "", "NONE"):
        return 1
    topic = r.get("topic")
    if topic in ASSESSMENT_TOPICS:
        return 1
    if topic in CROSS_CHECK_TOPICS:
        return 3 if ADJACENT_WORDS.search(str(r.get("quantity", ""))) else 2
    return 3


def letters(s):
    idx = [i for i, c in enumerate(s) if c.isalpha() and c.isascii()]
    return "".join(s[i].lower() for i in idx), idx


def anchored(q, raw):
    """Places where the quote's letters occur in reading order; symbols and digits may decode differently."""
    ql, _ = letters(q)
    tl, tidx = letters(raw)
    found = []
    if len(ql) < 20:
        return found
    for first in [m.start() for m in re.finditer(re.escape(ql[:MIN_PIECE]), tl)][:50]:
        pieces, start, pos = [], 0, first
        while start < len(ql) and len(pieces) < MAX_PIECES:
            rest = len(ql) - start
            need = min(MIN_LAST if rest < MIN_PIECE else MIN_PIECE, rest)
            at = tl.find(ql[start:start + need], pos)
            if at < 0 or tidx[at] - tidx[first] > MAX_SPAN:
                break
            n = need
            while start + n < len(ql) and at + n < len(tl) and tl[at + n] == ql[start + n]:
                n += 1
            pieces.append((at, n))
            start, pos = start + n, at + n
        if start == len(ql):
            a, b = tidx[pieces[0][0]], tidx[pieces[-1][0] + pieces[-1][1] - 1]
            found.append(raw[max(0, a - 40): b + 40])
    return found


def difference_problems(d, q):
    if not isinstance(d, dict):
        return ["difference must be a record (printed, kind, why, method)"]
    out = []
    if d.get("kind") not in KINDS:
        out.append(f"difference kind must be one of {', '.join(KINDS)}")
    if d.get("kind") == "figure_reading":
        out.append("a value read off a figure carries the figure field, not a difference")
    if not str(d.get("why", "")).strip():
        out.append("difference without a reason")
    if d.get("kind") in ("unit_conversion", "derivation") and not str(d.get("method", "")).strip():
        out.append("conversion or derivation without the method to redo it")
    printed = str(d.get("printed", "")).strip()
    if not printed:
        out.append("difference without the printed value")
    elif q:
        out += [f"printed number {n} not in quote" for n in numbers(printed) if n not in q]
    return out


def page_of(location):
    m = re.match(r"\s*p\.?\s*(\d+)", str(location))
    return int(m.group(1)) if m else None


def row_problems(r, rec, paper, carried=None):
    out = [f"missing {k}" for k in REQUIRED if r.get(k) in (None, "")]
    out += [f"missing {k} (write 'not stated' when the paper prints none)" for k in UNCERTAINTY
            if r.get(k) in (None, "")]
    if r.get("uncertainty_printed") is None:
        out.append("missing uncertainty_printed (leave it empty when the page prints none)")
    out += [f"unknown field {k}" for k in r if k not in FIELDS]
    if r.get("value_type") not in TYPES:
        out.append(f"value_type {r.get('value_type')!r} not one of {', '.join(TYPES)}")
    if r.get("topic") not in TOPICS:
        out.append(f"topic {r.get('topic')!r} not one of {', '.join(TOPICS)}")
    if r.get("ledger_id") != rec["ledger_id"]:
        out.append(f"ledger_id should be {rec['ledger_id']}")
    if (r.get("doi") or "") != rec["doi"]:
        out.append(f"doi should be {rec['doi']!r}")
    pg = page_of(r.get("location"))
    if pg is None:
        out.append("location must start with the PDF page, e.g. p.4")
    elif not 1 <= pg <= len(paper["pages"]):
        out.append(f"p.{pg} does not exist, the PDF has {len(paper['pages'])} pages")
    if r.get("value_type") == "cited":
        src = str(r.get("source", "")).strip()
        if src.lower() in ("", "this work"):
            out.append("cited without the cited work in source")
        elif not re.search(r"\[\d+|\b(1[89]|20)\d\d\b", src):
            out.append("source of a cited value needs the reference number as printed, or the authors and year")
    if r.get("value_type") == "measured" and str(r.get("source", "")).strip().lower() != "this work":
        out.append("measured means this work; use cited for another work's value")
    q, value = squash(r.get("quote")), str(r.get("value", ""))
    read = "figure" in r
    if read:
        out += figure_problems(r)
    figure = value == "figure only" or read   # a quote of a figure is its caption, which does not print the value
    if r.get("quote_unusable"):
        # A figure prints no value, so a scan's figure row has only the caption it could not quote.
        if not figure and not str(r.get("value_printed", "")).strip():
            out.append("quote_unusable without value_printed from the page image")
        if len(str(r["quote_unusable"]).strip()) < 30:
            out.append("quote_unusable needs the reason in words (what the text shows instead)")
        return out, "image"
    if not q:
        return out + ["no quote"], "none"
    tier, where = "verbatim", q
    if q not in paper["raw"]:
        windows = anchored(q, paper["raw"])
        if not windows:
            return out + ["quote not found in the PDF text; copy it from text/, do not retype it"], "none"
        wanted = [] if figure else numbers(value)
        where = next((w for w in windows if all(n in w for n in wanted)), windows[0])
        tier = "letters"
    where = ocr_zeros(DECIMAL_COLON.sub(r"\1.\2", where))
    if "difference" in r:
        out += difference_problems(r["difference"], where)
    elif not figure:
        label = LABEL_CELL.search(value)
        main = value[:label.start()] if label else value
        out += [f"number {n} not in the quote" for n in numbers(main) if n not in where]
        if label:
            out += label_problems(label.group(0), paper, pg)
        if not numbers(value) and letters(value)[0] and letters(value)[0] not in letters(where)[0]:
            out.append("the words of value are not in the quote; copy the paper's own words")
    if not figure and r.get("value_type") in ("measured", "calculated", "cited") and not str(r.get("value_printed", "")).strip():
        out.append("value_printed (from the page image) is empty")
    if not read:
        out += printed_problems(r, paper, pg, carried)
    out += state_problems(r, paper, pg, where)
    return out, tier


def digitised(cal):
    """The value a digitised reading gives: the pixel on the row's axis, through the two calibration ticks of that
    axis, linear or logarithmic. None when the calibration is not complete."""
    try:
        axis = cal.get("axis", "y")
        ticks = cal[f"{axis}_axis"]
        (p1, v1), (p2, v2) = ticks
        px = cal["pixel"][0 if axis == "x" else 1]
        log = bool(cal.get(f"log_{axis}"))
        if log:
            if v1 <= 0 or v2 <= 0:
                return None
            v1, v2 = math.log10(v1), math.log10(v2)
        v = v1 + (px - p1) * (v2 - v1) / (p2 - p1)
        return 10 ** v if log else v
    except (KeyError, TypeError, ValueError, ZeroDivisionError, IndexError, AttributeError):
        return None


def decimals(s):
    m = re.search(r"\.(\d+)", s)
    return len(m.group(1)) if m else 0


def figure_problems(r):
    f = r.get("figure")
    if not isinstance(f, dict):
        return ["figure must be an object: figure, at, how, reading_uncertainty (and calibration when digitised)"]
    out = []
    name = str(f.get("figure", "")).strip()
    if not re.match(r"(?i)fig", name):
        out.append("figure.figure names the figure as printed (Fig. 6, Fig. 2b)")
    elif "fig" not in str(r.get("location", "")).lower() or not all(
            n in str(r.get("location", "")) for n in numbers(name)):
        out.append(f"location must name {name}")
    if not str(f.get("at", "")).strip():
        out.append("figure.at gives where on the other axis the value was read, with its unit (T = 450 K)")
    u = f.get("reading_uncertainty")
    if not isinstance(u, (int, float)) or isinstance(u, bool) or u <= 0:
        out.append("figure.reading_uncertainty is a positive number in the row's unit")
    if f.get("how") not in FIGURE_HOW:
        out.append(f"figure.how is one of {', '.join(FIGURE_HOW)}")
    if r.get("value_type") not in FIGURE_TYPES:
        out.append("a figure is read for measured data (this work), calculated markers (this work's calculation, "
                   "named in method), cited data (another work, named in source) or other (origin not given by the "
                   "paper, said in note); a calculated curve is not read")
    elif r.get("value_type") == "other" and not str(r.get("note", "")).strip():
        out.append("a figure point of value_type other says in note why its origin is not given")
    elif r.get("value_type") == "calculated" and not str(r.get("method", "")).strip():
        out.append("a calculated figure point names the calculation in method (DFT code and functional, model, fit)")
    value = str(r.get("value", "")).replace("\u2212", "-")
    try:
        v = float(value)
    except ValueError:
        return out + ["value of a figure reading is one number"]
    if f.get("how") == "digitised":
        cal = f.get("calibration")
        got = digitised(cal) if isinstance(cal, dict) else None
        if got is None:
            out.append("a digitised reading keeps its calibration: x_axis and y_axis as two [pixel, value] ticks "
                       "each, pixel [x, y], axis (x or y), and page, zoom, clip of the image")
        elif abs(round(got, decimals(value)) - v) > 0.51 * 10 ** -decimals(value):
            out.append(f"value {value} is not what the calibration gives ({got:.6g}); redo the reading")
    return out


def _composition_problems(c, where):
    if not isinstance(c, dict) or c.get("basis") not in COMPOSITION_BASES:
        return [f"{where} needs basis, one of {', '.join(COMPOSITION_BASES)}"]
    vals = c.get("values")
    out = []
    if not isinstance(vals, dict) or not vals:
        out.append(f"{where}.values must be an object {{ELEMENT or COMPONENT: number}}")
    else:
        for el, v in vals.items():
            if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0:
                out.append(f"{where}.values.{el} must be a number as printed, not negative")
    return out


def state_problems(r, paper, pg, q):
    """Checks on the thermodynamic state a row carries: the property code, the state object and the digits it prints.
    Nothing here is required; the WARN lines of the checker say where a state is missing."""
    out = []
    code = r.get("property_code")
    if code is not None and code not in PROPERTY_CODES:
        out.append(f"property_code {code!r} not one of {', '.join(PROPERTY_CODES)}")
    st = r.get("state")
    if st is None:
        return out
    if not isinstance(st, dict):
        return out + ["state must be an object"]
    out += [f"unknown state field {k}" for k in st if k not in STATE_KEYS]
    nob = st.get("phases_not_observed")
    if nob is not None and not (isinstance(nob, list) and nob and all(isinstance(x, str) and x.strip() for x in nob)):
        out.append("state.phases_not_observed is a list of the phases looked for and not found, as printed")
    if "figure" in r:   # numbers of the state were read off the figure too
        q = q + " " + str((r.get("figure") or {}).get("at", "") if isinstance(r.get("figure"), dict) else "")
    q = ocr_zeros(q)
    page = (ocr_zeros(DECIMAL_COLON.sub(r"\1.\2", squash(paper["pages"][pg - 1])))
            if pg and 1 <= pg <= len(paper["pages"]) else "")
    for k in ("temperature_printed", "pressure_printed"):
        v = st.get(k)
        if v is None:
            continue
        if not isinstance(v, str) or not v.strip():
            out.append(f"state.{k} is the text as printed, or 'not printed'")
        elif v.strip().lower() != "not printed":
            # A state printed on another page than the value names that page at its end: "1.2 to 4.5 K (p.2)".
            at = PRINTED_ON.search(v)
            wp, wpage = pg, page
            if at:
                wp = int(at.group(1))
                wpage = (ocr_zeros(DECIMAL_COLON.sub(r"\1.\2", squash(paper["pages"][wp - 1])))
                         if 1 <= wp <= len(paper["pages"]) else "")
                if not wpage:
                    out.append(f"state.{k} names p.{wp}, which the paper does not have")
                v = v[:at.start()]
            if len(wpage) >= 200:
                flat = wpage.replace(" ", "")
                for n in numbers(v):
                    if (wp != pg or n not in q) and n not in wpage and n not in flat:
                        out.append(f"state.{k} number {n} is neither in the quote nor printed on p.{wp}")
    if "composition" in st and st["composition"] is not None:
        out += _composition_problems(st["composition"], "state.composition")
    for i, pc in enumerate(st.get("phase_compositions") or []):
        if not isinstance(pc, dict) or not pc.get("phase"):
            out.append(f"state.phase_compositions[{i}] needs phase, basis and values")
        else:
            out += _composition_problems(pc, f"state.phase_compositions[{i}]")
    rs = st.get("reference_state")
    if rs is not None and not (isinstance(rs, dict) and rs and all(isinstance(v, str) and v.strip() for v in rs.values())):
        out.append("state.reference_state is {ELEMENT: phase as printed}, or {'printed': text} when the paper names no phase")
    rx = st.get("reaction")
    if rx is not None:
        if not isinstance(rx, dict) or not str(rx.get("printed", "")).strip():
            out.append("state.reaction needs printed (and type)")
        elif rx.get("type") is not None and rx["type"] not in TRANSITION_KINDS:
            out.append(f"state.reaction.type not one of {', '.join(TRANSITION_KINDS)}")
    ub = st.get("unit_basis")
    if ub is not None and ub not in UNIT_BASES:
        out.append(f"state.unit_basis not one of {', '.join(UNIT_BASES)}")
    return out


def state_warnings(r):
    """A value of a thermodynamic property without its state: the export cannot make an ORCHID record from it."""
    code = r.get("property_code")
    if code in STATE_NEEDED and not isinstance(r.get("state"), dict):
        return ["property_code " + code + " without a state (temperature, composition, reference state, unit basis)"]
    return []


def phase_warnings(rows, paper, base):
    """Phases that do not look like the phases of the state: a sample composition in their place, a transition that
    names one phase, the system's elements named as the phases of a transition, and a word of a phase label that
    the paper prints nowhere."""
    text = paper["raw"].lower()
    scan = len(text) < 200 * len(paper["pages"])   # little or no text layer: a word cannot be looked up
    comp, single, elements, unprinted = [], [], [], {}
    for r in rows:
        phases = [str(p) for p in (r.get("phases") or []) if str(p).strip()]
        if any(COMPOSITION_LABEL.search(p) for p in phases):
            comp.append(r.get("row"))
        els = sorted({e.strip().upper() for e in str(r.get("system", "")).split("-") if e.strip()})
        if r.get("property_code") in TRANSITION_CODES and len(els) >= 2 and r.get("value_type") != "method_detail":
            if len(phases) == 1 and "states not printed" not in str(r.get("note", "")).lower():
                single.append(r.get("row"))
            elif sorted(p.strip().upper() for p in phases) == els:
                elements.append(r.get("row"))
        for p in phases if not scan else []:
            for w in re.findall(r"[A-Za-z]{4,}", p):
                if w.lower()[:6] not in text:
                    unprinted.setdefault(w, []).append(r.get("row"))
    out = []

    def shown(rs):
        return " ".join(map(str, rs[:12])) + (f" and {len(rs) - 12} more" if len(rs) > 12 else "")

    if comp:
        out.append(f"phases holds a sample composition, not a phase; name the phase and put the composition in "
                   f"state.composition (rows {shown(comp)})")
    if single:
        out.append(f"a transition names one phase; name the phases taking part, both states of a magnetic or "
                   f"structural transition of one substance, or 'states not printed' in note (rows {shown(single)})")
    if elements:
        out.append(f"a transition names the system's elements as its phases (rows {shown(elements)})")
    for w, rs in sorted(unprinted.items()):
        out.append(f"phase word {w!r} is printed nowhere in the paper; a phase is named as the paper names it "
                   f"(rows {shown(rs)})")
    return [f"WARN  {base}: {o}" for o in out]


def label_problems(label, paper, pg):
    if pg is None or not 1 <= pg <= len(paper["pages"]):
        return []
    page = squash(paper["pages"][pg - 1])
    return [f"label number {n} is not printed on p.{pg}" for n in numbers(label) if n not in page]


PLUS_MINUS = re.compile(r"±|\+/-|\+-|∓")


def uncertainty_carried(rows):
    """How many rows of each page carry each number of their value with an uncertainty, keyed (page, number)."""
    out = {}
    for r in rows:
        unc = str(r.get("uncertainty_printed", "")).strip() or str(r.get("uncertainty", "")).strip()
        if unc.lower() in ("", "not stated", "none printed"):
            continue
        pg = page_of(r.get("location"))
        for n in set(numbers(str(r.get("value", "")))):
            out[(pg, n)] = out.get((pg, n), 0) + 1
    return out


def printed_problems(r, paper, pg, carried=None):
    """Checks added after the REE run: digits the page does not print, a value and its uncertainty in one cell, and an
    uncertainty printed beside the value but missing from the row. carried is uncertainty_carried of the whole file."""
    carried = carried or {}
    out = []
    vp = str(r.get("value_printed", ""))
    if PLUS_MINUS.search(vp) and re.search(r"\d", PLUS_MINUS.split(vp, 1)[1]):
        out.append("value_printed holds an uncertainty; put it in uncertainty_printed")
    if pg is None or not 1 <= pg <= len(paper["pages"]) or r.get("value") == "figure only" or "figure" in r:
        return out
    page = DECIMAL_COLON.sub(r"\1.\2", squash(paper["pages"][pg - 1]))
    if len(page) < 200:  # a scan: nothing to test against, the row rests on the image
        return out
    flat = page.replace(" ", "")
    for n in numbers(vp):
        if n not in page and n not in flat and n.replace(",", ".") not in flat:
            out.append(f"value_printed number {n} is not printed on p.{pg}; copy the digits the page shows")
    unc = str(r.get("uncertainty_printed", "")).strip() or str(r.get("uncertainty", "")).strip()
    if unc.lower() in ("", "not stated"):
        for n in numbers(str(r.get("value", ""))):
            if len(n) < 3:
                continue
            hits = []
            for m in re.finditer(re.escape(n) + r"(?!\d)", page):
                after = page[m.end():m.end() + 14]
                if re.match(r"\s*(±|\+/-|\+-)\s*\d", after) or re.match(r"\(\d+\)", after) \
                        or re.match(r"\s*\(\d*\.\d+\)", after):
                    hits.append(after.strip()[:10])
            # A run value can share its digits with an average printed with its ± on the same page (14.5 beside
            # "average 14.5 ± 3", O042). Rows of the page that already carry this number with an uncertainty
            # account for that many printings; only a printing left over asks for one.
            hit = hits[0] if len(hits) > carried.get((pg, n), 0) else None
            if hit:
                out.append(f"p.{pg} prints an uncertainty right after {n} ({hit}); put it in uncertainty_printed, "
                           "or, if it belongs to another value, write 'none printed' there and say why in note")
                break
    return out


def scan_page(paper, pg):
    """True when p.pg has no text of its own: under 200 characters, or only a banner printed the same on two other pages
    (a publisher's "Downloaded from" line over a scan, O099)."""
    page = squash(paper["pages"][pg - 1])
    return len(page) < 200 or sum(squash(p) == page for p in paper["pages"]) >= 3


def misprint_problems(recs, path, folder=HERE, papers=None):
    """Every misprint must quote the PDF text, so a misprint cannot be reported without being there. A page without
    text (a scan) has nothing to quote; there the misprint says image_only instead."""
    if not path.exists():
        return []
    name = path.name
    by_id = {r["ledger_id"]: r for r in recs.values()}
    out = []
    for n, line in enumerate(open(path, encoding="utf-8"), 1):
        if not line.strip():
            continue
        try:
            m = json.loads(line)
        except json.JSONDecodeError as e:
            out.append(f"ERROR {name}:{n} not JSON ({e})")
            continue
        rec = by_id.get(m.get("ledger_id"))
        if rec is None:
            out.append(f"ERROR {name}:{n} unknown ledger_id {m.get('ledger_id')!r}")
            continue
        pdf = (papers or folder / "papers") / rec["file"]
        if pdf not in CACHE:
            CACHE[pdf] = load(pdf)
        paper = CACHE[pdf]
        pg = page_of(m.get("location"))
        if pg is None or not 1 <= pg <= len(paper["pages"]):
            out.append(f"ERROR {name}:{n} location must start with an existing PDF page")
            continue
        if not str(m.get("what", "")).strip():
            out.append(f"ERROR {name}:{n} say what is wrong in what")
        page = squash(paper["pages"][pg - 1])
        scan = scan_page(paper, pg)
        # Readers of a scan reached for the rows' quote_unusable on a misprint too (O012, O099), so it stands for
        # image_only; without either, a misprint on a scan could never pass.
        flag = next((k for k in ("image_only", "quote_unusable") if m.get(k)), None)
        if flag:
            if not scan:
                out.append(f"ERROR {name}:{n} p.{pg} has text; quote it instead of {flag}")
            continue
        q = squash(m.get("quote"))
        hint = f'; p.{pg} has no text layer (a scan), so write "image_only": true instead of a quote' if scan else ""
        if not q:
            out.append(f"ERROR {name}:{n} no quote{hint}")
        elif q not in page and not anchored(q, page):
            out.append(f"ERROR {name}:{n} quote not found on p.{pg}; a misprint must be copied from the page{hint}")
    return out


def table_numbers(n):
    """A table or figure number as the paper prints it and in the other numeral system (I and 1, XII and 12)."""
    if n.isdigit():
        k, out = int(n), ""
        for sym, val in (("L", 50), ("XL", 40), ("X", 10), ("IX", 9), ("V", 5), ("IV", 4), ("I", 1)):
            while k >= val:
                out, k = out + sym, k - val
        return [n, out] if out else [n]
    vals = [{"I": 1, "V": 5, "X": 10, "L": 50}.get(c) for c in n.upper()]
    if None in vals:
        return [n]
    total = sum(-v if i + 1 < len(vals) and v < vals[i + 1] else v for i, v in enumerate(vals))
    return [n, str(total)]


END_DIGITS, END_ROMAN = r"(?!\d)", r"(?![IVXLivxl\d])"
TABLE_WORD, FIGURE_WORD = "T(?:able|ABLE|ableau)", "F(?:ig|IG|igure|IGURE)"


def points_at(pat, n, text):
    """Whether text names table or figure n (pat is TABLE_WORD or FIGURE_WORD), in either numeral system."""
    # A panel letter may follow the number (Fig. 2a), so the number ends where its digits or numerals end.
    return any(re.search(rf"\b{pat}\s*\.?\s+{alt}{END_DIGITS if alt.isdigit() else END_ROMAN}", text, re.I)
               for alt in table_numbers(n))


def row_places(rows):
    """What the rows say they point at: location, quantity, property and the figure a reading names."""
    return " ".join(f"{r.get('location', '')} {r.get('quantity', '')} {r.get('property', '')} "
                    f"{(r.get('figure') or {}).get('figure', '') if isinstance(r.get('figure'), dict) else ''}"
                    for r in rows if isinstance(r, dict))


def places_without_rows(rows, paper):
    """The tables and figures the paper prints that no row points at, as (word, pattern, number)."""
    text = paper["raw"]
    caption = lambda word: {m.group(1).upper() for m in re.finditer(rf"\b{word}\s*\.?\s+([0-9]{{1,2}}|[IVX]{{1,5}})\b", text)}
    loc = " ".join(f"{r.get('location', '')} {r.get('quantity', '')}" for r in rows)
    return [(word, pat, n) for word, pat in (("table", TABLE_WORD), ("figure", FIGURE_WORD))
            for n in sorted(caption(pat), key=lambda s: (len(s), s)) if not points_at(pat, n, loc)]


def coverage(rows, paper, base, scope=None):
    """Tables, figures and result pages that no row points at."""
    if scope == ORCHID_ENTRIES:
        # Most tables, figures and numbers of a paper are outside this protocol, so a place without rows is no slip
        # by itself. The reader accounts for each one in the finishing note instead (project.finish).
        return [f"WARN  {base}: no entry from {word} {n}; name it in the finishing note with what it holds"
                for word, _, n in places_without_rows(rows, paper)]
    out = [f"no row points at {word} {n}" for word, _, n in places_without_rows(rows, paper)]
    seen = {page_of(r.get("location")) for r in rows}
    forced = sorted({page_of(r.get("location")) for r in rows if r.get("quote_unusable")} - {None})
    forced = [i for i in forced if 1 <= i <= len(paper["pages"]) and len(paper["pages"][i - 1]) >= 1500]
    if forced:
        out.append("quote_unusable on pages that do have text (copy the quote there if it holds the number): " + " ".join(map(str, forced)))
    bare = [i for i, p in enumerate(paper["pages"], 1) if i not in seen and len(numbers(p)) >= 40]
    if bare:
        out.append("pages with many numbers and no row: " + " ".join(map(str, bare)))
    # A page that has some rows can still hide a skipped table (a drop-calorimetry paper: captions written, every drop line left out).
    # Decimal numbers leave out years, page and reference numbers; most of them are values.
    written = {}
    for r in rows:
        written.setdefault(page_of(r.get("location")), set()).update(
            DECIMAL.findall(f"{r.get('quote', '')} {r.get('value_printed', '')} {r.get('value', '')}"))
    thin = []
    for i, p in enumerate(paper["pages"], 1):
        printed = set(DECIMAL.findall(p))
        if i in seen and len(printed) >= 30:
            missed = printed - written.get(i, set())
            if len(missed) > len(printed) / 2:
                thin.append(f"{i} ({len(missed)} of {len(printed)})")
    if thin:
        out.append("pages where most printed decimal numbers have no row (no volume limit; write every value): "
                   + ", ".join(thin))
    return [f"WARN  {base}: {o}" for o in out]


DECIMAL = re.compile(r"(?<![\d.])\d+\.\d+(?![\d.])")


# At the start of a cell only a one-digit exponent counts, since "10-4 Pa" is a power of ten and "10-50" a range (O126).
FLAT_TEN = re.compile(r"[x×*·]\s*10[−-]\d|^10[−-]\d(?!\d)")
FLAT_UNIT = re.compile(r"(?<![A-Za-z^])(?:(?:cm|mol|mole|K|L|kg|dm|Pa|s|A|min|cal|m|pm)[−-]\d+|(?:cm|dm|m|pm|mol|kg)[2-4])(?![\dA-Za-z^])")


def flat_exponents(rows, base):
    """Powers of ten and unit exponents typed flat (10-4, cm-1, mol4) instead of 10^-4, cm^-1, mol^4."""
    hit = []
    for r in rows:
        flat = any(FLAT_TEN.search(r.get(k) or "") for k in ("value", "value_printed", "uncertainty")) \
            or FLAT_UNIT.search(r.get("unit") or "")
        if flat:
            hit.append(r.get("row"))
    if not hit:
        return []
    shown = " ".join(map(str, hit[:12])) + (f" and {len(hit) - 12} more" if len(hit) > 12 else "")
    return [f"WARN  {base}: flat exponent, write 10^-4 and cm^-1 (rows {shown})"]


PAGE_LIST = re.compile(r"(?:\bpp?\.?|\bpages?)\s*(\d+(?:\s*[-–]\s*\d+)?(?:\s*(?:,|and)\s*\d+(?:\s*[-–]\s*\d+)?)*)", re.I)


def pages_named(s):
    """Page numbers in an image_checked entry: p.4, pp.4-6, p.4, p.5, pages 4 and 6."""
    out = set()
    for m in PAGE_LIST.finditer(str(s or "")):
        for part in re.split(r"\s*(?:,|and)\s*", m.group(1)):
            a, _, b = re.sub(r"\s", "", part).replace("–", "-").partition("-")
            out.update(range(int(a), int(b or a) + 1))
    return out


def unviewed_pages(rows, base):
    """Rows whose own page is not named in image_checked, so the image of that page was not looked at for them."""
    miss = {}
    for r in rows:
        pg = page_of(r.get("location"))
        if pg is not None and pg not in pages_named(r.get("image_checked")):
            miss.setdefault(pg, []).append(r.get("row"))
    if not miss:
        return []
    shown = "; ".join(f"p.{p} ({len(v)} rows from row {v[0]})" for p, v in sorted(miss.items()))
    return [f"WARN  {base}: page has rows but is not in image_checked, view its image: {shown}"]


def load(path):
    pages =[p.get_text() for p in pymupdf.open(path)]
    return {"pages": pages, "raw": squash("".join(pages))}


def main(argv=None, folder=None, papers=None):
    if hasattr(sys.stdout, "reconfigure"):  # not when parallax captures the output
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    folder = Path(folder) if folder else HERE
    argv = sys.argv[1:] if argv is None else list(argv)
    args = list(argv)
    misprints = folder / "misprints.jsonl" if not args else None
    if "--misprints" in args:
        i = args.index("--misprints")
        if i + 1 >= len(args):
            sys.exit("--misprints needs a file, e.g. --misprints misprints_batch2.jsonl")
        misprints = Path(args[i + 1])
        misprints = misprints if misprints.is_absolute() else Path.cwd() / misprints
        if not misprints.exists():
            sys.exit(f"{misprints} does not exist")
        del args[i:i + 2]
    scope = None
    if "--scope" in args:
        i = args.index("--scope")
        if i + 1 >= len(args):
            sys.exit("--scope needs a protocol name, e.g. --scope orchid_entries")
        scope = args[i + 1]
        del args[i:i + 2]
    base = folder
    recs = {r["file"][:-4]: r for r in csv.DictReader(open(folder / "paper_list.csv", encoding="utf-8-sig", newline=""))}
    whole = not argv
    files = [Path(a) for a in args] or (sorted((base / "output").glob("*.jsonl")) if whole else [])
    total = bad = 0
    tiers, warns = {}, []
    for path in files:
        rows, want = [], 1
        parsed = []
        for line in open(path, encoding="utf-8"):
            try:
                parsed.append(json.loads(line))
            except json.JSONDecodeError:
                pass
        carried = uncertainty_carried(parsed)
        for n, line in enumerate(open(path, encoding="utf-8"), 1):
            if not line.strip():
                continue
            total += 1
            try:
                r = json.loads(line)
            except json.JSONDecodeError as e:
                print(f"ERROR {path.name}:{n} not JSON ({e})")
                bad += 1
                continue
            rec = recs.get(r.get("paper", ""))
            if rec is None:
                print(f"ERROR {path.name}:{n} paper {r.get('paper')!r} is not in paper_list.csv")
                bad += 1
                continue
            pdf = (papers or folder / "papers") / rec["file"]
            if pdf not in CACHE:
                CACHE[pdf] = load(pdf)
            paper = CACHE[pdf]
            problems, tier = row_problems(r, rec, paper, carried)
            problems += scope_problems(r, scope)
            tiers[tier] = tiers.get(tier, 0) + 1
            if path.name != f"{rec['ledger_id']}_{r['paper']}.jsonl":
                problems.append(f"file should be named {rec['ledger_id']}_{r['paper']}.jsonl")
            if r.get("row") != want:
                problems.append(f"row should be {want}")
            want += 1
            rows.append(r)
            warns += [f"WARN {path.name}:{n} {w}" for w in state_warnings(r)]
            if problems:
                bad += 1
                print(f"ERROR {path.name}:{n} " + "; ".join(problems))
        if rows:
            warns += coverage(rows, paper, path.name, scope)
            warns += flat_exponents(rows, path.name)
            warns += phase_warnings(rows, paper, path.name)
            warns += unviewed_pages(rows, path.name)
    print("\n".join(warns))
    if misprints:
        mp = misprint_problems(recs, misprints, folder, papers)
        bad += len(mp)
        if mp:
            print("\n".join(mp))
    done = {p.name.split("_")[0] for p in files}
    missing = [r["ledger_id"] for r in recs.values() if r["ledger_id"] not in done]
    print(f"{total} rows, {len(files)} files, {bad} rows with errors, {len(warns)} warnings; "
          f"{tiers.get('letters', 0)} matched by letters, {tiers.get('image', 0)} on the page image alone")
    if whole:
        print("papers without a file: " + (" ".join(missing) or "none"))
    return 1 if bad else 0


CACHE = {}

if __name__ == "__main__":
    sys.exit(main())
