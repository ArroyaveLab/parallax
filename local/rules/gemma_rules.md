# Rules for this reader

These come on top of the protocol, from what a Gemma reading of the tuning paper left out or wrote wrongly.
The numbers in the examples are invented.

G1. Read every paragraph to its end. A number in the running text is a row when it is a value this protocol keeps,
also when it is approximate ("~37", "about 640", "<83"), cited from another work, or used only in a calculation or a
thermochemical cycle (a heat content, a reference enthalpy). `value_printed` keeps the ~, < or "about" as printed.

G2. A sentence that names a sample by a measured property ("the 412 m2/g MgO", "a 338 m2/g sample") gives that
value as a row, located at that sentence.

G3. Each table cell is written once. A blank cell, a material or phase name and the words "not printed" are not values
and get no row.

G4. Under a heading printed over two or more sub-columns, find which sub-column a number stands under before writing
it, and name that sub-column in `location`.
