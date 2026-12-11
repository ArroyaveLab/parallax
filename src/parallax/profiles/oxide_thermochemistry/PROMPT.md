# Prompt for a parallax reader: extract the measured data of original papers on oxide thermochemistry

You read papers (PDF) and write every value they report into files, one file per paper. The values become a
contribution of measured thermodynamic data to ORCHID, an open CALPHAD database, from Texas A&M. These are original papers:
the authors measured the values. Every row is checked by a program against the PDF and then compared with a second,
independent reading made without your files. Every row is exact and no value is left out: there is no volume limit, a value is a value. Copy exactly. Do not interpret,
convert, average, round or summarize.

## The ORCHID entries among your rows

You write every printed value. Some of those values are the ones ORCHID has an entry for, and those rows carry more:
a property code and the state of the value. ORCHID stores a value as an observation of an equilibrium state, never as
a bare number, so such a row holds five things:

- the property, as one of ORCHID's codes (`property_code`, rule 183);
- the value, its unit and its uncertainty, as printed;
- the phases the value was observed in (`phases`, rules 14, 194, 199);
- the state the page prints for it (`state`, rules 184 to 191): temperature, pressure, composition, reference state,
  reaction, and what one mole is;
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
| `HEAT_CONTENT` | enthalpy increment, H(T) - H(298) |
| `TRANSITION_ENTHALPY` | enthalpy of fusion or of a transition |
| `ACTIVITY`, `ACTIVITY_COEFFICIENT` | activity, activity coefficient of one component |
| `EMF` | electromotive force of a cell |
| `VAPOR_PRESSURE` | vapor or partial pressure over a condensed phase |
| `LATTICE_A`, `LATTICE_B`, `LATTICE_C` | lattice parameters a, b, c |
| `LATTICE_ALPHA`, `LATTICE_BETA`, `LATTICE_GAMMA` | lattice angles |
| `MOLAR_VOLUME` | a volume the paper prints per mole |
| `BULK_MODULUS` | bulk modulus |

Every other row has `property_code` NONE and no `state`: a sample, a method detail, a setting, and also a measured
value ORCHID has no code for (a drop solution or solution enthalpy, an enthalpy of reaction or of formation from the
oxides, a magnetic moment). Such a value is written with the same care; NONE says only that ORCHID has no entry for
it. The code names what the paper says the value is, never what it would become after a conversion.

## Rules that decide pass or fail

1. **Every page is viewed as an image before its rows are written.** Render the page and look at it, with its tables,
   captions and footnotes. The text in `text/` is only where quotes are copied from; it is never the source of a value. It
   loses minus signs, degree signs, plus-minus, subscripts and Greek letters, and glues footnote numbers onto values
   (-679.7 with footnote 3 becomes -679.73). Some text layers print plus-minus as a digit (99.36 +/- 0.79 becomes
   99.3670.79) and drop a minus before a number (-94 becomes 94). A minus printed outside parentheses, as in -(1894.8 +/- 8.3), belongs to the
   value.
2. **`image_checked` names only pages whose image you looked at.** Writing a page there because the row is on it, without
   having viewed that image, is a false entry.
3. **A paper is `done` only when every page was viewed as an image and every row of every table was written.** Otherwise
   it is `partial`, with the pages not viewed or the last page done. Pages with only references or acknowledgements are
   viewed too; they are quick.
4. **The quote is copied from `text/`, never typed**, also when it looks garbled. It is a search key into the PDF. Every
   number in `value` must be inside the quote.
5. **`value_printed` is read from the page image** with the true symbols, and holds exactly the digits the page shows, no
   more and no fewer (236.13 is not 236.126). It is the value alone, sign included, never copied from the text layer.
6. **An uncertainty stays with the value it was printed with**, in `uncertainty_printed`: +/- 2.48, (37.88) after a fitted
   parameter. A digit in parentheses on the last place, 10.025(4), is split: `value_printed` 10.025, `uncertainty_printed`
   (4). `uncertainty_meaning` says what the paper says it means (two standard deviations of the mean, standard deviation,
   estimated). `uncertainty_printed` holds the uncertainty and nothing else (see rule 13 for run counts).
7. **Powers of ten and unit exponents are written with a caret**, in `value`, `value_printed` and `unit`: 4.3 x 10^-4 mol L^-1,
   cm^-1, kJ mol^-1, J K^-1 mol^-1, cm^3, T^2. Never the flat forms 10-4, mol L-1, cm-1 or T2. A power of ten printed without a
   times sign stays without one (1.03 10^-4). Ranges such as 10-30 % are not exponents.
8. **Printed qualifiers stay in `value_printed`**: ~, ~=, <, >, and words such as about, ca., more than, exceed,
   up to. "about 238 to 306" is not "238 to 306".
9. **A sign carried by the table heading belongs to the value.** Heading -dH_soln, cell 44.2: `value` is -44.2,
   `value_printed` is 44.2, and `note` says the sign comes from the heading.
10. **A precision printed once for a whole list applies to every value of the list.** "50% (relative standard deviation)"
    after a list of concentrations goes in `uncertainty` of every row of that list, with `uncertainty_printed` empty, and one
    more row records the statement itself. The same holds for an uncertainty stated once for a table or a set of results
    ("errors are about 5%"): every value it covers carries it in `uncertainty`, never in `uncertainty_printed`.
    Example: impurities listed once with "(about 10 per cent)" after the list give every impurity row `uncertainty`
    "about 10 per cent" and an empty `uncertainty_printed`.
11. **Nothing is changed and nothing is invented.** No conversion, rounding or correction; a misprint is copied as printed,
    named in `note`, and entered in `misprints.jsonl`. No value, reference, DOI or page number from memory. What cannot be read
    is left out and said in `note`.
12. **Every row of every table, at every temperature.** A long run of near-identical rows (a heat capacity table of 200
    temperatures, a list of drops) is copied to its last row. Never stop after the first rows or write "and so on".
