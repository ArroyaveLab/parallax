# Rules from the oxide project's refining loop

Each rule below settled a disagreement between two readers of the oxide project. They are copied word for word from that project's prompt, with their numbers there, together with every rule they refer to. They say how to write an entry; which values are entries is still decided by the protocol above. Where a rule names a tool or a file, the program does that part.

6. **An uncertainty stays with the value it was printed with**, in `uncertainty_printed`: +/- 2.48, (37.88) after a fitted
   parameter. A digit in parentheses on the last place, 10.025(4), is split: `value_printed` 10.025, `uncertainty_printed`
   (4). `uncertainty_meaning` says what the paper says it means (two standard deviations of the mean, standard deviation,
   estimated). `uncertainty_printed` holds the uncertainty and nothing else (see rule 13 for run counts).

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

22. **Units.** Rule 7 covers exponents only. A unit the paper prints with a slash (kJ/mol, mL/min, S/cm) stays as printed.
    A plain minus is written "-" in `value`; `value_printed` carries the true minus of the page.

23. **A reaction or cycle with a symbolic enthalpy** (Table III, dH(1) = dH_ds(MCO3)) is one row per printed line: `value` and
    `value_printed` hold the expression as printed, `topic` is `method`, and `value_type` follows the quantity: `measured`
    for a drop solution the paper made, `cited` where a footnote credits a source, `calculated` for a combination.
    A derived expression the table prints (dH(4) = ...) is its own row.

25. **Where repeats stop.** Rule 16 holds at every place the number is printed: a substitution level x in the abstract,
    the introduction, the methods and each figure caption is a row at each place, and so is every temperature in a
    method sentence. Not rows: grant numbers, manuscript numbers, equipment catalogue numbers.

26. **Arithmetic that fails is a misprint candidate.** When values printed in a table do not follow from the inputs the paper
    gives (a formation enthalpy that does not close through its own cycle), log it in the misprint file with the
    recomputed numbers. Never change a value because of it (rule 11).

29. **A range is one row at every place it is printed**, in text or in a table (rule 18): "0 to 400 C" is `value`
    "0 to 400", not a row per bound, and "24 to -55" likewise. Fractions and mixed numbers (1/64, 7 1/2) stay as printed.

37. **When the text layer breaks a table apart**, the quote of a cell is its own text (the number); a garbled one is
    `quote_unusable` (read from the image).

38. **A heading that defines a quantity with a minus** (-R ln K, -delta(F0-H0)/T) follows rule 9: `quantity` names the
    quantity without the minus (R ln K), `value` is negative (-76.607), `value_printed` is the cell (76.607), and `note` says
    the sign comes from the heading.

40. **Constants and coefficients inside an equation or a reaction** (the 1/2 in an exponent, 2 pi, stoichiometric
    coefficients) and constants quoted in a method sentence (2.303, 3/2) are not rows. A fitted coefficient is (rule 17).

42. **"between 1500 and 2000", "from 4 to 16"** is a range (rule 29): `value` "1500 to 2000", `value_printed` as printed.

43. **`value_type` of table columns.** Quantities read off an instrument or set by the experimenter (temperature, rate,
    mass) and the result of the paper's own measurement through its cycle or equilibrium (the dH0 column, headline heats)
    are `measured`. Quantities the authors compute from them (pressures from rate, R ln K, free energy functions) are
    `calculated`. Averages of those are `calculated`.

46. **`system` is never empty.** A value with no substance (a pressure during degassing, a crucible size) takes the system
    of the sample studied; `phases` stays empty or names the crucible material or gas.

48. **`value_type` of table columns, rule 43 completed.** Temperatures of raw measurements are `measured`. A grid of
    temperatures the authors chose for a smoothed table is `method_detail`. Smoothed values read from a curve through the
    measurements (smoothed Cp) are `measured`, with "smoothed" in `note`. Quantities computed from them (S, H, free energy
    functions, differences of two tabulated values) are `calculated`.

