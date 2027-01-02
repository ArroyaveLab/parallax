# parallax

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24793870.svg)](https://doi.org/10.5281/zenodo.24793870)

Two independent readers extract every printed value from a paper, and a reviewer settles each place where they
disagree on the page image. parallax keeps the readers apart, compares their readings, and follows every paper and
every disagreement in a ledger until it is concluded. The settled disagreements become new prompt rules, so the next
paper's readers disagree less.

When only what an assessment needs is wanted, a project can instead use the short ORCHID-entries prompt: the readers
write only values with an ORCHID property code and the calorimetric values ORCHID has no code for
(see [ORCHID entries only](#orchid-entries-only-the-short-protocol)).

A third reader, the scout, reads the same paper without the prompt's categories and lists every property of a material
printed with a value, so values nobody asked for are not lost. Each of its candidates is linked to a pair row or left
for a person to decide; nothing is dropped without that decision, and a relevant one becomes a prompt rule
(see [The scout](#the-scout-a-third-reader-for-values-nobody-asked-for)).

Named for the shift between two views of one object: the readings are the two views, and their difference is what
gets measured.

It grew out of the extraction of measured values from original papers on oxide thermochemistry for ORCHID, the open
CALPHAD database project at Texas A&M University (2026), where the rules were written for thermodynamic values.
Most of them hold for any printed number (copy exactly, read from the page image, keep a value with its uncertainty, a
range is one row). A second, short profile (ORCHID entries) is bundled beside the full one; a general reading core
for other domains is still to come.

## How it works

1. **Two readers, kept apart.** Each reader (an AI agent) gets a sealed packet with one paper and the prompt, and
   nothing else. It views every page as an image and writes one row per printed number.
2. **A checker tests each reading against the PDF.** It is a program, not a judgement: the quote must be on the page,
   the number in the quote, the digits as the page prints them, and an uncertainty printed beside a value must be in
   its row. A reading is handed in only with 0 errors.
3. **The readings are compared.** Rows are paired by page and printed number; every value one reader has and the
   other lacks, or reads differently, becomes a disagreement.
4. **A reviewer settles every disagreement on the page image.** The ledger records the verdict (reader A, B, both or
   neither), the cause (reader slip, unclear rule, text layer, misprint in the paper, pairing artifact) and who decided.
   A paper is filed only when nothing is left open.
5. **Unclear rules become new rules.** Where both readers followed the prompt and the prompt allowed both readings, the
   reviewer writes a numbered rule, and the next paper cannot be packed until that is done.

**What the rules extract.** The bundled prompt (rules 1 to 191) is written for measured thermodynamic data in papers on
oxide chemistry: enthalpies of formation, heat capacities, entropies, solution enthalpies, transition temperatures. The
readers write every printed number, each measured result with its uncertainty and what the paper says that uncertainty
is, the conditions that go with it (temperature, pressure, solvent, sample composition), method details, and values
taken from other work (marked cited, with that work named). Each row keeps the value as printed, its kind (measured,
calculated, cited, method detail), the chemical system and phases, the place (page, table, figure) and a verbatim
quote. Most rules are about reading exactly rather than about chemistry, so a new profile can aim the same machinery
at other values.

**Who did what so far.** The reviewer role is built for a person. In the ORCHID rounds an AI reviewer (Claude Opus)
settled each disagreement on the page image under the researcher's oversight, and the ledger records who decided each
one. The readers were Claude Sonnet agents, and the prompt was refined for them.

**Models.** parallax-mcp speaks the Model Context Protocol, so any MCP-capable agent can drive it, and the command line
hands readers plain folders that any model or person can fill. A reader must read page images and work through a long
prompt until the checker reports 0 errors. The independence of the readings rests on the client too: the agent file
`.claude/agents/parallax-reader.md` gives a Claude Code reader the reader tools and nothing else, and another client
needs the same restriction so that a reader cannot open the other reading. Two readers from different models should
share fewer blind spots than two from one. Tested so far with Claude models only; the prompt and the checker can be
refined for other values and other models.

## Projects and extractor folders

```
python -m parallax setup
```

asks where projects should live (Downloads is offered, since PDFs usually arrive there), the project's name, the
name of its first extractor folder, and the prompt to start from (the bundled oxide thermochemistry prompt if none).
The location is kept in a settings file (`%APPDATA%\parallax\config.json`), so it is asked once.

```
Downloads\ORCHID\                      the project
    project.json
    prompt\PROMPT.md, example_rows.jsonl     one prompt for every extractor folder, refined by the loop
    prompt\history\, rules.jsonl             earlier prompts and the rules the loop added
    originals_extractor\                 an extractor folder
        papers\                          put PDFs here; paper_list.csv lists each with its fingerprint
        output\                          settled rows
        packets\, readings\, ledger.jsonl    the readers' sealed work, the comparisons, every step
    ree_extractor\                       another extractor folder, same prompt
```

A PDF is never copied. It is entered where it sits, in `papers\` or anywhere else by its path, with its sha256;
every read checks the fingerprint, and a moved or changed PDF is refused with its path named. An existing extraction
folder (a `paper_list.csv` and a `papers\` folder) can start an extractor folder: its PDFs are entered under their
own ids where they sit, and nothing is written into it.

```
python -m parallax new-extractor ORCHID ree [--from <existing extraction folder>]
python -m parallax --in ORCHID/originals add              every new PDF in papers\ (ids P001, P002, ...)
python -m parallax --in ORCHID/originals add <pdf> --id O074 --doi 10.xxx
python -m parallax projects
```

A folder made before projects existed (its own `prompt\` inside) still works on its own, with `--project <folder>`.

## How a paper moves

| Stage | What happens | Command |
|---|---|---|
| listed | the paper is entered | `parallax list O074` |
| packed | each reader gets a folder with only that paper and the prompt | `parallax packed O074 --reader A --prompt-version ...` |
| reading | the readers work, each unaware of the other | `parallax returned O074 --reader A --status done` |
| checking | each reading goes through the row checker until it has 0 errors | `parallax check FOLDER`, then `parallax checked` |
| settling | the readings are compared; every line that is not agreed is a disagreement | `parallax compare`, `parallax items`, `parallax settle` |
| learning | after filing, every disagreement settled as "rule unclear" gets a prompt rule or a reason for none | `parallax file`, `parallax rule` |
| concluded | nothing is left open | `parallax status` |

A paper may instead be dropped with a reason. The ledger (`ledger.jsonl` in the project folder) is append-only and is
replayed on every load, so a step cannot be skipped and a hand edit that breaks the order is refused. Each settlement
records the verdict (A, B, both, neither), the cause (rule_unclear, reader_slip, text_layer, pairing_artifact,
misprint), what was looked at, and who decided.

## Setup

```
conda create -n parallax -c conda-forge python=3.12 pytest
conda activate parallax
pip install -e .
python -m pytest
```

pymupdf comes from pip. On Windows with Smart App Control the conda-forge pymupdf DLL and the generated
`parallax.exe` launcher can be blocked; `python -m parallax ...` works in either case.

## parallax-mcp, the MCP server

Same design as orchid-mcp and orchid-sage: a small JSON-RPC server over stdio, no MCP SDK needed.

```
python -m parallax_mcp                      projects at the location in the settings file
python -m parallax_mcp --project <folder>   one standalone folder, the older way
```

Project tools: `setup_location` (the agent asks the user where, suggesting Downloads), `new_project` (asks for the
name), `new_extractor`, `list_projects`, `use_extractor`, `add_papers` (PDFs where they sit).

Reviewer tools: `status`, `add_paper`, `pack` (builds the two sealed packets and returns one key per reader),
`reopen_reading`, `compare`, `items`, `show_item` (both readers' rows and a crop of the page where each row's quote
sits), `settle`, `reopen`, `file_paper`, `drop`, `report`, and the refining loop below: `get_prompt`, `add_rule`,
`rule_outcome`, `scoreboard`, and for ORCHID: `phase_labels`, `map_phases`, `export_orchid`.

Reader tools take a key and reach only that key's packet: `reader_brief` (the paper and how to work, then the
prompt as packed and its examples in parts of at most 24,000 characters, since a tool result over about 50 KB
reaches an agent only as a file it cannot open), `reader_page_image` (with `grid`, a pixel ruler on the image),
`reader_digitise` (values of points read off a figure), `reader_page_text`, `reader_write_rows`, `reader_fix_rows` (replace or delete rows by the
line number the check gives, all or nothing, rows renumbered after), `reader_read_rows`, `reader_write_misprints`,
`reader_check`, `reader_finish` (done needs 0 errors; partial needs a note and is only for a reading the system cut
off; after it the rows are locked). Only a
key's hash is stored, and packing again issues new keys. The agent `.claude/agents/parallax-reader.md` is given the
reader tools and nothing else, so a reader cannot open files, the ledger or the other reading.

One paper, run from a Claude Code session with the server connected:
1. `use_extractor` (or `new_project`), `add_papers`, then `pack`. A reader's packet keeps the prompt as it was at
   packing.
2. Start two `parallax-reader` agents in parallel, each told only its key.
3. A reader that finished partial, or with errors it could not fix, is reopened with `reopen_reading` (before
   `compare` only): a new key for that reader, its own rows and finishing note, the prompt it was packed with. The
   reason stays in the ledger and is never shown to the reader, so the two readings stay independent. A reading cut
   off before `reader_finish` resumes with a note of its rows by page, so a reader that wrote the text of every page
   before the long tables does not write those pages again. There is no volume limit: `compare` refuses a partial
   reading, and the checker names a page where most printed decimal numbers have no row (a skipped table).
4. `compare`, then for each item `show_item` and `settle`; read the readers' misprints with `misprints`; write the
   settled file; `file_paper`. The agent `.claude/agents/parallax-reviewer.md` does the comparing and settling with
   the reviewer tools only; it proposes rules and leaves adding them, filing and scout decisions to the user.
5. For each disagreement settled as rule_unclear, `get_prompt`, then `add_rule` (or `rule_outcome` declined, with
   the reason). The next paper cannot be packed until this is done.
6. `report` writes `report.html` in the project folder: every paper's stage, disagreement per prompt version with a
   chart of its causes, the rules added and declined, and what is still open. From the command line:
   `python -m parallax report`.

## The refining loop

Each round should leave the readers less to disagree about. A disagreement settled as `rule_unclear` (both readings
follow the prompt, and the prompt allows both) is the kind a rule removes; a `reader_slip` is what two independent
readers are there to catch, and needs no rule.

- The loop is the project's: a rule from any extractor folder goes into the one project prompt, and every extractor
  folder waits for it.
- `add_rule` writes the next numbered rule into `prompt/PROMPT.md`, right after the last rule's own lines.
  A rule for something the comparison makes no item of (labels such as value_type, topic or source; rows the checker
  refused) gives a `basis` instead (the papers and rows it comes from), kept with it in `prompt/rules.jsonl`.
  It names the disagreements it settles, keeps the prompt before the change in `prompt/history/<version>.md`, logs
  the rule in `prompt/rules.jsonl`, and records the rule against each disagreement in the ledger. A rule naming an
  unknown, unsettled or already-answered disagreement is refused and changes nothing.
- `pack` refuses while any filed paper still has a rule_unclear disagreement without a rule or a declined reason, so
  the next round is always read with the refined prompt.
- `scoreboard` gives, per prompt version, the share of compared lines the readers disagreed on and the share that
  were rule_unclear. The loop works when that share falls from one round to the next.

## The scout (a third reader for values nobody asked for)

The pair extracts what the prompt asks for. The scout reads the same paper with its own prompt
(`profiles/scout/PROMPT.md`, or `prompt/SCOUT.md` in the project) and lists every property of a material printed with a
value, whatever the property. It never sees the project prompt or the pair's rows.

- `pack_scout` returns one key for a `parallax-scout` agent (tools: the reader tools). Candidate rows are checked
  against the PDF like pair rows (quote in the text, digits in the quote, page exists).
- `filter_candidates` links each candidate to the pair row that prints the same value on the same page with a matching
  quote (`covered_by`, shown by `candidates include_covered`). Every other candidate is open. Nothing is dropped.
  The scout quotes whole text-layer lines where a reader quotes a cell or a clause, so quotes are compared as words
  and numbers: one inside the other, three words in a row around the value, or one table cell of the scout's line
  (with a minus the text layer prints as "2"). The value is read before any plus-minus ("415 ± 5" is 415).
- The user decides every open candidate (`candidates` groups them by property; `decide_candidates` takes
  relevant, not_relevant with a reason, unsure, or not_covered for a wrong link, always with the user's own words, which
  the ledger keeps). A paper is not concluded, and no new reading is packed, while a candidate is open.
- A relevant candidate needs a rule for the pair (`add_rule` with `candidates`) or a declined reason (`rule_outcome`),
  so the next round reads for it. `scoreboard` adds, per prompt version, the candidates found, covered, relevant,
  not relevant and undecided, and the share of compared lines that were relevant finds.
- `scout/<paper>.jsonl` in the extractor folder holds every candidate with its link, decision, the user's words and rule.

The same from the command line: `python -m parallax add-rule O074-012 O074-015 --title "..." --text "..." --by Opus`
and `python -m parallax scoreboard`.

To connect the server to Claude Code, register it as an MCP server named `parallax-mcp` (for example
`claude mcp add parallax-mcp -- python -m parallax_mcp`) and copy `.claude/agents/parallax-reader.md`, `parallax-scout.md` and `parallax-reviewer.md` into
`~/.claude/agents/` or the project's `.claude/agents/`, so the reader and scout agents exist.

## ORCHID thermodynamic states

A value of a thermodynamic property means little without the state it holds in. ORCHID's contribution format
(`contributions/SCHEMA.md` of orchid-data, type B) stores each value with its property code, temperature, pressure,
composition, reference state and the evidence for it. Readers now write the same things, as the page prints them.

- Every row carries `property_code` (one of ORCHID's codes, or `NONE` for a row that is not a value of a state) and a
  `state` object with `temperature_printed`, `pressure_printed`, `composition`, `phase_compositions`,
  `reference_state`, `reaction` and `unit_basis`. A key the page does not support is left out, never filled from what is
  usual. Rules 183 to 191 of the bundled prompt say how.
- `reader_check` holds the state to the page like the value: the digits of a printed temperature or pressure must be in
  the quote or on the page, a state key it does not know is refused, and a coded value without a state is a warning.
- `export_orchid` (and `parallax.orchid_export`) turns the concluded rows of a project into ORCHID type B records. It
  converts and never guesses. Units go to ORCHID's release unit (kJ/mol of atoms, J/mol/K, K, and so on), a printed 298 K
  becomes 298.15 K, a formula label gives the composition, and the quote is clipped to 240 characters around the value.
  Whatever the paper does not give is listed with a code (`temperature_missing`, `reference_state_missing`,
  `unit_basis_unstated`, `composition_mass_percent` and others) in `<name>_not_exported.jsonl` and
  `<name>_report.json`, so a missing state is a visible gap and not a default. Rows with code `NONE`, the values an
  assessment needs that ORCHID has no code for, are listed in `<name>_uncoded.jsonl` and counted by topic in the
  report, so the kinds that recur can be proposed to ORCHID as new codes.
- The records are checked by ORCHID's own validator in the tests when a checkout of orchid-data is given in the
  `ORCHID_DATA` environment variable.

The state rules come from ORCHID's schema and were not produced by the refining loop. They were first run in 0.4.0, on
three papers (5 to 15 pages, up to about 2,100 settled rows each); settled rows from before 0.3.0 carry no state and
export nothing.

## Figures and phases (0.5.0)

Until 0.5.0 a figure got one `figure only` row and its points were never read. Now they are.

- A value read off a figure carries a `figure` object: the figure's name, the position read (`at`), `how`
  (`digitised` or `by eye`), a positive `reading_uncertainty`, and for a digitised reading the calibration. The checker
  redoes a digitised value from its calibration. Only measured data (this work) or cited data (another study, named
  in `source`) is read; a calculated curve is not.
- `reader_page_image` with `grid` draws a ruler every 50 pixels on the image (the PDF is not changed), and
  `reader_digitise` turns two ticks of each axis and the marked points into values, linear or logarithmic. The
  uncertainty is the pixel uncertainty (5 pixels by default) carried through the slope. Read by eye against the grid,
  the markers of Fig. 6 of La Roca et al., J. Alloys Compd. 688 (2016) 594, came within 0.011 J/K mol of the values
  its Table 1 prints.
- `compare` pairs figure rows by figure and position on the axis and calls them agreed when they differ by less than
  the two reading uncertainties together.
- ORCHID's release does not yet take figure values, so the exporter converts them and holds them apart in
  `<name>_figure_values.jsonl`. A figure of another study's data is a gap (`figure_value_cited`): the value goes back to
  that study.
- Every phase of a state carries its printed label and, where ORCHID's phase registry (`phases/systems` of
  orchid-data) gives one, its `model_phase`: by a TDB phase name, a standard name (fcc, bcc, hcp, sigma, a1 to a3), a
  liquid, a unique compound formula, or the user's decision recorded with `map_phases` in the project's
  `phase_map.json`. `phase_labels` lists what is mapped, what is not (with the registry's phases to choose from), and
  the systems the registry does not have. `state.phases_not_observed` holds phases the paper looked for and did not find.
- `reader_check` warns when a sample composition stands where a phase belongs, a transition names one phase (a
  magnetic one names both states), the elements are named as phases, or a phase word is printed nowhere in the paper.
  The exporter refuses the first two (`phase_is_a_composition`, `reaction_phases`).
- Exporter fixes: one unit parser for kJ, J and cal per mol, mol f.u., g-atom and eV/atom, per K or not; the ℃ sign;
  a comma read as a thousands separator only when the paper prints decimal points elsewhere; a pure element needs no
  stated unit basis.

## Priority passes (0.6.2)

Every row gets a priority from the reader's own labels: 1 the values an assessment needs (any ORCHID property code
other than a lattice or volume value, and the thermodynamic topics), 2 material properties that cross-check
thermodynamic results (lattice parameters, molar volume, bulk modulus, density, thermal expansion), 3 adjacent
information (hardness, grain size and the like, samples and method settings). Nothing is dropped, only ordered.
`compare` counts the disagreements by priority, `items` lists priority 1 first with `open_by_priority`, and `settle`
and `settle_many` refuse a priority 2 or 3 item while a priority 1 item of the same paper is open. A second look at a
settled item is always allowed.

## ORCHID test notes (0.6.1)

0.6.1 answers the notes from a one-paper ORCHID test (issue #1, Liu et al. 2016, Bi-Ni and Bi-Ni-X).

- `evidence_class` follows the reader's value type and method: measured is experimental; calculated is dft when the
  method names a first-principles calculation and model otherwise (CALPHAD, SGTE unary data); a cited value takes the
  class its printed method names, and stays unspecified when no method is printed or it names both an experiment and
  a calculation.
- Phase labels are mapped with the paper labels ORCHID's registry files under each phase: this paper's own label
  first, then the usual rule, then a label other papers file under one phase only. `(Bi)`, `BiNi` and `fcc(Ni)` of
  Bi-Ni now map to RHOMBOHEDRAL_A7, BINI_B81 and FCC_A1.
- `PHASE_COMPOSITION` and `PHASE_ASSEMBLAGE` rows are exported, with the compositions in the state (the compositions
  of invariant points among them). A printed composition uncertainty is not carried and the report says so.
- The misprints the readers note are shown to the reviewer: counted in `compare` and `items`, listed by the new
  `misprints` tool, and in a section of the report page.
- A reviewer agent, `.claude/agents/parallax-reviewer.md`: compares, settles on the page image and reads the
  misprints; it proposes rules and leaves adding them, filing and scout decisions to the user.

## Fe-Mn-Ga rounds (0.6.0)

0.6.0 comes from the Fe-Mn-Ga rounds, about 50 papers on magnetism and phase equilibria read by two readers and a scout.

- The bundled prompt has rules 192 to 214, written by the refining loop during those rounds: settings of a
  calculation and of a measurement, the phases of a transition and of a state, numbers in a figure legend, markers that
  follow a trend line read as a line, a measured curve read at its ends and at its minima, space groups, each
  coefficient of a function its own row, an angle in degrees and minutes as one value, and curves that are not read (a
  bare line credited to earlier work, a curve computed from other plotted curves).
- A figure point whose origin the paper does not give (no legend, results of this and earlier work together) is
  `other`, with a note saying why. A figure row on a scan passes without `value_printed`.
- `reader_finish` refuses `done` while a page holding a figure was never viewed or a figure has no row.
- `reopen_reading` takes an optional task that the reopened reader sees in its brief, resumes the scout, and
  `filter_candidates` refuses a partial scout. `extend_reading` hands out a new key when the extending agent stopped.
- Scout candidates are linked by page and every number of the value when no quote can agree (`match_kind`
  `by_page_and_numbers`, a weaker link, shown to the user). A scout row on a scan may leave the quote empty when
  `quote_unusable` says why.
- Page images are capped by pixels and bytes, so a very large scanned page still reaches the reader (`render.py`).
- The ledger is locked while an event is appended and each event is checked against the file as it is, so many agents
  can write at once. A reader cannot empty its own file with a replace or rewrite misprints already compared.
- Readers and scouts are told never to fill or change a field only to pass the check.

## ORCHID entries only (the short protocol)

The full protocol writes every printed value. When only what an assessment needs is wanted, a project can use the
short ORCHID-entries prompt instead, with the usual reader agents:

```
python -m parallax setup --name <name> --profile orchid_entries      or new_project(name, profile="orchid_entries")
```

The readers then write only values with an ORCHID property code, and the calorimetric values ORCHID has no code for,
with code `NONE`: solution and drop-solution enthalpies, reaction enthalpies and the lines of a thermochemical cycle,
formation values from oxides or other compounds, combustion enthalpies, dissociation energies of gaseous molecules,
reaction Gibbs energies, entropies and equilibrium constants, entropy increments and mean specific heats, and the surface
energetics of fine-grained phases (surface
and interface energies and enthalpies, excess enthalpies, surface free energies, entropies, stresses and tensions, water
adsorption and immersion enthalpies, polymorph crossover sizes, and the areas, sizes, water contents and angles they are
derived from, topic `surface_energetics`). A value shown only in a figure is read off the figure; a
value also printed in the text or a table is not read again from the figure. The prompt's first line,
`<!-- parallax scope: orchid_entries -->`, sets the scope for every packet made from it:

- the checker refuses a row without a code, and `NONE` on anything that is not one of those calorimetric values;
- a table or figure with no row is no error, but the reader names each one in its finishing note with what it holds;
- the brief carries its own working note, which replaces "every printed value" for this scope.

Coded rows were 12 to 39% of the settled rows of the full passes we ran, so a short pass costs much less. The full
pass can still follow later on the same papers. Compare, settle, file and the refining loop work as in the full
protocol.

## Open models as readers (in testing)

`parallax.local_reader` lets an open vision model served by vLLM read a paper in place of a reader agent, two
readings made to differ: the program keeps the pages, rows, checker and fixes, and the model reads one page image at
a time. Inkling 2 Mini reads the text and tables and Muse Glimmer 1.5 30B the graphs; Gemma 4 31B was tested too. It
reads with the short ORCHID-entries prompt (`--profile orchid_entries`: only values with an ORCHID property code,
and the calorimetric values ORCHID has no code for). Setup on the Grace, Sol and VISION clusters, the scores on
the surface energetics and oxide papers and the LoRA fine-tuning are in [local/README.md](local/README.md). No fine-tuned adapter is released yet. `parallax.prohibited` refuses models from
developers on the Texas prohibited technologies list (Qwen, DeepSeek, GLM, Kimi and others) and models built on them.

## Contents

| Path | What is in it |
|---|---|
| `src/parallax/state.py` | the ledger: stages, events, refusals |
| `src/parallax/config.py` | the settings file: where projects live, names of projects and extractor folders |
| `src/parallax/project.py` | projects, extractor folders, PDFs in place, sealed packets and keys, the loop |
| `src/parallax/profiles/` | the bundled prompt, oxide thermochemistry and Fe-Mn-Ga (rules 1 to 214) |
| `src/parallax/profiles/orchid_entries/` | the short ORCHID-entries prompt, for an ORCHID pass |
| `src/parallax/local_reader.py`, `local/` | open models as readers, on a cluster, and their fine-tuning |
| `src/parallax/prohibited.py` | refuses models from developers on the Texas prohibited technologies list |
| `src/parallax/compare.py` | pairs the two readings by page and printed number |
| `src/parallax/rows.py` | the row checker; it also runs on its own as `check_rows.py`, so it imports nothing from parallax |
| `src/parallax/orchid_export.py` | settled rows to ORCHID type B records, with the gaps listed |
| `src/parallax/figures.py` | the pixel grid on a page image and the digitising of figure points |
| `src/parallax/render.py` | page images within the size an image can travel back to a reader |
| `src/parallax/report.py` | the one-page report |
| `src/parallax/cli.py` | the commands above |
| `src/parallax_mcp/server.py` | parallax-mcp |
| `.claude/agents/parallax-reader.md`, `parallax-scout.md`, `parallax-reviewer.md` | the reader, scout and reviewer agents |
| `examples/walkthrough.ipynb` | one round with two readers and a scout, the user's decision on the scout's candidate, and a refined second round on a generated paper, with its outputs; rebuilt and run by `scripts/build_walkthrough.py` (needs `pip install -e .[notebook]`) |
| `tests/` | planted cases for the checker (on a generated PDF), the comparison, the ledger, the commands and the server |

## Status

On main since 0.6.2, not yet a release: the short ORCHID-entries protocol (a bundled profile chosen when the
project is made, with a checker scope that refuses rows outside it) and open vision models as readers (in testing,
no fine-tuned adapter released). 300 tests pass; 5 more need a checkout of orchid-data and are skipped without it.

Version 0.6.2 (2026-12) settles the values an assessment needs first (priority passes). Version 0.6.1 answers the notes of a one-paper ORCHID test: evidence classes, registry paper labels, exported phase compositions, misprints shown to the reviewer and a reviewer agent. Version 0.6.0 comes from the Fe-Mn-Ga rounds: rules 192 to 214, figure points of unstated origin, a
locked ledger for many agents at once, and reopened readings told what to read. Version 0.5.0 reads figures and checks the phases of a state: values read off a figure with a pixel grid
and their calibration, phase labels mapped to ORCHID's phase registry, and warnings for a composition, a single
phase or an unprinted phase word where the phases of a state belong. The figure and phase tools are checked on one
figure of a real paper and in the tests; they have not yet been through a two-reader round. Version 0.4.0 comes from the first run of the scout and the state rules on real papers: the scout's
candidates now link to the pair's rows (none did before), a value printed as a word is a candidate, a
partial reading is refused by `compare` and reopened until it is done, a resumed reading is told which pages already
have rows, and the checker names a page whose table was skipped. Version 0.3.0 added the ORCHID thermodynamic state to every row and the export to ORCHID records. Version 0.2.0 added the scout. Version 0.1.0 was used for ten rounds of the ORCHID originals extraction: 35
papers read by two independent readers through parallax-mcp, every disagreement settled on the page image, the prompt
refined from 112 to 182 rules along the way. The scout and the state rules (183 to 191) were first run on three papers for 0.4.0. The tests carry planted faults for the checker, the figure readings, the fingerprint check, the packing block, the comparison
lock on reopening and the renumbering of fixed rows.

Next:
1. Split the full prompt into a general reading core and domain profiles. The short ORCHID-entries profile exists;
   the rules of the full one were written for thermodynamic values, but most hold for any printed value.
2. Independence measures: reader variants (another model, now in testing as open-model readers; page order, image first) and planted pages with known
   answers, to catch two readers agreeing on the same wrong value.

## Citation and license

Code is under the MIT license (`LICENSE`). The bundled prompt, the example rows and the outputs of the walkthrough
notebook are data, released under CC BY 4.0. Both are copyright 2026 Michael E. Bustamante and Raymundo Arróyave. Version 0.1.0 is archived on Zenodo, and `CITATION.cff` gives the same
citation (GitHub's "Cite this repository" button):

> Bustamante, M. E., & Arroyave, R. (2026). parallax: two independent readers and a reviewer for extracting printed
> values from papers (Version 0.1.0) [Software]. Zenodo. https://doi.org/10.5281/zenodo.24793870

The DOI above is that of Version 0.1.0; Versions 0.2.0 to 0.5.0 get their own DOI when their Zenodo record is published. The DOI 10.5281/zenodo.24793869 names all versions together and always resolves to the newest.