13. **A run count is its own row, never part of the uncertainty.** In 44.2 +/- 0.88 (7), where the paper says (7) is the
    number of experiments, the value row has `uncertainty_printed` +/- 0.88, and a second row holds 7 (`quantity` "number of
    experiments for ...", `value_type` `method_detail`). The same for n = 7 and for a count column in a table.
14. **`phases` names the substance the value belongs to, one way throughout the paper.**
    - Use the formula the paper prints for that sample. Where the paper gives each sample's own (analysed) formula, use it,
      not the general formula of the series (Fe2.82Ti0.18O4, not Fe3-xTixO4).
    - A mineral or sample name goes after the formula in brackets: `UO3.2H2O (schoepite)`. Where the paper writes the
      substance two ways, use the form of its main table (or the first form used) for every row, and say the other form once
      in `note`.
    - A value about a reagent, solvent, standard or gas (a concentration, a purity, a mass) names that substance, not the
      sample studied. An ion is named only when the value belongs to the ion.
    - `phases` is empty only for a value that belongs to no substance (a time, a bomb or card number, a calorimeter
      setting). An oxygen pressure names O2, a water mass H2O, a calibrant benzoic acid.
    - A vacancy is written `[]`, a hydrate dot as `.`, as in `La9.33[]0.67(SiO4)6O2` and `ZrOCl2.6H2O`.
    - No structure or phase word the paper does not attach to that compound: a column headed RE2Ti2O7 pyrochlore does not
      make La2Ti2O7 a pyrochlore if the paper says it is not.
15. **A measured amount printed in a table is its own row**, even when it is also part of a formula: the water content x of
    Fe3O4.0.35H2O is a row with value 0.35, and a composition column is a row per cell. Every numeric column of a table is copied, the first column too (nominal
    composition, x, temperature), and a count in parentheses after a cell is a row by rule 13.
16. **Every printed number gets a row, wherever it is printed.** A result repeated in the abstract, the text, a second table
    and the conclusion gets a row at each place, each with its own location; that is how a disagreement between two places
    is found. Method and sample numbers count too: masses, times, synthesis temperatures, purities, step sizes, number of
    drops, card numbers. Each gets a row of its own, not only a mention inside `conditions` of another row. A number in a table caption or heading (combustions at
    25 degC) is a row too. Not rows: reference and citation numbers, equation, figure and page numbers, years of cited works.
17. **A fitted equation gives one row per coefficient**, each with its own uncertainty, plus a row for R^2 or the
    standard deviation of the fit where printed. The whole equation, as the image shows it, goes in `conditions` of each
    of those rows. Never one row holding the whole equation.
18. **A range is one row**: `value` 10 to 20, `value_printed` as printed (10-20).
19. **A stated accuracy or precision printed on its own** ("accurate to +/-0.001 K", "weighed to 0.00001 g") is a
    `method_detail` row: `value` and `value_printed` 0.001, and the printed +/-0.001 in `uncertainty_printed`. A +/- never
    goes in `value_printed`.

20. **A footnote marker sets how far a statement reaches.** "Uncertainty is two standard deviations of the mean" marked
    (dagger, double dagger) on one cell gives `uncertainty_meaning` to that cell only; every other cell of the table says
    "not stated". A statement with no marker, printed once for the table, covers the whole table (rule 10). The marker itself
    stays out of `value_printed` and `uncertainty_printed`; name it in `note`.
21. **Sample codes and class symbols.** A code the paper introduces (NSO for Nd9.33(SiO4)6O2) goes in `note`; `phases` holds
    the formula, in the form the main table uses. A generic symbol standing for a class (MCO3, Ln2O3, AP) is written as
    printed in `phases`, and `system` names the elements of the sample.
22. **Units.** Rule 7 covers exponents only. A unit the paper prints with a slash (kJ/mol, mL/min, S/cm) stays as printed.
    A plain minus is written "-" in `value`; `value_printed` carries the true minus of the page.
23. **A reaction or cycle with a symbolic enthalpy** (Table III, dH(1) = dH_ds(MCO3)) is one row per printed line: `value` and
    `value_printed` hold the expression as printed, `topic` is `method`, and `value_type` follows the quantity: `measured`
    for a drop solution the paper made, `cited` where a footnote credits a source, `calculated` for a combination.
    A derived expression the table prints (dH(4) = ...) is its own row.
24. **A number printed as a word** ("Two runs") has the word in `value` and the unit "runs"; do not convert it.
25. **Where repeats stop.** Rule 16 holds at every place the number is printed: a substitution level x in the abstract,
    the introduction, the methods and each figure caption is a row at each place, and so is every temperature in a
    method sentence. Not rows: grant numbers, manuscript numbers, equipment catalogue numbers.
26. **Arithmetic that fails is a misprint candidate.** When values printed in a table do not follow from the inputs the paper
    gives (a formation enthalpy that does not close through its own cycle), log it in the misprint file with the
    recomputed numbers. Never change a value because of it (rule 11).

27. **`location` holds the PDF page only**: `p.3, Table IV, row ZrO2`. The journal's printed page number never goes in it.
28. **Rule 8 covers qualifiers, not footnote markers.** ~, <, >, about, ca., less than, more than stay in `value_printed`. In
    `value` keep an inequality as a sign (`<0.05` for "Less than 0.05") and drop an approximation word (`1.82` for
    "approximately 1.82"). An asterisk or dagger that points to a footnote is a marker: out of `value_printed`, named in
    `note` (rule 20), also when it classifies the value ("indexed as cubic").
29. **A range is one row at every place it is printed**, in text or in a table (rule 18): "0 to 400 C" is `value`
    "0 to 400", not a row per bound, and "24 to -55" likewise. Fractions and mixed numbers (1/64, 7 1/2) stay as printed.
30. **A number repeated in a caption and in the column heading under it is a row at each place.**
31. **Text cells of a table are rows**: a colour, an observation, a structure type, with the printed text in `value` and
    `value_printed`. An observation is `measured`. An atomic-number column is copied, the element in `phases`.
32. **Impurity and composition tables.** A cell giving the amount of an ingredient or impurity in a sample has the sample
    in `phases` (Sm2O3) and the ingredient in `quantity`.
33. **A count in parentheses inside a text cell** ("Undetermined (2 phases)") is its own row (rule 13).
34. **An exponent printed once for two numbers** ("9.9 and 10.5 x 10^-6"): each value row says so in `note`; where the quote
    carries no exponent, `value` is the bare number.
35. **Number words** get a row when they count or measure something in the study (three hours, eleven oxides, two peaks).
    Adjectives and vague amounts do not (three-point, several months).
36. **A page that starts with the end of another article**: extract nothing from that part, say so in the PROGRESS line, and
    accept the checker's WARN for the figures and tables it names.
37. **When the text layer breaks a table apart**, the quote of a cell is its own text (the number); a garbled one is
    `quote_unusable` (read from the image).

38. **A heading that defines a quantity with a minus** (-R ln K, -delta(F0-H0)/T) follows rule 9: `quantity` names the
    quantity without the minus (R ln K), `value` is negative (-76.607), `value_printed` is the cell (76.607), and `note` says
    the sign comes from the heading.
39. **A column-heading multiplier** (x 10^4, x 10^6) is part of the unit of every cell in that column (`atm x 10^6`), said once
    in `note`. It gets no row of its own.
40. **Constants and coefficients inside an equation or a reaction** (the 1/2 in an exponent, 2 pi, stoichiometric
    coefficients) and constants quoted in a method sentence (2.303, 3/2) are not rows. A fitted coefficient is (rule 17).
41. **A footnote marker on a table cell that describes the whole row** goes in `note` on the marked cell only.
42. **"between 1500 and 2000", "from 4 to 16"** is a range (rule 29): `value` "1500 to 2000", `value_printed` as printed.
43. **`value_type` of table columns.** Quantities read off an instrument or set by the experimenter (temperature, rate,
    mass) and the result of the paper's own measurement through its cycle or equilibrium (the dH0 column, headline heats)
    are `measured`. Quantities the authors compute from them (pressures from rate, R ln K, free energy functions) are
    `calculated`. Averages of those are `calculated`.
44. **An uncertainty given in its own sentence for named values** ("estimated at +/-3 (LaO) and +/-5 (NdO)") follows rule 10
    for each value it covers, and the statement itself is a rule 19 row.
45. **"unity", "one" used as a quantity** is a number word (rule 35): a row, `value` as printed, no unit.
46. **`system` is never empty.** A value with no substance (a pressure during degassing, a crucible size) takes the system
    of the sample studied; `phases` stays empty or names the crucible material or gas.

47. **A value printed without a leading zero (.367)** is written as printed in `value` and `value_printed`.
48. **`value_type` of table columns, rule 43 completed.** Temperatures of raw measurements are `measured`. A grid of
    temperatures the authors chose for a smoothed table is `method_detail`. Smoothed values read from a curve through the
    measurements (smoothed Cp) are `measured`, with "smoothed" in `note`. Quantities computed from them (S, H, free energy
    functions, differences of two tabulated values) are `calculated`.
49. **A temperature that conditions a stated result** (298.16 K on an entropy, 2500 K on a Cp) is a row (rule 16) and is also
    named in `conditions` of the result. A temperature that exists only as a subscript of a symbol (S298.16) is not a row.
50. **A formula the text layer garbles** (Mn203 for Mn2O3): `quote` is copied as the text layer has it, `value` holds only the
    words that agree with the quote, `value_printed` holds the full text read from the image, and `note` says so.
51. **Counts of the laboratory's own equipment** ("seven calorimeters") and an equipment number (calorimeter No. 3) are rows.
52. **A sign that the page prints but the compare script cannot see.** After a heading with a minus (rule 38) check the sign
    of every cell in the column against the heading, not only the digits.

53. **A literature value the paper converts or recalculates in its own table** (Langmuir's estimate re-expressed as dH_f,ox
    when the table footnote says it was calculated there) is `calculated`, with `source` naming the original author, year
    and reference number. `cited` is for a number the paper takes over unchanged.
54. **A value the authors assume** (an adsorption enthalpy of -80 kJ/mol taken for the calculation) is `method_detail`, with
    "assumed" in `note`.
55. **A number printed inside a figure as a text label** (Θ = 435 K beside a curve) is a row when the text says the values
    are given in the figure: read it on the page image, leave `quote` empty and say why in `quote_unusable`. Points and
    curves are read as "Figures" under What to extract says.
56. **A thousands comma in a number (-1,971.0)** stays as printed in `value` and `value_printed`.
57. **Sample codes that name samples of different bulk composition** (coffinite-F, coffinite-G) go in brackets after the
    formula in `phases`, as a mineral name does in rule 14: `USiO4 (coffinite-G)`. This replaces the code-in-`note` wording of
    rule 21 for such samples.
58. **A solvent or furnace temperature** (802 degC drop solution) names the solvent or gas in `phases`; a calorimeter setting
    with no substance (a time, a detector voltage) leaves `phases` empty.
59. **A source needs an author and a year, or a reference number in brackets**: write "Langmuir 1978 (ref. 22)", taking
    author and year from the paper's own reference list.

60. **A column that only identifies the row** (species, sample name, phase region) is a row label: it goes in `phases`,
    `quantity` or `conditions` of that row's data cells and gets no row of its own. Rule 31 covers text cells that carry a
    result (a colour, an observation, a structure).
61. **`value_type` of fitted results.** Fitted coefficients (rule 17) and values derived from the fit (second-law and third-law
    enthalpies from a vapour-pressure fit) are `calculated`. A value the paper obtains from its own measurement through a
    cycle, an appearance potential or an equilibrium (a bond energy, a headline heat of formation) is `measured`, rule 43.
62. **A cell the table marks "estimated"** is `other`, with "estimated" in `note`.
63. **`phases` of an ion or a molecular process** (ionization potential, appearance potential): the neutral molecule in
    `phases`, the ion in `quantity`. A bond energy named by its table label (PuF2-F) uses that label.
64. **An index range in a formula** (n = 0 to 5) is not a row. A stated error range for a group of values ("0.2 to 1.5 eV")
    is one rule 19 row.

65. **A reference temperature inside a symbol or heading** (S(T) - S(2 K), H(T) - H(298.15 K), fG(298.15 K) - fG(2 K)) is not a
    row (rule 49). A temperature printed as the stated condition of a result is.
66. **Heat capacities tabulated from a fitted equation** (Cp from Eq. 2 or its derivative, a smoothing function) are
    `calculated`, with the equation named in `method`. Rule 48's `measured` for smoothed Cp holds for a curve drawn through the
    measured points only.
67. **A unit-cell volume or molar volume the paper computes from the lattice parameters** (V, Vm) is `calculated`, also when the paper
    does not say so and the cells follow from a and c.
68. **`topic` of a temperature grid or label column** is the topic of the quantity the table gives (T in a heat-capacity table is
    `heat_capacity`).
69. **A misprint needs two printed numbers that contradict each other, or arithmetic on printed numbers that fails.** A point
    that only looks off against a neighbouring run or curve is logged as a candidate, and `what` says "candidate".
70. **A number word in a general statement** ("two types of magnetic transitions") is a row only when it counts or sizes
    something done in this study.

71. **Numbers inside an equation** (rule 40 completed). A number the paper gives a meaning in words (a mass fraction of a
    component, a heat of combustion per gram, a correction factor) is a row. A pure constant of the formula (an exponent, 2 pi,
    the squares inside a square root) is not. The numbers under a square root that are the stated terms of an uncertainty
    budget (0.04, 0.08, 0.06) are rows.
72. **A defined conversion** ("1 defined calorie = 4.1840 absolute joules") is a `method_detail` row.
73. **A value printed in a footnote** (an estimated heat of formation) is a row, `other`, with "estimated" in `note`.
74. **A paper-wide sentence about uncertainty** ("the uncertainties given are twice the standard deviations") sets
    `uncertainty_meaning` for every printed +/- on a measured value. A value the paper calls an estimate keeps "estimated".
75. **`topic` for energy of combustion, energy equivalents and calorimeter results:** `enthalpy_of_formation` for the final
    heat of formation, `method` for calibration and masses, `other` for the combustion energies and the table's per-run columns.
76. **Where an accuracy statement and the values it covers are on different pages**, the covered rows carry it in `uncertainty`
    (rule 44), and the statement is its own rule 19 row where it is printed.

77. **A number printed with a subscript last digit** (0.528 with a small 1) is written with all its digits, 0.5281, in `value` and
    `value_printed`, and `note` says the last digit is a subscript.
78. **`quote_unusable` and the checker.** A garbled quote that still holds the digits of the value is used as the quote. A cell
    whose digits are not in the text layer is `quote_unusable` (empty quote). The checker's WARN for `quote_unusable` on a page
    with text is expected; give the reason in the PROGRESS line.
79. **Phase-diagram tables.** The composition column of the prepared samples is `sample`, topic `composition`; step sizes of the
    composition series are `method_detail`. Liquidus, solidus and thermal-arrest temperatures of mixtures are topic
    `phase_boundary`; the melting point of a single compound is `melting`.
80. **`phases` in a binary or ternary diagram.** A mixture, eutectic or arrest names its components (["Al2O3","Nd2O3"]) or the
    compound the row label names; the composition goes in `conditions`; an end member names that oxide. A compound that the paper
    writes in several forms takes the form of the main table, once, and the other forms go in `note`.
81. **`system` of a reagent or gas row** is the substance's own elements (Nd-O for an Nd2O3 purity, Ar-O for the oxygen in
    argon). Rule 46 (the sample's system) is for settings with no substance.
82. **Arrest markers (a) to (g) in a thermal-analysis column** are footnote markers (rules 20, 28): out of `value_printed`,
    named in `note`, the process they denote in `quantity`.
83. **A temperature uncertainty stated once for the whole paper** (+/-10 degC) goes in `uncertainty` of the measured
    temperatures only. Calculated columns (differences), cited columns and composition columns keep "not stated".

84. **A formula printed in prose.** A formula that gives a sample's own composition ((Pu0.979Am0.021)O2) is one row at each place
    it is printed, the formula in `value`, `value_type` `sample`; its subscripts get no rows of their own. A formula that only names
    a phase or a product (PuO2 + PuO1.52, PuO2) is no row; the observation that carries it names it in `phases`.
85. **Sample form and equipment columns.** A cell giving the form of the sample (pellet, crushed pellet, powder) is `sample`, topic
    `synthesis`. A cell naming the capsule, cell or crucible type (A, B, C) is `method_detail`, topic `method`. Both are rows
    (rule 31), not row labels (rule 60).
86. **`topic` of a `figure only` row** is what the figure shows: a schematic of the apparatus `method`, heating curves and
    solidus or liquidus plots `phase_boundary`, micrographs `density_or_microstructure`, element maps, line analyses and impurity
    contents `composition`.
87. **A condition of sample preparation** (sintering atmosphere, oxygen potential, annealing temperature and time) has topic
    `synthesis`, whatever quantity it is.
88. **A composition that says which samples a statement is about** ("Pu content larger than 30%", "at the O/M of 2.0",
    "29.8-60.0%Pu") is `sample`, topic `composition`, at every place. With a citation at that place it is `cited` (rule 94).
89. **`system` holds the elements of the substances in `phases`, nothing more.** An impurity or ingredient (W content after
    heating, a Re impurity) is named in `quantity` and does not enter `system`. A gas mixture (Ar and 5%H2) names both gases in
    `phases`.
90. **A percentage printed with its substance** (30%Pu, 5%H2) has `unit` "%" and the substance in `quantity`. A unit printed as
    one phrase (K per 1%AmO2) stays as printed.
91. **Composition tables of solid solutions** (columns U %, Pu %, Am %, no formula per sample) follow rule 80: `phases` lists the
    end members (["UO2","PuO2","AmO2"]), the same list in the prose rows about those samples. Never build a formula the paper does
    not print ((U,Pu,Am)O2). Where the paper prints the sample's own formula at that place, use it (rule 14).
92. **A covering uncertainty** (rules 10, 83) is written in `uncertainty` as the bound only, in ASCII ("+/- 35 K"), and
    `uncertainty_meaning` takes the paper's word briefly ("estimated" where the paper says estimated). It covers only the quantity
    it is stated for: a melting-point uncertainty does not go on a heating limit ("not detected up to 2992 K") or a set test
    temperature.
93. **Numbers in figure panel labels** (Sample heated to 2808 K) that are also printed in the prose get their row at the
    prose place only.
94. **Background numbers in the Introduction** take `cited`, with that source, when a citation stands at that place ([1], [2,3]);
    without one they are `other`, and `note` says no source is given.
95. **Counts and marker-only cells.** A count of tests or runs in prose ("carried out two times") is `method_detail` (rule 13),
    never `measured`. A table cell that prints only a footnote marker standing for a text (appearance "a" = "no change") takes
    the footnote text in `value` and `value_printed`, with the marker named in `note`.
96. **What goes in the misprint file.** Numbers (rule 69) and names that enter `source` (Komatu in a table, Komatsu in the
    reference list). Not spelling slips in running text, not a corrupted symbol in a heading, and not a row printed twice
    unless its numbers contradict another place.

97. **Spacing of the printed signs.** `uncertainty_printed` puts the plus-minus straight before the number (±0.9), whatever the
    page spacing. A power of ten in `value_printed` keeps the printed multiplication sign (× or ·) with one space on each side
    (2 × 10^6, 2.15 · 10^-6). `value` uses " x " (rule 7).
98. **`topic` of a temperature row is the topic of what it conditions.** A temperature stated with an oxidation or formation
    enthalpy is `enthalpy_of_formation`, with a solution enthalpy `solution_enthalpy`. A calorimeter, solvent or furnace setting
    is `method`; a preparation temperature is `synthesis` (rule 87); a transition temperature (tetragonal to cubic at 1433 K)
    is `transformation`. A temperature inside reaction notation (MnO (s, 977 K)) or inside a symbol (dH_sol(977 K)) is no row
    (rule 65).
99. **Preparation steps** (heating, reducing, annealing, sealing; their temperatures, times and atmospheres) are `method_detail`,
    topic `synthesis`, `phases` the substance treated or made in that step, and the gas in `conditions`. A value that belongs to
    the gas itself (5%H2) names the gas (rule 89). Rule 58 is for the solvent and furnace of the measurement.
100. **A coefficient carries the sign printed before its term.** ln(p/Pa) = (27.76 ± 0.65) − (64440 ± 332)(T/K)^-1 gives `value`
     -64440 and `value_printed` −64440; dHds(cubic) = dHds(tet) − 3.03z gives -3.03. Where the paper names the symbol and prints
     its value apart (B = 64440), the value is as printed for the symbol.
101. **`phases` of a reaction value** lists every substance of the reaction as printed, reactants then products, O2 included
     (["Mn3O4", "O2", "Mn2O3"]). A gaseous species that the paper sets apart from a condensed phase of the same formula keeps
     its state: PuO2(g).
102. **Cycles printed as numbered equations in the text** (rule 23 completed): one row per printed line, each reaction line and
     each combining expression. `value` is the line in ASCII with "->" and the label after a semicolon
     ("ZnO (s, 298 K) -> ZnO (dis, 973 K); dH2", "dHf,ox = -dH1 + x dH2 + dH3"); `value_printed` is the line as printed. The
     temperatures and coefficients inside a reaction are not rows. `value_type` as rule 23.
103. **Qualifiers, rule 8 completed.** about, approximately, near, close to, very close to, around, within, on the order of,
     above, below, over, more than, less than, up to, between: the word stays in `value_printed` at every place. In `value` an
     inequality word becomes a sign with no space (>850, <1500, >=0.47, <=0.47, >=18.96); an approximation word is dropped (2.00,
     1); "up to 2230" is 2230; "between 977 and 298" is the range "977 to 298". The slanted ⩾ and ⩽ are written ≥ and ≤, the
     tilde ∼ as ~.
104. **A covering uncertainty stated by temperature** ("about 5% at 5 K, 1% at 10 K and 0.1% above 25 K"; "within 0.03 K from 10
     to 90 K") gives each cell the part that applies to its own temperature, as printed ("about 0.1%"). A cell outside every
     stated range, or between two stated points, keeps "not stated". The statement itself gives rule 19 rows.
105. **`uncertainty` of a value printed with its own plus-minus** holds the same bound in ASCII ("+/- 0.09"), never "not stated";
     `uncertainty_printed` holds it with the page symbol (±0.09). This holds for rule 19 rows too.
106. **`uncertainty_meaning`** takes the paper's own words in their shortest form ("probable error", "estimated probable error",
     "two standard deviations of the mean", "judged accuracy relative to the thermodynamic scale"). "estimated" alone only where
     the paper says no more than that.
107. **A unit printed as a stacked fraction** is written with the slash where the fraction bar is (cal./deg. mole, cal./mole);
     only a unit printed with negative exponents takes the caret (rule 7).
108. **Not rows:** a normalisation basis ("per 1 mol of manganese", "in terms of one mole of U3O8") and a vague amount ("a few
     tenths of 1%", "several months"). Rows: a count of things done or used in the study ("two cycles", "three gaseous
     species", "one parameter changed", "six vanes").
109. **Accuracy, precision and probable-error statements and the numbers inside them** (5% at 5 K, 1% at 10 K, within 0.01 O/U
     atom) are `method_detail`, topic `method` (rule 19), never `measured` or `calculated`. An assumed value (a Debye theta
     taken for an extrapolation) is `method_detail` with "assumed" in `note` (rule 54).
110. **Scans whose text layer holds only a download banner.** Every row is `quote_unusable` with an empty quote. A misprint on such
     a page quotes the banner words "Downloaded from" (the checker refuses `image_only` on a page with any text), and `what` says
     that the misprint rests on the page image.
111. **Sample labels.** A sample the paper calls by number or by run ("sample 1", "the oxygen-flow sample") is written as its formula
     followed by the label in brackets, PuO1.834 (sample 1), the same at every place (rule 57).
112. **Run the checker on a correctly named copy.** Copy your rows to the scratch folder under the output name
     (`<ledger_id>_<pdf stem>.jsonl`) and check that copy. The checker reports one error per row, so the expected file-name error
     on a wrongly named file hides every other error of that row.
113. **`phases` of an accuracy or uncertainty statement row** (rules 19, 109: an estimated 1% pyrometric uncertainty, a
     2-sigma coverage, a weighing accuracy) is empty unless the statement names a substance; `system` is the sample's
     (rule 46).
114. **A material named by a word** (graphite, wrought iron, alundum) is written in `phases` as its formula with the
     word in brackets, C (graphite), Fe (wrought iron), the same at every place; `system` follows that formula (rule
     89).
115. **`system` lists the elements in the order of the printed formula** (Ce-C-F-O for CeFCO3, U-Th-O for (U, Th)O2),
     for several substances in the order of `phases`; a system the paper names (U-Pu-O) is written as named. Never sort
     the elements alphabetically.
116. **Author names in `source`** are spelled as the paper's reference list prints them, accents included (Guéneau, not
     Gueneau). Where the text names only the author, take the year and number from the reference list, in the form of
     rule 59. Several references are written as printed in brackets ([12-14], [3, 12, 13, 20]) or as authors and years;
     the checker refuses "ref. 21" or "refs. 35-40" with neither brackets nor a year (rule 59).
117. **One term of an uncertainty budget is not a covering uncertainty.** "The error bands are mainly due to the data
     scatter and an estimated 1% uncertainty in the pyrometric temperature" gives a rule 19 row for the 1%; the
     temperatures printed in the text keep "not stated" unless the paper states a bound for them (rules 83, 92).
118. **A tentative result the authors draw from their own data** ("close to 3050 K, still needs to be thoroughly
     established") is `measured`, with the hedge in `note`. `other` is for a value whose origin the paper does not give.
119. **The composition of a phase-diagram feature** (the x of a minimum melting point, a eutectic, a congruent point) is
     topic `phase_boundary`. Topic `composition` is for the compositions of samples (rules 79, 88).
120. **Every number in a sentence that reports another work's result** (the composition, atmosphere and pressure of a
     cited experiment) is `cited` with that source, not `sample` or `method_detail` (rules 88, 94).
121. **Alternatives joined by "or"** ("2 or 3 hours") are a range (rule 18): `value` "2 to 3", `value_printed` "2 or 3".
122. **A formula misprinted in a table heading** (NaCl3 over a column where the text names LaCl3) is copied as printed
     in `phases` and `quantity`, `system` follows the printed formula, `note` names the substance the text gives, and it
     goes in the misprint file as a candidate. Rule 96's exclusion of corrupted heading symbols does not cover a formula
     that enters `phases`.
123. **A text cell printed across two columns** ("very little" centred under NaCl and KF) is one row, both column
     headings in `quantity` and both substances in `phases`.
124. **Settings of the apparatus and contents of an impurity.** An electrolysis current or voltage, a cell size or a
     furnace setting has `phases` empty (rule 14) and the sample's `system` (rule 46). An impurity content (15% iron in
     the lanthanum) names the host in `phases` and `system`, the impurity in `quantity` (rule 89).