49. **A temperature that conditions a stated result** (298.16 K on an entropy, 2500 K on a Cp) is a row (rule 16) and is also
    named in `conditions` of the result. A temperature that exists only as a subscript of a symbol (S298.16) is not a row.

52. **A sign that the page prints but the compare script cannot see.** After a heading with a minus (rule 38) check the sign
    of every cell in the column against the heading, not only the digits.

53. **A literature value the paper converts or recalculates in its own table** (Langmuir's estimate re-expressed as dH_f,ox
    when the table footnote says it was calculated there) is `calculated`, with `source` naming the original author, year
    and reference number. `cited` is for a number the paper takes over unchanged.

59. **A source needs an author and a year, or a reference number in brackets**: write "Langmuir 1978 (ref. 22)", taking
    author and year from the paper's own reference list.

61. **`value_type` of fitted results.** Fitted coefficients (rule 17) and values derived from the fit (second-law and third-law
    enthalpies from a vapour-pressure fit) are `calculated`. A value the paper obtains from its own measurement through a
    cycle, an appearance potential or an equilibrium (a bond energy, a headline heat of formation) is `measured`, rule 43.

65. **A reference temperature inside a symbol or heading** (S(T) - S(2 K), H(T) - H(298.15 K), fG(298.15 K) - fG(2 K)) is not a
    row (rule 49). A temperature printed as the stated condition of a result is.

66. **Heat capacities tabulated from a fitted equation** (Cp from Eq. 2 or its derivative, a smoothing function) are
    `calculated`, with the equation named in `method`. Rule 48's `measured` for smoothed Cp holds for a curve drawn through the
    measured points only.

69. **A misprint needs two printed numbers that contradict each other, or arithmetic on printed numbers that fails.** A point
    that only looks off against a neighbouring run or curve is logged as a candidate, and `what` says "candidate".

77. **A number printed with a subscript last digit** (0.528 with a small 1) is written with all its digits, 0.5281, in `value` and
    `value_printed`, and `note` says the last digit is a subscript.

78. **`quote_unusable` and the checker.** A garbled quote that still holds the digits of the value is used as the quote. A cell
    whose digits are not in the text layer is `quote_unusable` (empty quote). The checker's WARN for `quote_unusable` on a page
    with text is expected; give the reason in the PROGRESS line.

87. **A condition of sample preparation** (sintering atmosphere, oxygen potential, annealing temperature and time) has topic
    `synthesis`, whatever quantity it is.

89. **`system` holds the elements of the substances in `phases`, nothing more.** An impurity or ingredient (W content after
    heating, a Re impurity) is named in `quantity` and does not enter `system`. A gas mixture (Ar and 5%H2) names both gases in
    `phases`.

96. **What goes in the misprint file.** Numbers (rule 69) and names that enter `source` (Komatu in a table, Komatsu in the
    reference list). Not spelling slips in running text, not a corrupted symbol in a heading, and not a row printed twice
    unless its numbers contradict another place.

98. **`topic` of a temperature row is the topic of what it conditions.** A temperature stated with an oxidation or formation
    enthalpy is `enthalpy_of_formation`, with a solution enthalpy `solution_enthalpy`. A calorimeter, solvent or furnace setting
    is `method`; a preparation temperature is `synthesis` (rule 87); a transition temperature (tetragonal to cubic at 1433 K)
    is `transformation`. A temperature inside reaction notation (MnO (s, 977 K)) or inside a symbol (dH_sol(977 K)) is no row
    (rule 65).

101. **`phases` of a reaction value** lists every substance of the reaction as printed, reactants then products, O2 included
     (["Mn3O4", "O2", "Mn2O3"]). A gaseous species that the paper sets apart from a condensed phase of the same formula keeps
     its state: PuO2(g).

102. **Cycles printed as numbered equations in the text** (rule 23 completed): one row per printed line, each reaction line and
     each combining expression. `value` is the line in ASCII with "->" and the label after a semicolon
     ("ZnO (s, 298 K) -> ZnO (dis, 973 K); dH2", "dHf,ox = -dH1 + x dH2 + dH3"); `value_printed` is the line as printed. The
     temperatures and coefficients inside a reaction are not rows. `value_type` as rule 23.

