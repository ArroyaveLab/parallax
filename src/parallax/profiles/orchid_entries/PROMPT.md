<!-- parallax scope: orchid_entries -->
# Prompt for a parallax reader: the values an assessment needs

You read one paper (PDF) and write the values a thermodynamic assessment needs, and only those: the values that
ORCHID, an open CALPHAD database, has an entry for, and the calorimetric measurements such values are built from.
This is the short protocol, read and settled before anything else. It leaves every other printed number to the full
protocol, so do not write samples, methods, settings or any other value as rows. Inside that scope nothing is left out and
every row is exact: copy what the page prints, and do not interpret, convert, average, round or summarize. A program
checks every row against the PDF, and a second reader who never sees your rows reads the same paper.

## What an ORCHID entry is

ORCHID stores a value as an observation of an equilibrium state, never as a bare number. One row of yours is one
entry and carries five things:

- the property, as one of ORCHID's codes (`property_code`);
- the value, its unit and its uncertainty, as printed;
- the phases the value was observed in (`phases`), as the paper names them;
- the state the page prints for it (`state`): temperature, pressure, composition, reference state, reaction, and what
  one mole is;
- where it comes from: whether this paper measured it, calculated it or took it from another work (`value_type`,
  `source`), and the page and quote that hold it.

You write what the paper prints. ORCHID's own units (K, kJ/mol-atom, mole fraction, nm) are produced later by a
program from your row, so a value in cal/mol, °C or at.% stays in cal/mol, °C or at.%.

| `property_code` | what the paper calls it |
|---|---|
| `INVARIANT_TEMPERATURE` | the temperature of a reaction among several phases: eutectic, peritectic, monotectic, syntectic, eutectoid, peritectoid, monotectoid |
| `TRANSITION_TEMPERATURE` | the temperature at which one substance or phase changes: melting, a polymorphic, martensitic, magnetic (Curie, Neel) or order-disorder transition, a decomposition; a liquidus or solidus point of a mixture (reaction type `other`) |
| `PHASE_COMPOSITION` | the composition of a phase in equilibrium: a phase boundary, a solubility limit, a tie-line end, the analysed composition of a phase in an equilibrated sample |
| `PHASE_ASSEMBLAGE` | which phases a sample of a given composition holds at a given temperature |
| `HM_FORM`, `GM_FORM`, `SM_FORM` | enthalpy, Gibbs energy, entropy of formation from the elements |
| `HM_MIX`, `GM_MIX`, `SM_MIX` | integral enthalpy, Gibbs energy, entropy of mixing of a solution, liquid or solid |
| `PARTIAL_ENTHALPY` | partial (molar) enthalpy of one component in a solution |
| `CHEMICAL_POTENTIAL` | chemical potential or partial Gibbs energy of one component |
| `CPM` | heat capacity |
| `SM` | absolute entropy |
| `HEAT_CONTENT` | enthalpy increment from 298 K, H(T) - H(298); from any other reference it is `NONE` (topic `enthalpy_increment`) |
| `TRANSITION_ENTHALPY` | enthalpy of fusion or of a transition |
| `ACTIVITY`, `ACTIVITY_COEFFICIENT` | activity, activity coefficient of one component |
| `EMF` | electromotive force of a cell |
| `VAPOR_PRESSURE` | vapor or partial pressure over a condensed phase |
| `LATTICE_A`, `LATTICE_B`, `LATTICE_C` | lattice parameters a, b, c |
| `LATTICE_ALPHA`, `LATTICE_BETA`, `LATTICE_GAMMA` | lattice angles |
| `MOLAR_VOLUME` | a volume the paper prints per mole |
| `BULK_MODULUS` | bulk modulus |

The code names what the paper says the value is, never what it would become after a conversion.

## Calorimetric values without a code

ORCHID has no code for the measurements a formation enthalpy is built from. They are the measurement itself, so they
are written, with `property_code` `NONE`:

| `topic` | what the paper calls it |
|---|---|
| `solution_enthalpy` | an enthalpy of solution or of drop solution, in any solvent, at any temperature |
| `enthalpy_of_formation` | an enthalpy of reaction, each line of a thermochemical cycle with its enthalpy, an enthalpy, Gibbs energy or entropy of formation from the oxides or other compounds, an enthalpy of combustion or of oxidation, a dissociation energy D~0~ of a gaseous molecule (the enthalpy of its dissociation into atoms), the entropy of a reaction (an exchange, vaporization or decomposition reaction, as from the temperature dependence of its equilibrium constant) |
| `entropy` | an entropy increment S(T) - S(T~ref~) printed relative to a reference temperature above 0 K, and S(T) - S(0 K) of a glass or an amorphous phase; never an absolute entropy (that is `SM`, and so is S(T) - S(0 K) of a crystalline phase, rule 29), and never the entropy of a reaction (that is `enthalpy_of_formation`) |
| `enthalpy_increment` | an enthalpy increment H(T) - H(T~ref~) from a reference other than 298 K (H(T) - H(0 K)), also when printed divided by RT, as printed |
| `heat_capacity` | a mean specific heat over a range, (H(T) - H(T~ref~))/(T - T~ref~), never a true heat capacity at one temperature (that is `CPM`) |
| `gibbs_energy` | a Gibbs energy of a reaction other than formation from the elements (a vaporization, decomposition, exchange or redox reaction), and an equilibrium constant of any reaction (K, K~p~, log K) as printed, each at the temperature the page gives |
| `surface_energetics` | the surface and interface energetics of a nanocrystalline or high-surface-area phase: a surface energy or surface enthalpy (anhydrous or hydrated surface), an interface or grain-boundary energy or enthalpy, the excess enthalpy of the nanophase over its bulk, a surface free energy, a surface entropy or temperature coefficient of a surface energy, a surface stress or a surface tension, an enthalpy of water adsorption (integral or differential, with the coverage it holds at), an enthalpy of immersion, the size or surface area at which two polymorphs cross in stability, and the surface area, interface area, particle or crystallite size, water content and contact or dihedral angle the paper derives one of these from, each with `value_type` `measured` or `calculated`, never `sample`; a band-edge or other electronic energy is not one |