125. **Combustion and ignition.** A heat of combustion is topic `other` (rule 75), `phases` the substance burnt and not
     O2. An ignition or kindling temperature is topic `other`, not `transformation`.
126. **A value printed with no unit at its place** ("The present accepted value is 810", degree sign not printed) keeps
     `unit` empty, and `note` names the unit the context implies. A degree sign printed with no letter is the unit "°".
127. **The quote holds every number of `value`.** A cell printed as a factor times a value, -3 x (285.85 ± 0.04), has
     `value` "-3 x 285.85" and a quote that starts at the factor ("3 x(285.85+0.04)"); a heading or cell whose digits
     the text layer garbles (O.lO for 0.10) is `quote_unusable` (rule 78), wherever it is printed. A table cell is
     quoted by its own text only (rule 37), never a string that runs into the next cell or line.
128. **A row is fixed in place, never by appending a corrected copy** (two rows with one number fail the checker). On a
     long paper check each table as soon as it is written, so a fix is found while the file is short; with the parallax
     reader tools a row is fixed with reader_fix_rows by its line number, and the whole file is never resent.
129. **An uncertainty printed right after a value that belongs to another cell** (a neighbouring column's ± 1.4 after
     -5.4 in the text layer) gives `uncertainty_printed` "none printed", and `note` says whose uncertainty it is; the
     checker asks for exactly this.
130. **The standard state stated for the paper's results** (T = 298.15 K and p0 = 101.325 kPa printed with the
     enthalpies of formation) gives one `method_detail` row per number. Its topic, `phases` and `system` are those of
     the results it is stated for (rule 98), not empty.