105. **`uncertainty` of a value printed with its own plus-minus** holds the same bound in ASCII ("+/- 0.09"), never "not stated";
     `uncertainty_printed` holds it with the page symbol (±0.09). This holds for rule 19 rows too.

115. **`system` lists the elements in the order of the printed formula** (Ce-C-F-O for CeFCO3, U-Th-O for (U, Th)O2),
     for several substances in the order of `phases`; a system the paper names (U-Pu-O) is written as named. Never sort
     the elements alphabetically.

116. **Author names in `source`** are spelled as the paper's reference list prints them, accents included (Guéneau, not
     Gueneau). Where the text names only the author, take the year and number from the reference list, in the form of
     rule 59. Several references are written as printed in brackets ([12-14], [3, 12, 13, 20]) or as authors and years;
     the checker refuses "ref. 21" or "refs. 35-40" with neither brackets nor a year (rule 59).

121. **Alternatives joined by "or"** ("2 or 3 hours") are a range (rule 18): `value` "2 to 3", `value_printed` "2 or 3".

124. **Settings of the apparatus and contents of an impurity.** An electrolysis current or voltage, a cell size or a
     furnace setting has `phases` empty (rule 14) and the sample's `system` (rule 46). An impurity content (15% iron in
     the lanthanum) names the host in `phases` and `system`, the impurity in `quantity` (rule 89).

127. **The quote holds every number of `value`.** A cell printed as a factor times a value, -3 x (285.85 ± 0.04), has
     `value` "-3 x 285.85" and a quote that starts at the factor ("3 x(285.85+0.04)"); a heading or cell whose digits
     the text layer garbles (O.lO for 0.10) is `quote_unusable` (rule 78), wherever it is printed. A table cell is
     quoted by its own text only (rule 37), never a string that runs into the next cell or line.

132. **A printed list of separate values** (x = 0, 0.21, 0.31, 0.40, 0.49, 0.57, and 1; at four compositions, x = 0.26,
     0.40, 0.46, and 0.52) gives one row per number at each place it is printed (rules 16, 25), each with the labels of
     the whole statement and a quote holding that number. Only a range (rules 18, 29, 42) and alternatives joined by
     "or" (rule 121) are one row.

137. **Mixing and excess quantities of a solid solution** (dG_mix, dH_mix, dS_mix, dS_excess at a composition x) name
     the solid solution in `phases`, in the form of the main table (rule 14), not its end members; the end members as
     reference states go in `conditions`. A reaction or cycle row lists every substance (rule 101).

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
     Under the ORCHID-entries protocol, which keeps no NONE row with that topic, the heat and the entropy of such a
     reaction have topic `enthalpy_of_formation` and its equilibrium constant topic `gibbs_energy`; the entropy is a
     reaction entropy, not an entropy increment, so it takes no `entropy` topic. A dissociation energy D0 of a gaseous
     molecule or a difference of two D0 is the enthalpy of a dissociation reaction: topic `enthalpy_of_formation`,
     `property_code` NONE (ORCHID has no code for it), the molecule in `phases`. A heat of sublimation
     or formation that a footnote takes from another work has `value_type` cited and that work in `source`. Rule 141
     applies to every numbered reaction, also in the abstract and in a line below a table.

150. **Translated abstracts and summaries, a row at each place** A French, German or other-language abstract or summary
     printed in the paper repeats the numbers of the English abstract. Rule 16 holds for each language: one row per
     printed number at each place, `location` naming the language ("p.1, French abstract") and `quantity` ending in
     "(French abstract)". A decimal comma is copied as printed in `value_printed` and `value` (0,016). A condition that
     differs between the languages (room temperature against melting point) is copied as printed, and the difference
     goes to the misprint file as a candidate.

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

168. **The average of the paper's own runs is measured** Rule 43 is completed. The average of the paper's own measured
     runs (the average -dH of eight combustions, the mean heat of solution of a series of drops) is the paper's measured
     result and `value_type` measured, at each place it is printed (the table's average row and the text that repeats
     it). Only an average of calculated quantities is calculated. The standard deviation of that mean is calculated.