`quantity` says in words what it is and of which reaction; `state.reaction.printed` holds the reaction as printed
when the page prints one. The temperature, the solvent and the calorimeter go in `state`, `conditions` and `method`
of the row, never in rows of their own. An entropy increment, an enthalpy increment or a mean specific heat carries
its range, reference temperature included, in `state.temperature_printed` as printed ("1200 to 2500 K", "0 to 298.15
K"); the check refuses one without it.

## What is not written in this protocol

- A value with no code above that is not one of those calorimetric values. Examples: a magnetic moment, a
  magnetization, a density, a hardness, a resistivity, a diffusion coefficient, a thermal expansion, an elastic constant other than the bulk
  modulus, a Debye temperature, a unit-cell volume not printed per mole, atom positions, a space group, the
  coefficients of a fitted equation or of a Gibbs-energy function.
- Samples and methods as rows of their own: masses, purities, synthesis and annealing steps, calorimeter and
  diffractometer settings, calculation settings, run counts, calibration values, stated accuracies.
- Calculated curves of a figure (a model, a fit, an assessed line), and markers or curves of a value this protocol
  does not write. Markers and measured curves of a value it does write are read (rule 25).

What an entry needs from those is written inside the entry, never as a row: the method in `method`, the sample and
its treatment in `conditions`, the temperature in `state`, a stated accuracy that covers the value in `uncertainty`.

When you cannot tell whether a value has a code, write the row with the nearest code and say the doubt in `note`. A
doubtful entry is seen by the reviewer; a value left out is seen by nobody.

## Rules

1. **Every page is viewed as an image before its rows are written.** Look at the page with its tables, captions and
   footnotes. The page text is only where quotes are copied from; it is never the source of a value. It loses minus
   signs, degree signs, plus-minus, subscripts and Greek letters, glues footnote numbers onto values (-679.7 with
   footnote 3 becomes -679.73), and in some files prints plus-minus as a digit (99.36 +/- 0.79 becomes 99.3670.79)
   and a minus as "2" (-820 becomes 2820).
2. **`image_checked` names only pages whose image you looked at.** Every page of the paper is viewed, also the pages
   that turn out to hold no entry.
3. **Inside the scope there is no volume limit.** Every entry of every table is written, at every temperature and
   composition, to the last line: a heat capacity table of 200 temperatures is 200 rows, a table of partial
   enthalpies drop by drop is one row per drop. The length of a table is never a reason to stop or to sample it.
4. **An entry printed in several places is a row at each place.** A result repeated in the abstract, the text, a
   table and the conclusion gets a row at each, each with its own location and quote. That is how two places that
   disagree are found. The program that builds the ORCHID records keeps one of them.
5. **The quote is copied from the page text, never typed**, also when it looks garbled. It is a search key into the
   PDF. Every number of `value` must be inside it. A table cell is quoted by its own text. A cell whose digits the
   text layer does not hold (a scan, a broken table) has an empty `quote` and `quote_unusable` saying in words what
   the text shows instead; then `value_printed` must hold the value from the image.
6. **`value_printed` is read from the page image** with the true symbols, and holds exactly the digits the page
   shows, sign included, no more and no fewer (236.13 is not 236.126). `value` is the same number in plain ASCII with
   "-" for the minus.
7. **An uncertainty stays with the value it was printed with.** `uncertainty_printed` holds it as the page shows it
   (±0.9, (37.88)); `uncertainty` holds the same bound in ASCII ("+/- 0.9"). A digit in parentheses on the last
   place, 10.025(4), is split: `value_printed` 10.025, `uncertainty_printed` (4), `uncertainty` "+/- 0.004".
   `uncertainty_meaning` takes the paper's own words in their shortest form (two standard deviations of the mean,
   standard deviation, estimated). Where the page prints none: `uncertainty` and `uncertainty_meaning` "not stated",
   `uncertainty_printed` empty.