131. **Settings in a diffraction table's footnotes** (the Cu K alpha wavelength 0.154188 nm used for the d spacings, an
     intensity scale with the strongest line set to 10) are `method_detail`, topic `method`, `phases` empty (rules 113,
     124), `system` the sample's (rule 46).
132. **A printed list of separate values** (x = 0, 0.21, 0.31, 0.40, 0.49, 0.57, and 1; at four compositions, x = 0.26,
     0.40, 0.46, and 0.52) gives one row per number at each place it is printed (rules 16, 25), each with the labels of
     the whole statement and a quote holding that number. Only a range (rules 18, 29, 42) and alternatives joined by
     "or" (rule 121) are one row.
133. **A table column that holds only reference numbers** (a Thermochemistry column whose cells are marks such as [4] or
     [24] saying where data come from) gives no rows (rule 16: citation numbers are not rows); the references enter
     `source` of the rows they belong to.
134. **`unit` of a count** names what is counted, as the caption or text defines it: the numbers in parentheses that a
     caption calls the number of measurements have `unit` "measurements" (rules 13, 24), never an empty unit.
135. **`uncertainty_printed` when none is printed** is empty. "none printed" is only for rule 129 (a neighbouring cell's
     plus-minus seen after the value); "not stated" belongs in `uncertainty` and `uncertainty_meaning`, never in
     `uncertainty_printed`.
136. **A furnace or thermobalance temperature in a gas** (samples heated from room temperature to 800 °C in argon, a
     heating rate of 10 °C/min) is a setting (rule 124): `phases` empty, the gas in `conditions`, `system` the sample's.
     Rule 58 names a substance only for the solvent of a solution measurement; a value that belongs to the gas itself
     names the gas (rule 99).
137. **Mixing and excess quantities of a solid solution** (dG_mix, dH_mix, dS_mix, dS_excess at a composition x) name
     the solid solution in `phases`, in the form of the main table (rule 14), not its end members; the end members as
     reference states go in `conditions`. A reaction or cycle row lists every substance (rule 101).
138. **Sample kinds a table marks by footnote letters** (0 with a: commercial, 0 with b: precipitated, 1 with c:
     commercial, heavily ground) go in brackets after the formula in `phases` (rules 14, 57, 111), ZrO2 (commercial),
     ZrO2 (precipitated), the same at every place the paper names that sample. The letter is a marker (rule 28), named
     in `note`.
139. **A material named by a word with no printed formula, and the system of an apparatus row.** Rule 114 gives a
     word-named material its formula in `phases` with the word in brackets, Al2O3 (alundum), C (graphite). When the word
     has no single formula (test sugar, wrought iron, a glass frit) and the paper prints none, `phases` holds the word
     as printed and no formula is built (rule 82). A value with no single sample (a crucible size, a bomb water
     equivalent found with a standard) takes as `system` every substance of the set of samples the paper studies, one
     per ';' (Al;Be;Cd), never one hyphenated list and never the crucible's own system (rule 46); for a standard of a
     known class the elements of that class (sugar, C-H-O). `phases` names the crucible material or the standard.
140. **Correction to rule 139.** In rule 139 the reference "(rule 82)" is a wrong number; the rule meant is 91: never
     build a formula the paper does not print.
141. **A reaction printed as a numbered equation or a line of text, with no value of its own.** An isomolecular-exchange
     or vaporization reaction printed as a numbered equation (1), (2) or written out in a sentence is one row (rule 102
     for the line): `value` the reaction in ASCII with "->" and the label after a semicolon ("YO(g) + Sc(g) -> Y(g) +
     ScO(g); (1)"), `value_printed` as printed, `phases` every substance (rule 101), `topic` method, `value_type`
     method_detail for the paper's own reactions and cited for a reaction credited to another paper. Stoichiometric
     fractions and states inside it are not rows (rule 40).
142. **A cycle printed as a table: every line is a row, the expression lines too.** Rule 102 holds for a cycle printed
     in a table (Tables 3 and 4 of a drop-solution paper): one row for each printed line, so the line "dHds (800 C) =
     dH4 = dH2 + dH1 - dH3 = -5.85 kJ/mol" gives an expression row (`value` the expression in ASCII, `value_printed` as
     printed) and a row for -5.85, and a line "dHds (700 C) = dH4 - H0(T1-T2) = -5.85 - 8.48 = -14.33" gives its
     expression row and a row for each number it prints, the repeated -5.85 included (rule 16). `value_type` of the
     results is measured when the paper obtains them from its own calorimetry through the cycle (rule 61).