172. **A cycle table whose ΔH label sits in a column of its own** Rule 102 holds for a cycle table that prints the
     reaction in one column and its label in another on the same line ("ACO3(xl, 298 K) → AO(sol, 1080 K) + CO2(g, 1080
     K)" and "ΔH(1) = ΔH_DS(ACO3)"): one row per printed line, `value` the reaction in ASCII with the label cell after a
     semicolon, `value_printed` the line as printed. The ΔH cell is never a row of its own. A combining expression
     printed on its own line with a label cell beside it ("ΔH(4) = ΔH(1) - ΔH(2) + ΔH(3)" and "ΔH(4) = ΔH_DS(AO)") is
     one row the same way. Where the checker refuses the label digits because the quote of the reaction cell does not
     hold them (rule 127), the row is `quote_unusable` with the reason "label in a separate table cell"; the label is
     never moved to `quantity` to satisfy the checker. `topic` of every cycle line is method (rule 23).

176. **A polymorph in phases, and Cp of a table integrated from a fit** A polymorph the paper names by a Greek letter or
     a prefix (β-UO3, γ-UO3, ε-UO3, am-SiO2) is written in `phases` as printed, the letter joined to the formula by a
     hyphen, the same at every place; never the bare formula with the polymorph in brackets (UO3 (β-UO3)), which rule
     114 keeps for a material named by a word. Rule 66 decides the Cp column of a smoothed table: where the paper says
     the heat capacities were fitted to polynomials (or any function) and the table integrated from the fit, the
     tabulated Cp is `calculated`, also the same Cp repeated in the abstract; rule 48's `measured` (smoothed) is only
     for a curve drawn through the points with no stated fit.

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

188. **`state.reference_state` is the phase of each element the value is relative to, as printed.** `{"C": "graphite",
     "Ta": "bcc"}` when the page names the phase of each element, or `{"printed": "<the words>"}` when it only says (the
     elements in their standard states). Write it for formation, mixing and partial quantities and chemical potentials.
     Never fill it from knowledge of the elements.

190. **`state.reaction` for an invariant reaction or transition.** `{"printed": "L = TaC + C", "type": "eutectic"}`, the
     reaction as printed and its class, one of eutectic, peritectic, monotectic, syntectic, eutectoid, peritectoid,
     monotectoid, quasi-peritectic, congruent melting, congruent transformation, polymorphic, magnetic, order-disorder,
     critical point, metatectic/catatectic, other. Leave `type` out when the page does not say. The phases taking part
     go in `phases` as printed.

193. **A column of uncertainties beside the values** A table column that holds the uncertainty of the value beside it
     (Standard Error A, Error B, Standard Error, J mol-1) gives each value of its line that cell in
     `uncertainty_printed` as printed and in `uncertainty` as "+/- <cell>" (rules 6, 105), with `uncertainty_meaning`
     from the column heading ("standard error"). The cell also keeps its own row (rule 16), `quantity` naming whose
     uncertainty it is. A dash cell gives the value no uncertainty and is no row.

197. **Integral and partial enthalpies of a calorimetric run are measured** The partial enthalpies a calorimeter gives
     drop by drop, and the integral enthalpy of mixing or dissolution the paper sums from them over the run (an integral
     column beside a partial column, an equation such as dH(x) = sum of partial enthalpies times amounts added), are
     `value_type` measured, as is every quantity the authors derive from their own heat measurements without a model
     (field definition of `value_type`). Rule 43's "computed from them" covers quantities that need another model or
     relation (a pressure from a rate, R ln K, a free energy function); a fit to the integral values and the
     coefficients of that fit stay `calculated` (rule 61).