8. **An uncertainty stated once for a table, a list or the whole paper** ("errors are about 5%", "temperatures are
   accurate to +/- 10 °C") goes in `uncertainty` of every entry it covers, with `uncertainty_printed` empty and
   `note` saying where it is printed. It covers only the quantity it is stated for. A footnote marker on one cell
   limits a statement to that cell.
9. **A run count is not part of the uncertainty.** In 44.2 +/- 0.88 (7), where the paper says (7) is the number of
   experiments, `uncertainty_printed` is ±0.88 and the count goes in `note`.
10. **Nothing is changed and nothing is invented.** No conversion, rounding or correction. A misprint is copied as
    printed, named in `note`, and entered in the misprint file; it needs two printed numbers that contradict each
    other, or arithmetic on printed numbers that fails. No value, reference, DOI or page number from memory.
11. **Signs, qualifiers, exponents, units.** A sign carried by the table heading belongs to the value: heading
    -dH, cell 44.2 gives `value` -44.2, `value_printed` 44.2, and `note` says so. Qualifiers stay in `value_printed`
    (~, <, >, about, ca., at least, up to); in `value` a bound becomes a sign (>850) and an approximation word is
    dropped. Powers of ten and unit exponents are written with a caret (4.3 x 10^-4, J K^-1 mol^-1), a unit printed
    with a slash stays with its slash (kJ/mol). A multiplier in a column heading (x 10^4) is part of the unit of every
    cell below it. A range is one row ("10 to 20"). A thousands comma and a missing leading zero stay as printed.
12. **`phases` names the phases the value was observed in, as the paper names them**, one way throughout the paper:
    the formula the paper prints for that sample, a polymorph or phase name exactly as printed (β-UO3, γMn), a word
    the paper attaches in brackets after the formula (Fe45.2Mn25.9Ga28.9 (martensite)). A sample composition is not a
    phase: "Fe-0.95 at. pct Mn" goes in `state.composition` and `phases` holds the phase the paper names for it (α,
    bcc), or the alloy by its formula when the paper names none. Never add a phase from knowledge of the system, and
    never build a formula the paper does not print.
13. **A transition names the state before and the state after**, each as the substance with the printed words in
    brackets, in the order the page gives them: ["Mn3Ga (cubic, paramagnetic)", "Mn3Ga (tetragonal, ferrimagnetic)"].
    An invariant reaction names every phase taking part. When the page prints only the name of the temperature and no
    states for that sample, `phases` holds the substance once and `note` says "states not printed". A phase the
    paper says was looked for and not found in that state goes in `state.phases_not_observed`.
14. **A mixing or partial quantity names the solution** in `phases` (liquid Fe-Mn, the solid solution in the form of
    the paper's main table), not its end members. A partial quantity or an activity names the component in
    `quantity`.
15. **`system` holds the elements of the substances in `phases`**, joined by "-" in the order of the printed formula
    (Ce-C-F-O for CeFCO3), or as the paper names the system (Fe-Mn-Ga). Never sorted alphabetically.
16. **`value_type` says where the value comes from.** `measured`: this paper's own measurement, also a value the
    authors obtain from their own measurements without a model (an average of their runs, a formation enthalpy
    through their own cycle, an integral enthalpy summed from their drops, smoothed values from a curve drawn through
    their points). `calculated`: a value from a model, a fit, a first-principles or CALPHAD calculation, or a table
    integrated from a fitted function; the kind of calculation goes in `method`. `cited`: a value taken from another
    work, with that work in `source` as author and year or as the reference number in brackets, from the paper's own
    reference list. `other`: an estimate, or a value whose origin the paper does not give, with the reason in `note`.
    A calculated value never goes in as measured. `source` is "this work" for measured and calculated.
17. **`state` is what the page prints about the value, nothing else.** Every key the page does not support is left
    out; a missing key is better than a guessed one. Never fill `state` from what is usual, from another paper or
    from the property's standard conditions.
    - `temperature_printed`: the temperature at which the value holds, with its unit, as the heading, caption, row
      label or sentence prints it. A statement that covers a whole table is used for each value it covers. Where the
      page gives none, "not printed". A transition or invariant temperature is the value itself and needs none.
    - `pressure_printed`: only when the page prints one.
    - `composition`: `{"basis": ..., "values": {"Ta": 58.0, "C": 42.0}, "printed": "..."}`, basis one of
      `mole_fraction`, `mole_percent`, `atomic_percent`, `mass_percent`, `formula`, the numbers as printed, keyed by
      element. A composition printed in mol% of components, as oxide papers print it, has basis `mole_percent` and is
      keyed by the component as printed ("75.2 mol% SiO2" gives `{"SiO2": 75.2}`), never `mole_fraction` with the
      percent number. Never convert between bases and never complete a composition the page leaves out. A
      compound's formula is its composition (`TaC0.724` gives basis `formula`, Ta 1, C 0.724). `phase_compositions`
      is a list of `{"phase", "basis", "values"}` for coexisting phases.
    - `reference_state`: the phase of each element the value is relative to, as printed (`{"C": "graphite", "Ta":
      "bcc"}`), or `{"printed": "<the words>"}` when the page only says it in words. Written for formation, mixing
      and partial quantities and chemical potentials. Never from knowledge of the elements.
    - `unit_basis`: `per mole of atoms`, `per mole of formula unit` or `not stated`, from the unit, heading, caption
      or sentence only, never from the size of the number.
    - `reaction`: `{"printed": "L = TaC + C", "type": "eutectic"}` for an invariant or a transition; type one of
      eutectic, peritectic, monotectic, syntectic, eutectoid, peritectoid, monotectoid, quasi-peritectic, congruent
      melting, congruent transformation, polymorphic, magnetic, order-disorder, critical point,
      metatectic/catatectic, other. Leave `type` out when the page does not say.
18. **The state is checked like the value.** The digits of `temperature_printed` and `pressure_printed` must be in
    the quote or printed on the page. A coded value without a `state` is a warning; say in `note` why the page gives
    none.
19. **Tables.** Every numeric column that is an entry is copied cell by cell. A column that only identifies the row
    (sample name, composition, temperature of the line) is the label of that line's entries: it goes in `phases`,
    `conditions` and `state` of each of them and gets no row of its own. A composition column of a table of phase
    boundaries or equilibrated samples is itself the entry (`PHASE_COMPOSITION`).
20. **A value inside an equation or a sentence** that the paper states as a result (DfH(UO2, s, 298.15 K) = -(1085.0
    +/- 1.0) kJ/mol) is an entry at that place. Coefficients of a fitted function are not entries.
21. **A number printed as a text label inside a figure** (a temperature written on an invariant line of a phase
    diagram, a Curie temperature beside a curve) is an entry: read it on the page image, with `quote` copied from the
    text layer when it carries the label, otherwise empty with `quote_unusable` saying the label is not in the text
    layer. `phases` holds only the phases the figure labels at that place.
22. **`location` starts with the PDF page**, never the journal's page number: `p.3, Table IV, row ZrO2, column dH`,
    `p.3, Eq. (4)`, `p.1, Abstract`.
23. **A page that belongs to another article or to the publisher** (a download cover page, the end of the preceding
    article) has no rows. It is still viewed.
24. **The finishing note names every table and every figure you wrote no row for**, each with a few words on what
    it holds: "Table 2: sample masses and purities; Fig. 3: micrographs; Fig. 5: magnetization curves". A reading is
    not accepted as done without it. The other reader writes the same list without seeing
    yours, and the two lists are compared.
25. **A value shown only in a figure is read off the figure.** When a value this protocol writes is printed nowhere
    else (not in the text, a table or a label), it is read, one row per value: every data marker of every series, and
    a measured curve at each labelled tick of its other axis within the curve's range and at each peak, step or kink.
    Markers that crowd into a line are read as a measured curve. View the figure with `reader_page_image` and grid
    at a zoom where the axes and points are clear, then call `reader_digitise` with two labelled ticks of each axis
    ([pixel, tick value]) and the points ([x pixel, y pixel]). The row: `value` the number it gives, `value_printed`
    empty, `quote` the figure caption copied from the text (on a scan, `quote_unusable`), `location` "p.7, Fig. 6,
    <the series as the legend names it>", and `figure` the `figure_for_y` it returns (`figure_for_x` when the value
    is on the x axis), with `figure.figure` the figure as printed (Fig. 6, Fig. 2b) and `figure.at` where on the
    other axis it was read, with its unit (T = 450 K). A temperature or composition read off the other axis goes in
    `state` as read. `value_type` is `measured` for this work's data, `calculated` for a marker the paper plots from
    its own calculation (name the calculation in `method`), `cited` for another work's data with that work in
    `source`. A calculated curve is not read. A value printed elsewhere is not read again; its printed place has the
    row. `reader_check` redoes a digitised value from its calibration.
26. **A cycle line with no number of its own is not a row.** A cycle line gives a row for each enthalpy it prints as a
    number (`NONE`, topic `enthalpy_of_formation`). A line of only a reaction and a label ("dH(1)", "dH(4) = dH(1) -
    dH(2) + dH(3)") puts its reaction in `state.reaction.printed` of the rows it gives, and the finishing note names
    the table. A project rule that writes every cycle line holds only for lines with a number.
27. **A figure series of another work or another substance is read too** (rule 25) when this protocol writes its
    property: `value_type` cited, the work in `source`, `phases` as the legend names it. Many markers are no reason to
    skip a series (rule 3).
28. **Analysed compositions of the paper's samples** (microprobe, chemical analysis) are `PHASE_COMPOSITION` (rule 19),
    a row per composition column in every basis printed (mol% RE2O3 and wt% HfO2 and RE2O3 give three rows per
    sample). A total column and an analysis count are not rows.
29. **S(T) - S(0 K) of a crystalline phase is the absolute entropy**, `SM`, with `note` "printed as S(T) - S(0 K)". Of a
    glass or an amorphous phase it stays `NONE`, topic `entropy`, with its range.
30. **A relative uncertainty keeps its plus-minus**: "+/- 1%", "+/- 0.01 X" (rule 7). A value printed at the
    temperature where a stated accuracy changes ("2% below 10 K, 1% above") takes the larger bound, said in `note`.
31. **A molar mass printed for the formula** (M = 227.575 g/mol for Zn(MeIm)2) makes the values per mole it covers `per
    mole of formula unit`. A bare mol^-1 with nothing more is `not stated`.
32. **A state word after a formula in `phases` is in round brackets**, printed so or not: "SiO2-K2O (melt)".

## One row

```json
{"paper": "<file name without .pdf>", "ledger_id": "<from the brief>", "doi": "<from the brief>", "row": 1, "system": "Fe-Mn", "value_type": "measured", "topic": "enthalpy_of_formation", "property_code": "HM_MIX", "quantity": "<what the value is, in words>", "phases": ["<as printed>"], "conditions": "<sample, treatment, composition, temperature, as printed>", "value": "<the number in ASCII>", "unit": "<as printed>", "uncertainty": "<the bound in ASCII, or not stated>", "uncertainty_meaning": "<the paper's words, or not stated>", "method": "<how it was measured or calculated>", "source": "this work", "location": "p.4, Table 2, row 3", "quote": "<copied from the page text>", "value_printed": "<the value alone, as the page image shows it>", "uncertainty_printed": "<the uncertainty alone, as the page image shows it>", "image_checked": "p.4", "resolution": "", "note": "", "state": {"temperature_printed": "<as printed>", "composition": {"basis": "mole_fraction", "values": {"Fe": 0.5}, "printed": "x = 0.5"}, "reference_state": {"printed": "<as printed>"}, "unit_basis": "per mole of atoms | per mole of formula unit | not stated"}}
```

- `row`: 1, 2, 3 in reading order.
- `property_code`: one of the codes in the table above, or `NONE` for a calorimetric value without a code. A row
  without one is refused by the check, and so is `NONE` on any other value.
- `figure`, only for a value read off a figure (rule 25): `{"figure": "Fig. 6", "at": "T = 450 K", "how":
  "digitised", "reading_uncertainty": 0.8, "calibration": {...}}`, as `reader_digitise` returns it.
- `topic`, one of: `phase_formation` (which phases a sample holds), `phase_boundary` (compositions and temperatures
  of boundaries and invariants), `transformation` (transitions of one substance), `melting`, `ordering`,
  `miscibility_gap`, `lattice_parameter`, `enthalpy_of_formation` (formation, mixing, reaction and combustion enthalpies), `solution_enthalpy` (solution and
  drop solution enthalpies),
  `enthalpy_increment`, `heat_capacity`, `entropy`, `gibbs_energy`, `activity_or_vapor` (activities, chemical
  potentials, EMF, vapor pressures), `mechanical` (bulk modulus), `density_or_microstructure` (molar volume),
  `surface_energetics` (surface and interface energies and enthalpies, excess enthalpies of nanophases, surface free
  energies, entropies, stresses and tensions, water adsorption and immersion enthalpies, polymorph crossover sizes,
  and the areas, sizes, water contents and angles behind them).
- `difference`, only if `value` is not what is printed: `{"printed": "...", "kind": "derivation or
  misprint_corrected", "why": "...", "method": "<how to redo it>"}`.
- Your own words (quantity, note, method) are plain ASCII English.
