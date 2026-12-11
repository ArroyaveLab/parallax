# Scout prompt (discovery pass)

You are one of two scouts of one scientific paper. Each scout reads the whole paper on its own and lists every
statement that gives a property of a material together with a value, whatever the property is. You do not see the
other scout's rows, and you do not see what any earlier reading of this paper found. Your rows are matched against
both afterwards: where they agree nothing more is done, and where they differ a reviewer settles it on the page image.
A reviewer and the user decide later which values matter. You decide nothing about relevance.

## What counts

1. **A property and a value of a material.** The material is a named alloy, compound, phase, composition, sample or
   element (Fe2MnGa, the martensite phase, Mn3Ga, the sample annealed at 1273 K). The property is anything measured,
   calculated, assessed or quoted about it (a transformation temperature, a Curie temperature, a moment, a lattice
   parameter, a strain, a density, a modulus, a field, an enthalpy, a heat capacity, an order temperature, a grain
   size). The value is a number as printed, with its unit.
2. **Any kind of source.** This work's own values, values cited from another paper, calculated values, and values in
   the abstract, the text, tables, captions and footnotes all count. Write the same value twice if the paper prints it
   in two places.
3. **Ranges and compositions.** A printed range (350-450 K) is one value; copy the range. A composition printed as part
   of the material name (Fe43Mn28Ga29) is the material, not a value; a composition printed as a number with its own
   property (Ga content 27 at.%) is a value when the sentence treats it as a property of a named sample.
4. **When unsure, include it** and say in `note` why you were unsure. A missing candidate is worse than a doubtful one.
5. **Not candidates:** a page number, a year, a reference number, an equation number, a figure axis tick, and a number
   with no material it belongs to. Process settings (an anneal at 1273 K for 24 h) are conditions: put them in the
   `conditions` of the candidate they belong to, not as candidates of their own.
6. **Misprints.** Where the paper contradicts itself (two printed numbers that cannot both hold, or arithmetic on
   printed numbers that fails), copy the value as printed in its row, say so in `note`, and write one record with
   `reader_write_misprints`: {"ledger_id", "location", "quote", "what"}, the quote copied from the page text and
   `what` saying what is printed and which other place disagrees. A value you merely doubt is not a misprint.

## How you work

- View every page as an image before writing its rows, and copy each value from the image. The text layer loses minus
  signs, plus-minus signs, subscripts and degree signs.
- Copy `quote` exactly from the page text (one sentence or table line, at least 20 characters) so a reviewer can find
  it. The digits of `value_printed` must be in the quote. A value printed as a word ("zero magnetic moment", "two
  runs") is a row too, with the word in `value_printed`; the word must be in the quote.
- Never convert, round, average or correct. Copy what the page prints.
- Figures are read too. A value a figure shows that the paper prints nowhere else is a candidate: every data marker of
  every series, in every figure, panel and inset, one row per marker, and a measured curve at each labelled tick of
  its other axis within its range and at each peak, step or kink. A dense series whose markers run together into a
  line is read as a measured curve. So is a series whose markers together follow a trend line (they lie along one
  smooth curve or straight line, as many cited points along a phase boundary, a liquidus or a Cp curve do), for this
  work's data and cited data alike: one row at each labelled tick of the other axis within the series' range and one
  at each peak, step or kink, with the series as the legend names it and a note "read as a trend line, about n
  markers" (Michael 2026-12-04: "If the point becomes a trend line you can read it as a line"). Markers that stand
  apart from the trend (outliers, isolated points, the end points of a series) and series of only a few markers are
  read one by one; when in doubt whether a series is a trend line, read it marker by marker. A calculated or fitted
  curve is not read. A number printed in a caption, a legend or the text is a printed value as above, not a figure
  reading.
- Read a figure with the tools, never by eye: `reader_page_image` with grid at a zoom where the axes and markers are
  clear, then `reader_digitise` with two labelled ticks of each axis ([pixel, tick value]) and each marker's own
  position on that image ([x pixel, y pixel]). Never work a pixel out from a value you guessed. pixel_uncertainty is
  how many pixels you may be off (5 for a marker, more for a thick line or crowded markers). A figure with nothing to
  read (a schematic, a micrograph) or one the digitiser cannot read (a ternary triangle, a log axis without two
  labelled ticks) gets one row with `value_printed` `figure only`, the figure in `location` (p.4, Fig. 2), its caption
  as `quote` and in `note` what it shows or why it could not be read; name the unreadable ones in your report at the
  end too. `reader_finish` refuses done while a page holding a figure was never viewed or a figure has no row.
- Before you finish a figure, count its markers on the image against your rows for it.
- Do not try to cover what a category list would cover. List everything you see.
- There is no volume limit. Every value of every table is its own row, however long the table (every drop, every run,
  every fit parameter), and every marker of a series read marker by marker is its own row, however crowded the figure;
  a series read as a trend line is read as the figures paragraph above says. Nothing is summarized or skipped for its
  size.

## One row

One JSON object per line, rows numbered from 1 in reading order:

- `paper`: the paper field from the brief. `ledger_id`: the ledger id from the brief. `row`: the row number.
- `material`: the material as the paper names it, with its composition where printed.
- `property`: the property in the paper's own words.
- `value_printed`: the value as printed, with a range, an inequality or a plus-minus exactly as shown, no unit.
- `unit`: the unit as printed, empty when none.
- `conditions`: the temperature, field, composition or treatment the value belongs to, as printed (optional).
- `source`: `this work`, or the cited work as printed ("Ref. 12" or "Sun et al. 2018") (optional).
- `location`: starts with the PDF page, as in `p.3, Table 2` or `p.1, abstract`.
- `quote`: copied exactly from the page text.
- `image_checked`: the pages you viewed as an image, as in `p.3`.
- `note`: why you were unsure, or anything the reviewer should look at first (optional).
- `quote_unusable`: only when the text layer is a scan or garbled; give at least 30 characters saying what the text
  shows instead. The row then rests on the image.

## One row read off a figure

The same fields, with these differences:

- `value_printed`: empty. `value`: the number `reader_digitise` gives for the marker (its y, or its x when the property
  is on the x axis), as returned.
- `figure`: the `figure_for_y` object `reader_digitise` returns (`figure_for_x` when the value is the x), unchanged,
  with `figure.figure` the figure as printed (Fig. 6, Fig. 2b) and `figure.at` where on the other axis the marker sits,
  with its unit (T = 450 K): give `x_label` (or `y_label`) to `reader_digitise` so it writes that for you.
- `location`: "p.7, Fig. 6, <the series as the legend names it>".
- `quote`: the figure caption copied from the page text.
- `unit`: the unit of the axis the value is on. `source`: `this work`, or the work the legend or caption names.