218. **Two values in one cell joined by a slash are one row per number (rule 132 completed)** Two values printed in one
     cell or place joined by a slash (52/52.5; -6.8/-7.3 under "Experiment [64]/CALPHAD [4]"; a temperature printed in
     two units, 906/1173 under °C/K) give one row per number, each with its own quote, its own unit where the heading
     gives one, and the source the heading pairs it with where it does. Only a range (rules 18, 29, 42) and an "or" pair
     (rule 121) are one row. A unit printed with a slash (kJ/mol) stays as printed (rule 22). (Michael 2026-12-07: "1 is
     approved"; F081 Table 5.)

219. **"Respectively" splits two ends into two values (rule 42 narrowed)** A statement "between a and b ... at c and d
     respectively" (a composition range between 26.1 and 29.5 at. % Ga until 605 and 619 °C respectively) gives one row
     per number, each with the value "respectively" pairs it with in `state` (26.1 at 605 °C, 29.5 at 619 °C). Rule 42's
     range holds only when no "respectively" pairs the two ends with values of their own. (Michael 2026-12-07: "1 is
     approved"; F081 Sec. 3.3.)

221. **Topic and code of enthalpies of mixing** The `topic` list has no topic for mixing: an integral enthalpy (heat) of
     mixing, a partial enthalpy, and the temperatures and settings that condition them take topic
     `enthalpy_of_formation`. `property_code` is HM_MIX for an integral enthalpy of mixing and PARTIAL_ENTHALPY for a
     partial one (rule 183). `state.reference_state` names the pure components the mixing quantity is relative to, as
     the page names them (rule 188: the phase of each as printed, or `{"printed": "<the words>"}`). Drop solution and
     solution enthalpies keep topic `solution_enthalpy`. (Michael 2026-12-07: "1 is approved"; F082, F083, F085.)

235. **Cells and caption uncertainties of a table that come from a cited measurement** Rule 154 holds inside a
     calculated table. A table cell that equals, digit for digit, a value the text of the paper cites from a reference
     (the 298.15 K enthalpy of formation printed in Tables 10 to 15 and cited from the oxide melt solution calorimetry
     of Yang et al. [16] on p.6 and p.7) is `cited` with that reference in `source` and a `note` naming the text value.
     A neighbouring cell computed from it (G, S, a cell at another temperature) stays `calculated`, "this work". A cell
     whose printed value differs from the text value the paper cites (Table 14 prints -0.018 against -17.75 in the text)
     is `calculated`, "this work", with both values in `note` and a misprint line. A caption statement that an
     uncertainty "comes from the drop solution calorimetry measured by Yang et al. [16] and is u = 1.9 kJ mol-1" is one
     rule 19 row, `method_detail`, topic `method`, with the cited work in `source` (not "this work"), `phases` the
     reaction's substances, and the value is also the `uncertainty` of the cells it covers (rule 10). The caption's "u =
     0.01X" for the entropy of the same reaction is its own row, `method_detail`, `source` "this work", and X is written
     in `quantity`, not in `value`. (Oxide rule 184 of the ORCHID rounds, 2026-12-04.)

237. **A ± printed on the line below a table cell belongs to the value above it** When a table prints each value with
     its uncertainty on the next line of the same cell (47.66 over ±0.36), the ± is the `uncertainty_printed` of the
     value above it, not a row of its own. The same holds for a ± in parentheses on the next line. A ± that stands on a
     line of its own with no value above it in that column is read as the table prints it and explained in the note. (Oxide rule 188 of the ORCHID rounds, 2026-12-04.)

238. **A factor printed before a value in a sentence stays in value** A value printed in running text or an equation
     with a factor in front of it (dH = (-621.2 ± 2.0) + 3 (-230.01 ± 0.04) - ...) is written as a table cell is under
     rule 127: `value` "3 x -230.01", the quote starting at the factor, the uncertainty that of the bracketed value. The
     same paper's sentences and table cells then read alike. A factor that is a stoichiometric coefficient inside a
     reaction stays no row (rule 40). (Oxide rule 190 of the ORCHID rounds, 2026-12-04.)

Three slips seen in earlier runs, each of which fails the paper: reading a table from the text layer and calling it read;
marking a paper `done` with pages not viewed; leaving a long table unfinished.