143. **A temperature printed in a column heading.** A temperature printed in the heading of a table column ("dHds
     (kJ/mol) (800 C)", "dHds (kJ/mol) (700 C)") conditions every cell below it and is a row (rule 49), once per
     heading: `value` the temperature, `unit` the printed unit, topic and `quantity` as for the column, `location` the
     heading. Rule 271 on a temperature inside a symbol is about the symbol dHds (700 C) in an equation, not about a
     column heading.
144. **Correction to rule 143.** In rule 143 "Rule 271" is a line number, not a rule; the rule meant is 98 (a
     temperature inside reaction notation or inside a symbol is no row).
145. **A composition column is a row per cell, also when it identifies the row.** Rule 15 stands over rule 60: a table
     column of compositions ("normalized composition" 0.25Li2O.0.75B2O3 in Table 2, "Composition" in Table 7) is a row
     per cell, `value` the formula in ASCII with "." for the printed middle dot, `value_printed` as printed, `phases`
     the same formula, topic composition, `value_type` sample; the cell also serves as the row label of the other cells
     of its line, which keep it in `phases`. A cell that differs from the same composition in another table
     (0.34Li2O.0.66B2O3 against 0.333Li2O.0.667B2O3) is written as printed at each place.
146. **Structure parameters the authors assume for a molecule.** An interatomic distance, bond angle, force constant,
     bending-force constant or vibration frequency that the authors assume or estimate for the molecules whose
     thermodynamic functions they calculate (Sc2O, Y2O, La2O, M2O2) is `method_detail`, topic `method`, `source` "this
     work" with the relation or analogy they name (Hershbach and Laurie, ref. 18) in `note`; it is neither `other` nor
     `calculated`. A value the paper takes whole from another paper is `cited` with that paper in `source`.
147. **Qualifier words, rule 103 widened.** The words of rule 103 are not a closed list. Every word or phrase that
     limits a printed number stays in `value_printed` at every place: only, at least, at most, not more than, no more
     than, not less than, nearly, almost, roughly, at or near, up to, from ... to when a bound follows, and a comparison
     made with "than" (richer in Li2O than x = 0.5, higher than 1500 K, smaller than 0.2). In `value` a bound becomes a
     sign with no space (at least 5 gives >=5, at most 42 and no more than 42 give <=42, "richer in Li2O than x = 0.5"
     gives >0.5, "lower than 0.2" gives <0.2); an approximation word and "only" are dropped (only 1 gives 1, nearly 2
     gives 2, at or near 0.5 gives 0.5). When the sentence only limits another quantity ("did not vary more than 11 to
     42 calories") the range is the value and the whole phrase stays in `value_printed`.
148. **Size and
     settings of the apparatus, rule 124 held to the letter.** The size of a cell, orifice, anvil, filament holder or
     channel (diameter, length, Clausing factor, culet, bevel angle) and a setting such as the ionizing electron energy
     of a mass spectrometer have `phases` empty and the sample's `system` (rule 46), also when the paper prints the
     material (a tungsten cell, a diamond anvil). The material of the apparatus is named in `quantity`. Rule 46 ("or
     names the crucible material") applies only to a value measured on that material, such as the weight loss of the
     empty tungsten cell, where `phases` is the material. The half-life or gamma energy of a radiotracer or activation
     nuclide (Pa233, Th233, U233) also has `phases` empty and the sample's `system`, the nuclide named in `quantity`.
149. **Heat,
     entropy, equilibrium constant and temperature of a gas-phase exchange reaction** (Ce(g) + LaO(g) = La(g) + CeO(g))
     have topic `activity_or_vapor` and `value_type` calculated for a heat or entropy derived from the measured
     constants, `measured` for the constants and their temperatures; `phases` keeps the printed state labels ("Ce(g)").
     A dissociation energy D0 of a gaseous monoxide or a difference of two D0 has topic `other`; a heat of sublimation
     or formation that a footnote takes from another work has `value_type` cited and that work in `source`. Rule 141
     applies to every numbered reaction, also in the abstract and in a line below a table.
150. **Translated abstracts and summaries, a row at each place** A French, German or other-language abstract or summary
     printed in the paper repeats the numbers of the English abstract. Rule 16 holds for each language: one row per
     printed number at each place, `location` naming the language ("p.1, French abstract") and `quantity` ending in
     "(French abstract)". A decimal comma is copied as printed in `value_printed` and `value` (0,016). A condition that
     differs between the languages (room temperature against melting point) is copied as printed, and the difference
     goes to the misprint file as a candidate.
151. **Size and mass of any apparatus part, rule 148 widened** Rule 148 covers every part of the apparatus, not only
     cells and anvils: the mass of a platinum stand or dish, the diameter of an ignition wire, the length of a crucible,
     a heater resistance. `phases` stays empty and `system` is the sample's (rule 46), `topic` method, `value_type`
     method_detail. A property of the wire or stand material itself (the energy of combustion of the magnesium fuse
     wire) is a row of that material: `phases` the material, `system` the sample's, `topic` other (rule 75).
152. **Catalogue numbers and unnumbered equations are no rows, the numbers inside an equation are** The catalogue or lot
     number of a standard material (NBS sample 39i, batch 4) is an identifier and no row. A displayed equation that
     carries no number of its own and no label (dHf(EuO) = {-143.3 +/- 0.5 + (0.021 +/- 0.003)(393.9 +/- 0.9)}) is no
     row as a whole. Each value printed inside it gets its own row at that place, labelled by what it is in the sentence
     ("enthalpy of formation of EuO1.02 as it enters the EuO calculation"), with the formula of the equation in
     `conditions`. A numbered equation or a reaction line stays rule 141.
153. **Mass spectrometer rows and the value_type of third-law and slope enthalpies** In a Knudsen-cell mass spectrometry
     paper the cell temperature (set by the experimenter, `value_type` measured, rule 43), the electron energy, the
     sensitivity constant of the spectrometer, the ionization cross sections and the run number are apparatus rows:
     `phases` empty, `system` the sample's (rules 46, 148). An ion intensity or ion current of a gas species keeps the
     printed state in `phases` (La(g)). The per-run third-law enthalpy, the second-law (slope) enthalpy and their
     averages are `calculated` (rules 43, 61); a bond or dissociation energy D0 stated as the result of the paper is
     `measured`. A heat of sublimation or of reaction names every substance of the reaction in `phases` (rule 101), also
     in an uncertainty row about it.
154. **system of a row about several elements, uncertainty_meaning wording, a statement credited by a superscript**
     `system` of a row about several elements is one hyphen-joined list of the element symbols the paper names, in the
     order of rule 115 with O last (La-Ce-Pr-Nd-O), never a generic letter (A, M, Ln) and never a semicolon list; a
     generic letter is spelled out as the elements the paper gives for it. `uncertainty_meaning` copies the paper's
     words and the quantity they apply to ("standard deviation in log K", "estimated probable error"), "not stated" only
     where the paper says nothing. A statement that the paper credits to earlier work by a superscript or bracket number
     (previous experience with LaO and NdO^1) has `value_type` cited and that work in `source` in the form of rule 116,
     not "this work". A magnification printed in a caption (x90) is a `method_detail` row, `topic` method, unit "x". A
     numbered defect-notation equation (Kroger-Vink) is a row like any numbered reaction (rule 141): `value_printed` in
     the best plain-text form, dots and primes as "." and "'", and a `quote_unusable` reason, never skipped. A thin
     space inside a table number (2.812 8) is dropped from `value` and `value_printed`, with `quote_unusable` saying the
     text layer holds a thin space.
155. **A numbered equation is a row, also when it is not a reaction** Rule 141 covers every displayed equation that
     carries a number, (1) to (6), not only reactions: a defining relation (dGt = dHt - T dSt = 0), a model (dHmix =
     Omega x(1 - x)), a sum of terms or an activity expression is one row each, `value` the equation in ASCII with the
     label after a semicolon ("dHmix = Omega x(1 - x); (2)"), `value_printed` as printed, `topic` calculation,
     `value_type` calculated, `phases` every substance it names. Numbers printed inside it follow rule 152. An
     unnumbered equation with no label stays no row (rule 152).
156. **Heating the sample before the measurement is a preparation step** Heating, outgassing or equilibrating the sample
     in the measuring apparatus before the measurements start ("heating of the sample was accomplished at 1930 K in the
     vapor pressure apparatus", "approximately 2 hr at 2033 K") follows rule 99: `value_type` method_detail, `topic`
     synthesis, `phases` the sample treated. Rule 136 (`phases` empty) is for the furnace or heating program of the
     measurement itself (a DSC run, a thermobalance ramp in a gas).
157. **A temperature chosen for a calculation, and the midrange temperature of a reaction** A temperature the authors
     choose for a calculated result (the 1970 K of a calculated pressure isotherm, in its caption and in the text) is
     `value_type` method_detail; a midrange temperature of the runs of a reaction (a Midrange T column of a reaction
     table) is calculated. Both take the `topic` of what they condition (rule 98, activity_or_vapor for pressures and
     reaction enthalpies) and `phases` the substances of that quantity: the phase of the isotherm (PuO2-x), every
     substance of the reaction line (rule 101). Rule 153's empty `phases` is for the cell temperature of the measurement
     only.
158. **The bound of one fitted or derived parameter names its substance** An uncertainty printed for one parameter of
     the paper (Omega = -72.99 +/- 1.43 kJ/mol of a solid solution), when it is written as its own row, has the `phases`
     of that parameter (the solid solution, rule 137). Rule 113 (`phases` empty) is for general accuracy and precision
     statements that name no quantity of one substance.
159. **The temperature written inside a stated result** A temperature printed inside the parentheses of a stated result,
     DfHm((UO2)2P2O7, s, 298.15 K) = -(4232.6 +/- 2.8) kJ/mol, is the condition of that result and a row at each place
     it is printed (rules 49, 130): `value_type` method_detail, `topic` and `phases` of the result. Rules 65 and 98 (no
     row) keep only for a temperature inside a reaction line (MnO (s, 977 K) -> ...) or inside a symbol that is not a
     stated result (dH_sol(977 K) in an equation, S(T) - S(2 K)).
160. **Ranges inside accuracy, agreement and fit statements are rows** Rule 16 holds inside statements about accuracy,
     agreement or fitting: the ranges and bounds they print ("agree within 0.8% from 2 to 20 K, 1.0% from 20 to 50 K",
     "errors below 1% above 75 K", "2% at 800-1100 K and 3%-4% at 1300-1600 K", "evaluated by one polynomial for 2-18.8
     K and two for 18.8-50 and 50-298 K"), the temperatures of a figure caption (2 to 292 K), the temperatures at which
     a form was found (at 898 K and at 1048 K), and the temperature ranges printed inside a numbered result line
     (800-1000 K in a DfG,T line) are each a row (rules 19, 104, 152), `value_type` method_detail, `topic` method unless
     the statement gives a result. Putting them only in `conditions` is not enough. Rule 60 (row labels) is for a table
     column that only identifies the row.
161. **A superscript at the end of a sentence credits the clause it closes** Rule 154 (a statement credited by a
     superscript is cited) applies to the clause the number closes. "Our experience ... Accuracy of 2% at 800-1100 K ...
     appears attainable, provided that ... appropriate calibration.17" credits the calibration clause; the accuracy is
     the authors' own (`source` this work, `value_type` method_detail, `phases` empty, rules 109, 113). When the
     superscript stands right after the value, or the sentence reports another work's result, the value is cited.
162. **The form of a defined conversion row** A defined conversion printed in a footnote or the text ("1 cal = 4.184 J",
     "1 defined calorie = 4.1840 absolute joules") is one rule 72 row at each place: `value` and `value_printed` the
     converted number only (4.184), `unit` the unit it is given in (J, absolute joules), `quantity` "joules per defined
     calorie", `value_type` method_detail, `topic` method, `phases` empty. The 1 is not a row of its own and the whole
     equation is not the value.
163. **One value printed once for several reagents** A value printed once for a list of reagents or samples ("La2O3,
     Ga2O3, MgO and SrCO3 of purity >99.99%") is one row per reagent, each with that reagent in `phases` and its own
     elements in `system` (rule 81), the same `value_printed` and the same quote. `note` says the value is printed once
     for the whole list. Never one row that joins the reagents' elements into a combined system.
164. **Phases of a defining equation** A numbered equation that defines a quantity and names no substance (a tolerance
     factor t = r_AO/(sqrt2 r_BO), an ionic-radius average r_A = (1 - x) r_La + x r_Sr) has `phases` empty, and `system`
     that of the samples it is applied to (rule 46). Where the paper credits the definition to earlier work by a
     superscript or bracket number, that work goes in `source` (rule 154), and `value_type` stays as rule 155 gives it.
165. **A publisher's download cover page has no rows** A cover page the publisher or a repository adds in front of the
     article (journal banner, "Check for updates", a download stamp, the title and authors reprinted) is not part of the
     paper and gets no rows, although it prints numbers; rule 16 applies from the article's own first page on.
     `image_checked` still names it, and `note` of the first row says the cover page has no rows. The article's own
     title is printed on its first page and its numbers are rows there (rule 16).
166. **Names of apparatus are no rows** A model name, laboratory designation or serial name of an apparatus ("Sigma 5
     computer", "Ge No. 3" thermometer, "scale A 17", "Honeywell 6-dial" potentiometer, "calorimeter 6-GS-II") is an
     identifier, like an equipment catalogue number (rules 25, 152), and no row, also when it contains digits. A number
     that measures the apparatus (a mass, a diameter, a wall thickness, an energy equivalent) stays a row (rule 16).
167. **Temperature ranges of the measurements, and readings off the apparatus** A temperature range over which the
     paper's measurements run, printed in the title, abstract, a section heading, a caption or the text ("heat capacity
     of 242PuO2 from 12 to 350 K", "between 24 and 350 K"), is `value_type` method_detail with the `topic` of what was
     measured (rule 98: heat_capacity, enthalpy_increment) and the sample in `phases`. A range of another group's
     measurements is `cited` with the same topic. A value read off the apparatus during a run (the lowest temperature
     reached, a drift rate, the temperature rise of a heating period, the time a temperature took to rise) is
     `measured`, topic method (rules 43, 153).
168. **The average of the paper's own runs is measured** Rule 43 is completed. The average of the paper's own measured
     runs (the average -dH of eight combustions, the mean heat of solution of a series of drops) is the paper's measured
     result and `value_type` measured, at each place it is printed (the table's average row and the text that repeats
     it). Only an average of calculated quantities is calculated. The standard deviation of that mean is calculated.
169. **The uncertainty fields of a row that is itself an uncertainty** A row whose value is itself an uncertainty or a
     scatter (an estimated uncertainty of 0.4%, a standard deviation of 0.44% of one point from the curve, the standard
     deviation of the mean of a table) has `uncertainty` and `uncertainty_meaning` "not stated", unless the paper prints
     an uncertainty of that uncertainty. What kind of uncertainty the value is ("estimated probable error", "standard
     deviation of the mean") goes in `quantity`, in the paper's words.
170. **Two numbers printed as one size, and a precision stated inside one sample's results** A size printed as two
     numbers joined by a times sign ("a 2.1 cm. × 2.1 cm. cylinder", 4 × 7.5 inches) gives one row per number, each with
     its own quote and the other dimension named in `quantity`; never one row holding "2.1 cm. × 2.1 cm.". A precision
     or accuracy that the paper states inside the paragraph on one sample's runs ("The precision of the calorimeter was
     0.1% to 0.2% except near 383 K, where it was about 0.4%", closing the paragraph on the Al2O3 test runs) belongs to
     that sample's determinations: the sample in `phases` and its own `system` (rule 46). The apparatus set of rule 139
     is only for a value that belongs to no single sample.
171. **system of a row about several samples, and of a value with no sample** Rules 139 and 154 are kept apart as
     follows. A value that belongs to no sample at all (a crucible or capsule size, a thermocouple alloy, a calibration
     constant, a bath temperature) takes as `system` the system of every sample the paper studies, one per ';'
     (La-O;Pr-O;Nd-O;Al-O), rule 139, and `phases` names the apparatus material or stays empty (rule 46). A value about
     several named samples at once (a preparation step on two oxides, the temperature of every measurement in a table, a
     heading that covers several solute blocks) names those samples in `phases` and takes one hyphen-joined `system` in
     the order of `phases` with O last (Pr-Nd-O, Y-Si-Cl-Dy-O), rule 154, never a semicolon list. A temperature or
     condition in a caption of a table of several solutes names the solutes, not the solvent.
172. **A cycle table whose ΔH label sits in a column of its own** Rule 102 holds for a cycle table that prints the
     reaction in one column and its label in another on the same line ("ACO3(xl, 298 K) → AO(sol, 1080 K) + CO2(g, 1080
     K)" and "ΔH(1) = ΔH_DS(ACO3)"): one row per printed line, `value` the reaction in ASCII with the label cell after a
     semicolon, `value_printed` the line as printed. The ΔH cell is never a row of its own. A combining expression
     printed on its own line with a label cell beside it ("ΔH(4) = ΔH(1) - ΔH(2) + ΔH(3)" and "ΔH(4) = ΔH_DS(AO)") is
     one row the same way. Where the checker refuses the label digits because the quote of the reaction cell does not
     hold them (rule 127), the row is `quote_unusable` with the reason "label in a separate table cell"; the label is
     never moved to `quantity` to satisfy the checker. `topic` of every cycle line is method (rule 23).
173. **A numbered fitted equation, and the unit of its coefficients** Rules 17 and 155 both apply to a fitted equation
     that carries a number: one row for the numbered equation (rule 155, `topic` calculation, the unit of the quantity
     it gives where the paper prints that unit for the quantity) plus one row per coefficient (rule 17). "Never one row
     holding the whole equation" in rule 17 means never in place of the coefficient rows. A coefficient's `unit` is
     filled only where the paper prints a unit for that coefficient itself (a column heading over the coefficients,
     "a/(J K^-1 mol^-1)"); otherwise it is empty and `note` says the unit is not printed at the equation, since the
     coefficients of one equation carry different units. An equation printed in reduced form ({H(T) - H(298.15 K)}/(J
     mol^-1) = a (T/K) + b 10^-3 (T/K)^2 ...) has coefficients that are pure numbers, `unit` empty, and a power of ten
     printed with a coefficient goes in `value` (0.15193 x 10^-3, rule 7).
174. **Purity of a sample, solvent concentrations, raw calorimeter columns, and a place with no source** A purity stated
     for a sample, by the authors or by the vendor ("stated by them to be at least 99.7% pure", "it is believed that
     both oxides were at least 99.5% pure"), is `value_type` sample, `topic` composition, `source` this work, with the
     vendor named in `note`; a reagent's purity likewise (rule 163). The concentration and volume of a
     solution-calorimetry solvent (6.200 M HCl, 150 cm^3) and the raw columns of a solution or drop table that are not
     themselves the enthalpy (mass of solute, energy equivalent, temperature change) are `topic` method; the enthalpy
     columns keep their own topic. A value at a place where the paper prints no source and does not say whether it is
     new (an auxiliary value, an operating temperature quoted from practice) has `source` "not stated", `value_type`
     other, never "not given" or "no source given".
175. **A marker-only cell and the checker, and a formula the paper does not print for a sample** Rule 95 is completed
     for the checker: a table cell that prints only a letter or marker standing for a word ("O" = orthorhombic, "R" =
     rhombohedral in footnote c) has `value` the letter as the quote holds it, `value_printed` the footnote word, and
     `note` naming the footnote. A sample the paper names only by a code and a general formula (L10CC2.98 for
     La1-xAxCrO3-δ with x and 3-δ in other columns) keeps the general formula with the code in brackets in `phases`
     (La1-xCaxCrO3-δ (L10CC2.98)); never a formula built from x and the oxygen content (rule 91). A crystal structure
     read from the sample's own diffraction is `measured`, `topic` phase_formation.
176. **A polymorph in phases, and Cp of a table integrated from a fit** A polymorph the paper names by a Greek letter or
     a prefix (β-UO3, γ-UO3, ε-UO3, am-SiO2) is written in `phases` as printed, the letter joined to the formula by a
     hyphen, the same at every place; never the bare formula with the polymorph in brackets (UO3 (β-UO3)), which rule
     114 keeps for a material named by a word. Rule 66 decides the Cp column of a smoothed table: where the paper says
     the heat capacities were fitted to polynomials (or any function) and the table integrated from the fit, the
     tabulated Cp is `calculated`, also the same Cp repeated in the abstract; rule 48's `measured` (smoothed) is only
     for a curve drawn through the points with no stated fit.
177. **Ordinal numbers of cycles, runs or passes** An ordinal printed in digits that names a cycle, run or pass of this
     study ("after the 1st, 2nd, 3rd, 10th, 20th, 40th and 60th cycle", "(a) 10th, (b) 40th, (c) 60th" in a caption) is
     a printed number (rule 16): a list of them gives one row per ordinal at every place it is printed, in the text, a
     caption or a figure label, under rule 132; `value` the number without its suffix, `value_printed` as printed
     ("10th"), `unit` cycle, `value_type` method_detail, `topic` of what was measured after it. An ordinal written as a
     word ("the first cycle") follows rule 70.
178. **The formula of another work's sample** A formula printed with a cited value that gives the composition of the
     sample the other work measured ("the melting point for UO2.000 reported by Latta and Fryxell as 2876 ± 7 °C") is
     one row, as rule 84 gives for this work's samples: the formula in `value` and `value_printed`, `value_type` cited,
     `topic` composition, `source` the cited work, `system` and `phases` of that sample. A formula that only names a
     phase or a product stays no row (rule 84).
179. **A ± printed before a value that is itself an uncertainty** Rule 169 holds when the page prints a ± before the
     number ("a standard deviation of ± 1.68 %", "the standard deviation for all the points is ± 16 °C", "a shift of
     about ± 6 %"): `value` and `value_printed` the number without the sign, `uncertainty` and `uncertainty_meaning`
     "not stated", `uncertainty_printed` empty, since the page prints no uncertainty of that uncertainty. The sign is
     part of what the value is and goes in `quantity` with the paper's words ("standard deviation, printed as ±").
180. **A coordination number in the name of a site** Digits that name the kind of crystallographic site or polyhedron
     ("vacant 11 coordinated interlayer sites", "the 11-fold site", "an eight-coordinate cation", "octahedral (6-fold)
     sites") are part of a name, as "three-point" is under rule 35: no row, also when printed in digits. A coordination
     number that is itself a result of this study (refined, counted or measured, printed as a value) is a row under rule
     16.
181. **Precision, temperature increments and probable errors name the samples; foot rows and marked T cells of a
     smoothed table** Rule 171 is completed. The precision of the measuring technique, the temperature increments of the
     heat capacity determinations, the probable error of the measured or tabulated values and the stated accuracy of an
     impurity analysis belong to the measurements of the samples, not to the apparatus: `phases` names every sample they
     cover and `system` is one hyphen-joined list in the order of `phases` with the anion last (Gd-Lu-Y-F), rule 171
     second case, never the semicolon form and never empty `phases`. The semicolon form stays for a value that belongs
     to no sample (a calibration constant, a crucible size). The ± foot row under a smoothed table is one row per cell
     (rule 169 for its uncertainty fields) with the `topic` of its column (heat_capacity, entropy, enthalpy_increment,
     gibbs_energy), rule 68, not `method`. A T cell that a table footnote marks as a transformation or melting
     temperature stays `method_detail` like the rest of the grid (rule 48), with `topic` transformation or melting (rule
     98) and the footnote in `note`.
182. **The year of a standard table is no row** A year that names the edition of a standard table or recommendation the
     paper uses ("the 1979 atomic mass of Y", the 1975 atomic weights, CODATA 1989) is the year of a cited work (rule
     16, years of cited works are no rows). It is no row; name the table in `method` or `note` of the value it adjusts.
183. **Every value of a property carries `property_code`.** Write `property_code` on every row: one of
     INVARIANT_TEMPERATURE, TRANSITION_TEMPERATURE, PHASE_COMPOSITION, PHASE_ASSEMBLAGE, HM_FORM, GM_FORM, SM_FORM,
     HM_MIX, GM_MIX, SM_MIX, PARTIAL_ENTHALPY, CHEMICAL_POTENTIAL, CPM, SM, HEAT_CONTENT, TRANSITION_ENTHALPY, ACTIVITY,
     ACTIVITY_COEFFICIENT, EMF, VAPOR_PRESSURE, LATTICE_A, LATTICE_B, LATTICE_C, LATTICE_ALPHA, LATTICE_BETA,
     LATTICE_GAMMA, MOLAR_VOLUME, BULK_MODULUS, or NONE for a row that is not a value of a state (a sample, a method
     detail, a condition, a year, a cited work). A formation enthalpy from the elements is HM_FORM; an enthalpy of
     reaction from oxides or other compounds, a drop solution or solution enthalpy has no code here and is NONE. The
     code names what the paper says the value is, never what it would be after a conversion.
184. **`state` is what the page prints about the value, nothing else.** A row with a property code other than NONE
     carries `state`, an object with the keys below. Every key that the page does not support is left out, and a missing
     key is better than a guessed one. Never fill `state` from what is usual, from another paper or from the property's
     standard conditions. The keys: `temperature_printed`, `pressure_printed`, `composition`, `phase_compositions`,
     `reference_state`, `reaction`, `unit_basis`.
185. **`state.temperature_printed` is the temperature of the value, as printed.** The temperature at which the value
     holds, with its unit, as the table heading, caption, row label or sentence prints it (`298.15 K`, `25 °C`, `1273
     K`). A statement that covers a whole table or paper (all measurements at 298 K) is used for each value it covers,
     and `note` says where it is printed. Where the page gives no temperature for the value, write `not printed`. A
     transition or invariant temperature is the value itself and needs no `temperature_printed`. A range is copied as
     the range.
186. **`state.pressure_printed` only when the page prints one.** As printed with its unit. Do not write 1 atm because it
     is usual; leave the key out.
187. **`state.composition` is the composition of the sample or phase, as printed.** `{"basis": ..., "values": {"Ta":
     58.0, "C": 42.0}, "printed": "..."}` with `basis` one of `mole_fraction`, `atomic_percent`, `mass_percent`,
     `formula`. The values are the numbers the page prints, keyed by element symbol; never convert between bases and
     never complete a composition the page leaves out. For a stoichiometric compound whose formula is the composition,
     use `formula` with the counts of the printed formula (`TaC0.724` gives Ta 1, C 0.724). `phase_compositions` is a
     list of `{"phase": ..., "basis": ..., "values": {...}}` for the compositions of coexisting phases.
188. **`state.reference_state` is the phase of each element the value is relative to, as printed.** `{"C": "graphite",
     "Ta": "bcc"}` when the page names the phase of each element, or `{"printed": "<the words>"}` when it only says (the
     elements in their standard states). Write it for formation, mixing and partial quantities and chemical potentials.
     Never fill it from knowledge of the elements.
189. **`state.unit_basis` says what one mole is.** `per mole of atoms`, `per mole of formula unit` or `not stated`, from
     the unit, column heading, caption or sentence only, never from the size of the number. An energy in kJ/mol or
     kcal/mol with no stated basis is `not stated`.
190. **`state.reaction` for an invariant reaction or transition.** `{"printed": "L = TaC + C", "type": "eutectic"}`, the
     reaction as printed and its class, one of eutectic, peritectic, monotectic, syntectic, eutectoid, peritectoid,
     monotectoid, quasi-peritectic, congruent melting, congruent transformation, polymorphic, magnetic, order-disorder,
     critical point, metatectic/catatectic, other. Leave `type` out when the page does not say. The phases taking part
     go in `phases` as printed.
191. **The state is checked like the value.** The digits of `temperature_printed` and `pressure_printed` must be in the
     quote or printed on the page, and `reader_check` refuses a `state` key it does not know. A coded value without a
     `state` is a warning: say in `note` why the page gives none.
192. **Settings of a calculation** A setting of a first-principles or other calculation (plane-wave cut-off energy,
     k-point mesh, force or energy convergence criterion, smearing width) is `method_detail`, topic `method`, `phases`
     empty and `system` the sample's (rules 124, 46), as an apparatus setting is. A mesh printed as several numbers
     joined by times signs (12×12×12 k-point sampling) gives one row per number, each with the whole mesh in its quote,
     as rule 170 does for two numbers. The number of atoms of a supercell or of one sublattice in it names the substance
     modelled in `phases`.
193. **A column of uncertainties beside the values** A table column that holds the uncertainty of the value beside it
     (Standard Error A, Error B, Standard Error, J mol-1) gives each value of its line that cell in
     `uncertainty_printed` as printed and in `uncertainty` as "+/- <cell>" (rules 6, 105), with `uncertainty_meaning`
     from the column heading ("standard error"). The cell also keeps its own row (rule 16), `quantity` naming whose
     uncertainty it is. A dash cell gives the value no uncertainty and is no row.
194. **The phases of a transition of one substance** Rule 190 holds when one substance changes its structure or its
     magnetic order (a Curie, Néel or martensitic temperature, a cubic to tetragonal transition): `phases` lists the
     state before and the state after, each as the substance with the printed words in brackets, in the order the page
     gives them: ["Mn3Ga (cubic, paramagnetic)", "Mn3Ga (tetragonal, ferrimagnetic)"], ["γ-Fe0.70Mn0.30
     (antiferromagnetic)", "γ-Fe0.70Mn0.30 (paramagnetic)"]. Take the words from the sentence, caption, heading or table
     that gives the value, or from where the page names the states of that sample. Never write the elements of an alloy
     as its phases (["Fe", "Mn"] for an Fe-Mn alloy): name the alloy as rule 14 does. When the page prints only the name
     of the temperature and no states anywhere for that sample, `phases` holds the substance once and `note` says
     "states not printed"; never fill the states from knowledge of the transition.
195. **Settings of a measurement** A temperature, magnetic field or pressure at which a measurement is taken (spectra
     taken at 100 K and 50 kOe, magnetization measured in 0.05 and 7 T, a magnetometer range of 2 < T < 400 K, samples
     cooled to 1.8 K) is a setting (rule 124): `value_type` method_detail, `topic` method, `phases` empty, `system` the
     sample's. A field or temperature that is a result (the field at which shrinkage starts, a transition temperature)
     is not a setting and names the substance. A heat treatment names the sample treated (rule 497).
196. **Labels inside a figure** A number printed as a text label inside a figure (Θ = 435 K, γ = 2.9×10^-5 beside a
     curve) is a row when the text says the values are given in the figure, also on a scanned page where no text layer
     carries it: read it on the page image, leave `quote` empty and say why in `quote_unusable`; `value_type` and labels
     as the text gives them. Numbers read from axes, points or curves follow rule 198.
197. **Integral and partial enthalpies of a calorimetric run are measured** The partial enthalpies a calorimeter gives
     drop by drop, and the integral enthalpy of mixing or dissolution the paper sums from them over the run (an integral
     column beside a partial column, an equation such as dH(x) = sum of partial enthalpies times amounts added), are
     `value_type` measured, as is every quantity the authors derive from their own heat measurements without a model
     (field definition of `value_type`). Rule 43's "computed from them" covers quantities that need another model or
     relation (a pressure from a rate, R ln K, a free energy function); a fit to the integral values and the
     coefficients of that fit stay `calculated` (rule 61).
198. **Points and curves of a figure are read** This replaces rule 55, rule 93's "are not rows", the last sentence of
     rule 196 and the line "Never read numbers off a figure" under What to extract. A value shown in a figure that the
     paper prints nowhere else (not in the text, a table or a label) is read off the figure, one row per value: every
     data marker, and a measured curve at each labelled tick of its other axis within the curve's range and at each
     peak, step or kink. Markers are read one by one: every marker of every series gets its own row, never a few values
     sampled at the axis ticks (Michael 2026-12-04: "upon the next reading make sure to be a bit more rigorous"). A
     dense series, whose markers crowd so close that they run together into a line (a magnetization curve measured every
     few kelvin or every 0.1 T), is read as a measured curve instead: at each labelled tick of the other axis within its
     range and at each peak, step or kink, each branch (heating and cooling, field up and down) on its own (Michael
     2026-12-04: "Dense series as curves"); markers that stand apart are still read one by one. View the figure with
     reader_page_image and grid at a zoom where the axes and points are clear, then call reader_digitise with two
     labelled ticks of each axis ([pixel, tick value]) and the points ([x pixel, y pixel]); pixel_uncertainty is how
     many pixels you may be off (5, the default, for a marker; more for a thick line or crowded points). The row:
     `value` the number it gives, `value_printed` empty, `quote` the figure caption copied from the text (on a scan,
     `quote_unusable`), `location` "p.7, Fig. 6, <the series as the legend names it>", and `figure` the figure_for_y it
     returns (figure_for_x when the value is on the x axis), with `figure.figure` the figure as printed (Fig. 6, Fig.
     2b) and `figure.at` where on the other axis it was read, with its unit (T = 450 K). A temperature or composition
     read off the other axis goes in `state` as read. `value_type` is measured for this work's data and cited for
     another work's data, with that work in `source` as the legend or caption cites it; a cited value is later taken
     from that work's own paper, never from this figure. A calculated curve (a model, a fit, an assessed line) is not
     read. A value printed elsewhere is not read again; its printed place has the row (rule 16). A figure with nothing
     to read (a schematic, a micrograph) keeps its one `figure only` row (rule 86). reader_check redoes a digitised
     value from its calibration.
199. **The phases of a state** `phases` names only the phases the value was observed or measured in, as the paper names
     them. A sample composition is not a phase: "Fe-0.95 at. pct Mn" goes in `state.composition`, and `phases` holds the
     phase the paper names for that sample (α, bcc, γ-Fe0.70Mn0.30), or the alloy as rule 14 names it when the paper
     names no phase. Never add a phase from knowledge of the system. A transition names its phases as rule 194 says. A
     phase the paper says was looked for and not found in that state (no hexagonal phase after annealing at 723 K, no
     trace of Mn3Ga in the pattern) goes in `state.phases_not_observed`, as printed, in every row of that state;
     `phases` keeps only what was observed. reader_check warns when `phases` holds a composition, when a transition
     names one phase without "states not printed" in `note`, when a transition names the system's elements, and when a
     word of a phase label is printed nowhere in the paper.
200. **Numbers in a figure legend** A number printed in a figure legend or key (a heating rate "20 K min^-1", a
     composition "Fe-0.95at.% Mn" or Fe0.70Mn0.30 naming a series, a temperature range "this work, 1695-1705 K") is a
     row at that place, like any printed number (rule 16), also when the text or caption prints the same value:
     `location` "p.7, Fig. 3b legend", `value_printed` as printed, `quote` copied from the text layer when it carries
     the legend, otherwise empty with `quote_unusable` saying the legend is not in the text layer; labels as the legend
     gives them (a composition naming a series is `sample`, topic composition, as rule 145). Curve numbers (1, 2, 3
     naming a curve) and reference numbers beside an author (20 Umebayashi et al.) are not rows (rule 16). Each legend
     of a figure with parts (a), (b) is its own place.
201. **A digit in parentheses that the paper shows is a further digit (rule 6 completed); topic of structure results**
     Rule 6 splits a digit in parentheses on the last place as an uncertainty. Where the paper itself shows that the
     parenthesised digit is one more decimal of the value (the same number printed elsewhere with that digit as its last
     decimal, as 2·92(0) beside "between 2·749 and 2·920" on the same page, the other values of the list printed to that
     many decimals, an "uncertainty" of (0)), it is the last digit: `value` with all its digits (2.920), `value_printed`
     as printed (2·92(0)), `uncertainty_printed` empty, `uncertainty` not stated, and `difference` (kind derivation)
     says where the paper shows it. Without such evidence in the paper, rule 6 holds. Interatomic distances, atom
     positions and co-ordination numbers of a crystal structure the paper determines or discusses take topic
     `lattice_parameter`.
202. **Markers that follow a trend line are read as a line (rule 198 narrowed)** When the markers of a series together
     follow a trend line (they lie along one smooth curve or straight line, as many cited points along a phase boundary,
     a liquidus or a Cp curve do), the series is read as a measured curve, not marker by marker: one row at each
     labelled tick of the other axis within the series' range, and one at each peak, step or kink, each with the series
     as the legend names it and a note "read as a trend line, about n markers". This holds for this work's data and for
     cited data alike. Markers that stand apart from the trend (outliers, isolated points, the end points of a series)
     and series of only a few markers are still read one by one. When in doubt whether a series is a trend line, read it
     marker by marker. This narrows rule 198: its "every marker of every series gets its own row" holds for series that
     do not follow a trend line. (Michael 2026-12-04: "If the point becomes a trend line you can read it as a line?
     There should be a new rule about this.")
203. **Data-collection settings of a diffraction experiment** The numbers that describe how diffraction data were
     collected and refined (numbers of reflections measured or independent, the theta or 2-theta range, the absorption
     coefficient mu, the number of refined parameters, R factors, goodness of fit, crystal size, the wavelength) are
     rows written as rules 124 and 195 write other measurement settings: `value_type` method_detail, topic method,
     `phases` empty, the crystal or sample they belong to in `note`. They are never `measured` properties of the phase.
     The structure results of that refinement (lattice parameters, atom positions, displacement parameters, distances)
     stay rows of the phase (rule 201).
204. **A measured curve is also read at its ends (rules 198 and 202 completed)** A measured curve, or a series read as a
     trend line, is read at its first and last measured point as well as at each labelled tick of the other axis and
     each peak, step or kink. Where an end falls on a labelled tick, one row serves both, with a note. A curve that
     stops before the axis ends is read where it stops, not extrapolated to the next tick.
205. **A phase name is written exactly as printed (rule 176 narrowed)** A phase the paper names by a Greek letter joined
     to an element or formula is written in `phases` exactly as the paper prints it: γMn, βMn, δMn where the paper
     prints no hyphen, β-UO3 where it prints one. Rule 176's hyphen holds only where the paper prints a hyphen; never
     add one. The same name is written the same way at every place of the paper (rule 14).
206. **The reaction column of a table of transformation or invariant temperatures** In a table that lists transformation
     or invariant temperatures beside the reaction each one belongs to, every reaction cell is its own row: `value` the
     reaction in ASCII with "->" (L -> gammaMn + deltaMn may keep the Greek letters as printed), `value_printed` the
     cell as printed, `value_type` measured when the temperature beside it is this work's measurement, topic the same as
     the temperature's, `property_code` NONE, `location` the table and line. The temperature row keeps the reaction in
     `state.reaction` as well. A column that only names the phases of a sample, with no reaction, stays a row label
     (rule 60).
207. **Phases of a temperature label on a line of a phase diagram** A temperature printed as a label on an invariant or
     transformation line of a phase diagram names in `phases` the phases whose labelled fields meet at that line in the
     same figure (rule 199: only what the figure shows, never from knowledge of the system). Where a field at that line
     carries no label in the figure, `phases` holds only the labelled ones and `note` says which side is unlabelled; a
     reaction the paper prints for that temperature elsewhere (a table) may be named in `note`, not added to `phases`.
208. **Micrograph scale bars are method details** A scale bar printed inside a micrograph (100 um, 40 um) is a row at
     that place: `value_type` method_detail, topic method, `phases` empty, the sample in `note`, `quote` empty with
     `quote_unusable` when the bar is not in the text layer. The other labels inside the micrograph (composition,
     temperature, time) are rows as rule 196 says.
209. **A space group or structure symbol is a row** A space group (P4/m, P-43m, R-3mh, Fm-3m), Pearson symbol (cF4, tI8)
     or structure type (D0_3, L1_0, D0_22) printed for a phase is a row even with no number beside it: `value` the
     symbol in ASCII (a bar over a digit written as a minus before it), `value_printed` as printed, topic
     `lattice_parameter` (rule 201), `phases` the phase it belongs to, `property_code` NONE, `value_type` measured for
     this work's determination and cited with the source for another work's. A structure type that is part of a phase's
     name (Mn3Ga-D0_22) stays in `phases` and is not repeated as a row unless the paper prints it as a result.
210. **Each coefficient of a function is its own row (rules 17 and 173 widened)** A Gibbs-energy function, a lattice
     stability, an interaction parameter or any other expression printed with numeric coefficients (a + bT + cT ln T +
     dT^2 + eT^-1 + ...) is written one row per printed coefficient, never one row holding the whole expression, also
     when the paper quotes the function from an assessment. Each row: `value` the coefficient as printed with its sign,
     `quantity` naming the function or parameter, the term the coefficient multiplies (the constant, T, T ln T, T^2,
     T^3, T^-1, T^7, T^-9) and the temperature range of that segment, `location` the table and line, `value_type` as
     rule 61 (cited with its source when quoted). The exponent of a term is part of the term, not a coefficient (rule
     40).
211. **An angle printed in degrees and minutes is one value** An angle printed in degrees and minutes (1°35', 12° 20')
     is one row, never split into a degree row and a minute row: `value` and `value_printed` as printed, `unit` empty
     (the degree and minute signs stay in the value). No conversion to decimal degrees (rule 11). (Michael 2026-12-05:
     "you can add the new rules"; F032 Fig. 7.)
212. **A bare line credited to earlier work is not read** A line in a figure that the caption or text credits to earlier
     work ("obtained previously", "after ref. 5") with no markers and no word on whether it is measured data or a
     calculation is not read (rule 198 reads data and measured curves, and a cited value is taken from its own paper).
     The figure's own markers are read as usual; one row's `note` names the line and its credited source. (Michael
     2026-12-05: "you can add the new rules"; F032 Fig. 11.)
213. **A local minimum of a measured curve is read like a peak (rules 198 and 204 completed)** A local minimum of a
     measured curve (a dip after a peak, a valley between two diffraction peaks) is read like a peak: one row at its
     lowest point, with a note "minimum". A "minimum" on a flat stretch, within the reading uncertainty of its
     neighbours, is not a feature and is not read. (Michael 2026-12-05: "you can add the new rules"; F032 Figs. 3 and
     6.)
214. **A curve computed from other plotted curves is calculated (rule 198 completed)** A curve the paper computes from
     other curves of the same figure by a printed formula (an average moment drawn as (1-x)mu_Mn + x mu_Fe from the site
     moments) is a calculated curve and is not read, like a model or a fit (rule 198). The curves it is computed from
     are read as their own kind says. One row's `note` names the computed curve and its formula. (Michael 2026-12-05:
     "you can add the new rules"; F032 Fig. 15.)

Three slips seen in earlier runs, each of which fails the paper: reading a table from the text layer and calling it read;
marking a paper `done` with pages not viewed; leaving a long table unfinished.

## The folder

Work only in this folder. Do not read or write any other folder, do not search the web, and do not change or delete any file
you did not write.

| What | Where |
|---|---|
| the papers, in the order to do them | `paper_list.csv` (`order`, `ledger_id`, `set`, `file`, `doi`, `pages`, `pages_without_text`, `title`, `remark`) |
| the papers | `papers/` |
| their text, page by page (copy quotes from here) | `text/` (`===== page n of N =====` marks each PDF page) |
| **you write the rows here** | `output/` |
| **you write misprints here** | `misprints.jsonl` |
| finished rows from an earlier extraction, as format examples | `example_rows.jsonl` (they lack `topic`, yours need it) |
| the checker and the sorter | `check_rows.py`, `organize.py` |
| your log | `PROGRESS.md` |

`set` is `original` (a journal paper) or `report` (a government laboratory report). `pages_without_text` lists scans with no
text layer; rows from those pages rest on the image and are read at higher zoom (step 2). Do the papers in the order of the list.

**A run split into batches.** If you are given a batch file (`batchN.csv`), do only its papers, in its order. Log to
`PROGRESS_batchN.md`, write misprints to `misprints_batchN.jsonl`, and check with
`python check_rows.py --misprints misprints_batchN.jsonl output/<file>`, one file at a time. Never run `check_rows.py` on the
whole folder or run `organize.py`; other batches are writing beside you.

## For each paper

1. **Check the paper.** The title page must match the title in `paper_list.csv`. If not, log
   `<ledger_id> | 0 | wrong file: <what you found>` and go on.
2. **View each page as an image, then write its rows** into `output/<ledger_id>_<file name without .pdf>.jsonl`, one JSON
   object per line, UTF-8, no brackets around the file. One row per printed number, unless the numbers of one line belong
   together. Two polymorphs or two solvents in one cell are two rows. Check each row against the image as you write it,
   sign, digits, unit and `value_type` included. On pages without text, read the numbers at higher zoom. **Save the file
   after every table**, so a stop loses at most one table. There is no separate second pass; an independent second reading
   is compared with yours afterwards.
3. **Run** `python check_rows.py output/<that file>`. Fix every ERROR by going back to the page, never by changing a value so
   that it passes. Every WARN needs a row, or a reason in the log. Then count the data cells of each table on the image against the rows
   written for that table; they must match, or the log says why.
4. **Log it at once**, before starting the next paper: `<ledger_id> | <rows> | done`, or
   `<ledger_id> | <rows> | partial: pages X not viewed` or `partial: last page done N`.

There is no volume limit. Every printed number of every table is written, however long the table (every drop, every
run, every column); the size of a table or the effort left is never a reason to stop or to log a paper partial.
Only if the system cuts the reading off does the saved file stay, logged `partial: last page done N`; the reading is
then reopened and finished. A partial reading is not compared. A paper marked done with pages unread is not done.

## What to extract

Everything the paper reports:

- enthalpies of formation, from the elements and from the oxides (or other components; say which in `quantity`);
- drop solution and solution enthalpies, with the solvent and temperature, every individual drop where the paper lists them,
  and the averages with their uncertainties;
- heat capacity, entropy, enthalpy increment, Gibbs energy of formation, vapor pressures and dissociation energies,
  EMF values, solubility products, decomposition and transition temperatures, transition enthalpies, melting points;
- fitted equation coefficients with their stated uncertainties;
- lattice parameters and compositions as analyzed;
- the samples (synthesis, characterization, purity) and the method (calorimeter, solvent, calibration, number of drops,
  thermochemical cycle and the auxiliary values it uses, with where those auxiliary values come from).

**Figures.** A value shown in a figure that the paper prints nowhere else (not in the text, a table or a label) is read
off the figure, one row per value: every data marker, and a measured curve at each labelled tick of its other axis within
the curve's range and at each peak, step or kink. View the figure with `reader_page_image` and grid at a zoom where the
axes and points are clear, then call `reader_digitise` with two labelled ticks of each axis ([pixel, tick value]) and the
points ([x pixel, y pixel]); `pixel_uncertainty` is how many pixels you may be off (5, the default, for a marker; more for a
thick line or crowded points). The row: `value` the number it gives, `value_printed` empty, `quote` the figure caption copied
from the text (on a scan, `quote_unusable`), `location` "p.7, Fig. 6, <the series as the legend names it>", and `figure`
the `figure_for_y` it returns (`figure_for_x` when the value is on the x axis), with `figure.figure` the figure as printed
(Fig. 6, Fig. 2b) and `figure.at` where on the other axis it was read, with its unit (T = 450 K). A temperature or
composition read off the other axis goes in `state` as read. `value_type` is `measured` for this work's data and `cited`
for another work's data, with that work in `source` as the legend or caption cites it; a cited value is later taken from
that work's own paper, never from this figure. A calculated curve (a model, a fit, an assessed line) is not read. A value
printed elsewhere is not read again; its printed place has the row (rule 16). A figure with nothing to read (a schematic,
a micrograph) gets one row with value `figure only`, saying what it shows (rule 86).

**Phases of a state.** `phases` names only the phases the value was observed or measured in, as the paper names them. A
sample composition is not a phase: "Fe-0.95 at. pct Mn" goes in `state.composition`, and `phases` holds the phase the
paper names for that sample (α, bcc), or the sample as rule 14 names it when the paper names no phase. A transition names
every phase taking part, the state before and after for a magnetic or structural transition of one substance ("Mn3Ga
(ferromagnetic)", "Mn3Ga (paramagnetic)"). Never add a phase from knowledge of the system. A phase the paper says was
looked for and not found in that state (no hexagonal phase after annealing at 723 K) goes in `state.phases_not_observed`,
as printed, in every row of that state.

A thermochemical cycle printed as a table gives one row per printed reaction enthalpy, with the reaction in `conditions`.
An auxiliary value the authors take from another work is `cited`, with that work in `source` as printed.

## One row

```json
{"paper": "<file name without .pdf>", "ledger_id": "<from paper_list>", "doi": "<from paper_list>", "row": 1, "system": "La-O", "value_type": "measured", "topic": "enthalpy_of_formation", "quantity": "<what the value is, in words>", "phases": ["<as printed>"], "conditions": "<reaction, temperature, solvent, as printed>", "value": "<as the PDF text gives it>", "unit": "<as printed>", "uncertainty": "<as printed, or not stated>", "uncertainty_meaning": "<as printed, or not stated>", "method": "<how it was measured or calculated>", "source": "this work", "location": "p.4, Table 2, row 3", "quote": "<copied from text/>", "value_printed": "<the value alone, as the page image shows it>", "uncertainty_printed": "<the uncertainty alone, as the page image shows it>", "image_checked": "p.4", "resolution": "", "note": "", "property_code": "<ORCHID code, or NONE>", "state": {"temperature_printed": "<as printed>", "reference_state": {"<El>": "<phase as printed>"}, "unit_basis": "per mole of atoms | per mole of formula unit | not stated"}}
```

- `row`: 1, 2, 3 within the paper. `location` starts with the PDF page (p.1 is the first page of the file).
  A table cell is located by its row label and column heading as printed: `p.3, Table II, row x = 0.238, column dH_DS`.
  An equation is `p.3, Eq. (4)`; prose is `p.4, Sec. 3` or `p.1, Abstract`.
- `system`: the elements of the substance, uppercase first letter, joined by `-` (`Ce-C-F-O` for CeFCO3).
- `value_type`: `measured` (this work only), `calculated`, `cited` (named in `source`), `sample`, `method_detail`,
  `assessed_parameter`, `dataset_used`, `other`. A calculated value never goes in as measured. A value the authors derive
  from their own measurements through a cycle is `measured`, and the cycle is in `method`. A value the paper takes from the
  authors' own earlier papers is `cited`, with that paper in `source`; where the paper does not say whether a value is
  new or earlier, it is `other`, and `note` says so. Never `measured` with a note saying it may come from earlier work.
- `topic`, one of: `phase_formation`, `phase_boundary`, `miscibility_gap`, `transformation`, `ordering`, `melting`,
  `lattice_parameter`, `composition`, `enthalpy_of_formation`, `enthalpy_increment`, `heat_capacity`, `entropy`,
  `activity_or_vapor`, `thermal_transport`, `thermal_expansion`, `electrical`, `mechanical`, `density_or_microstructure`,
  `diffusion`, `synthesis`, `method`, `calculation`, `solution_enthalpy` (drop solution and solution enthalpies),
  `gibbs_energy`, `solubility`, `other`. A decomposition or dehydration temperature is `transformation`.
- `difference`, only if `value` is not what is printed: `{"printed": "...", "kind": "unit_conversion, derivation or misprint_corrected", "why": "...", "method": "<how to redo it>"}`.
- `quote_unusable`, only where the PDF text does not hold the number (a scan, or a table without a text layer): the reason
  in words, saying what the text shows instead. Then `value_printed` must hold the value from the page image.
- `figure`, only for a value read off a figure ("Figures" above): `{"figure": "Fig. 6", "at": "T = 450 K", "how":
  "digitised", "reading_uncertainty": 0.8, "calibration": {...}}`, as `reader_digitise` returns it. `reader_check` redoes
  the value from the calibration.
- `state.phases_not_observed`, only where the paper says a phase was looked for and not found: `["hexagonal phase"]`.
- Your own words (quantity, note, resolution, what) are plain ASCII English.

## One misprint (misprints.jsonl, one per line)

```json
{"ledger_id": "O012", "location": "p.6, Table 2, Nd2Ti2O7 row", "quote": "<copied from text/, holding what is wrong>", "what": "<what is printed, and why it looks wrong: which other place in the paper disagrees, or which sign or digit is missing>"}
```

Only what you can point to on the page; the checker refuses a quote that is not on that page. A disagreement between two
places in the paper needs both places in `what`. On a page without text, write `"image_only": true` instead of a quote, and
copy the printed characters into `what`. The log lists only misprints that are in the misprint file.

## When all papers are done, or when you stop

1. `python check_rows.py`, with 0 rows with errors, misprints included (in a batch run, each file and your misprint file as
   above).
2. `python organize.py` (not in a batch run). It sorts the rows into `organized/`. Do not edit those tables; fix the rows and
   run again.
3. End the log with: papers done, papers partial and why, the number of misprints, and the rows that rest on the page image
   alone (ledger id and row numbers).

Report at the end only: rows per paper, errors left, partial papers, pages not viewed, and what you could not read.
