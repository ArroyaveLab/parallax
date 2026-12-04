import json

from parallax.compare import compare, compare_paper, first_number


def r(page, value, compound="La2TiO5", unc=""):
    return {"pdf_page": page, "value_printed": value, "compound_printed": compound, "uncertainty_printed": unc}


def test_first_number_reads_printed_forms():
    assert first_number("−105.26") == "-105.26"
    assert first_number("-1,826,798") == "-1826798"
    assert first_number("2,5") == "2.5"
    assert first_number("+/- 0.88") == "0.88"
    assert first_number("~ 238") == "238"
    assert first_number("not stated") == ""


def test_statuses():
    a = [r("3", "44.2", unc="0.88"), r("3", "12.1"), r("4", "7.0", "Nd2O3")]
    b = [r("3", "44.2", unc="0.9"), r("5", "1.5"), r("4", "7.0", "LaF3")]
    got = [(x.status, x.page, x.value) for x in compare(a, b)]
    assert got == [("only_A", "3", "12.1"), ("unc_differs", "3", "44.2"),
                   ("compound_differs", "4", "7.0"), ("agreed", "4", "7.0"),
                   ("only_B", "5", "1.5")]


def test_same_number_twice_on_a_page_pairs_by_formula():
    a = [r("2", "10.0", "Nd2O3"), r("2", "10.0", "La2O3", unc="1")]
    b = [r("2", "10.0", "La2O3", unc="1"), r("2", "10.0", "Nd2O3")]
    assert [x.status for x in compare(a, b)] == ["agreed", "agreed"]


def test_compare_paper_writes_station_files_and_items(tmp_path):
    def rows(vals):
        return "\n".join(json.dumps({"row": i, "location": f"p.{p}, Table 1", "phases": ["La2TiO5"],
                                     "value_printed": v}) for i, (p, v) in enumerate(vals, 1))

    (tmp_path / "A.jsonl").write_text(rows([("3", "44.2 ± 0.88"), ("3", "1.0")]) + "\n", encoding="utf-8")
    (tmp_path / "B.jsonl").write_text(rows([("3", "44.2 +/- 0.88"), ("4", "2.0")]) + "\n", encoding="utf-8")
    counts, items = compare_paper("P1", tmp_path / "A.jsonl", tmp_path / "B.jsonl", tmp_path / "out")
    assert counts == {"rows_A": 2, "rows_B": 2, "agreed": 1, "unc_differs": 0, "only_A": 1, "only_B": 1,
                      "compound_differs": 0, "value_differs": 0}
    assert [i["id"] for i in items] == ["P1-001", "P1-003"]
    assert (tmp_path / "out" / "compare" / "P1_A_vs_B.csv").read_bytes().startswith(b"status,pdf_page,value")


def test_the_same_label_without_an_element_is_not_a_compound_difference():
    for ca, cb in (("", ""), ("air", "air"), ("benzoic acid", "Benzoic  acid")):
        assert [x.status for x in compare([r("2", "5.0", ca)], [r("2", "5.0", cb)])] == ["agreed"], (ca, cb)
    # A label only one reader gave, or two different labels without a shared element, is still settled.
    for ca, cb in (("", "O2"), ("graphite", "C (graphite)"), ("dextrin", "starch"), ("Nd2O3", "CaF2")):
        assert [x.status for x in compare([r("2", "5.0", ca)], [r("2", "5.0", cb)])] == [
            "compound_differs", "agreed"], (ca, cb)
    # The station flagged identical empty labels too; station=True keeps that for the parity check.
    assert [x.status for x in compare([r("2", "5.0", "")], [r("2", "5.0", "")], station=True)] == [
        "compound_differs", "agreed"]


def q(page, printed, quote, row=1, **kw):
    return {"pdf_page": page, "value_printed": printed, "compound_printed": "Li2O", "uncertainty_printed": "",
            "quote": quote, **kw}


SENT = "The liquidus is richer in Li2O than x = 0.5 at 1200 K in the melt."


def test_a_qualifier_or_other_dash_is_one_value_differs_not_two_onlys():
    a = [q("4", "0.5", SENT), q("5", "700-800", "Between 700-800 K the sample was held for an hour.")]
    b = [q("4", "richer in Li2O than x = 0.5", SENT),
         q("5", "700–800", "Between 700–800 K the sample was held for an hour.")]
    got = [(x.status, x.page, x.value, x.value_b) for x in compare(a, b)]
    assert got == [("value_differs", "4", "2", "0.5"), ("agreed", "5", "700", "")] or \
        [x[0] for x in got].count("value_differs") == 1
    assert not any(x[0].startswith("only_") for x in got)


def test_same_quote_with_unrelated_numbers_stays_only():
    long_quote = "Table 2 lists 700 K and 800 K and 900 K for the three cycles of the experiment."
    lines = compare([q("2", "700", long_quote)], [q("2", "800", long_quote)])
    assert sorted(x.status for x in lines) == ["only_A", "only_B"]


def test_station_mode_does_not_pair_by_quote():
    lines = compare([q("4", "0.5", SENT)], [q("4", "richer in Li2O than x = 0.5", SENT)], station=True)
    assert sorted(x.status for x in lines) == ["only_A", "only_B"]


def test_label_diff_itemizes_labels_words_and_unpaired_rows():
    from parallax.compare import label_diff
    a = [{"row": 1, "location": "p.4", "value_printed": "0.5", "quote": SENT, "value_type": "measured", "unit": "kJ"},
         {"row": 2, "location": "p.4", "value_printed": "9.9", "quote": "only A has this row on the page, yes"}]
    b = [{"row": 1, "location": "p.4", "value_printed": "about two 0.5", "quote": SENT, "value_type": "assessed",
          "unit": "kJ"}]
    d = label_diff(a, b)
    assert d["paired"] == 1 and [x["row"] for x in d["only_A"]] == [2] and d["only_B"] == []
    assert d["fields"]["value_type"]["kinds"][0] == {"A": '"measured"', "B": '"assessed"', "n": 1,
                                                    "rows_A_B": [(1, 1)]}
    assert d["fields"]["unit"]["differ"] == 0
    assert d["fields"]["qualifier_words"]["kinds"][0]["B"] == '["about"]'
    assert d["fields"]["number_words"]["kinds"][0]["B"] == '["two"]'


def test_rows_with_one_number_pair_by_quote_then_quantity_not_by_position():
    hold, anneal = "Cycle one holds 700 K for an hour before cooling.", "The sample was annealed at 700 K for two days."
    a = [q("3", "700", hold, quantity="hold temperature", uncertainty_printed="1"),
         q("3", "700", anneal, quantity="anneal temperature", uncertainty_printed="2")]
    b = [q("3", "700", anneal, quantity="anneal temperature", uncertainty_printed="2"),
         q("3", "700", hold, quantity="hold temperature", uncertainty_printed="1")]
    assert [x.status for x in compare(a, b)] == ["agreed", "agreed"]
    assert sorted(x.status for x in compare(a, b, station=True)) == ["unc_differs", "unc_differs"]  # by position
    # No shared quote, quantity breaks the tie.
    a2 = [q("3", "700", "alpha beta gamma delta epsilon", quantity="x"), q("3", "700", "zeta eta theta", quantity="y")]
    b2 = [q("3", "700", "unrelated words here", quantity="y"), q("3", "700", "other prose there", quantity="x")]
    from parallax.compare import pair_group
    pairs, ra, rb = pair_group(a2, b2)
    assert sorted((x["quantity"], y["quantity"]) for x, y in pairs) == [("x", "x"), ("y", "y")] and not ra and not rb


def test_a_conversion_footnote_is_one_value_differs_when_quotes_are_too_short():
    # O139 round 7: "4.184" against "1 cal = 4.184 J" in one footnote, quotes too short (or empty) to match.
    place = "p.4, Table II, footnote b"
    a = [q("4", "4.184", "4.184 J", table=place), q("5", "4.184", "", table="p.5, Table IV, footnote a")]
    b = [q("4", "1 cal = 4.184 J", "1 cal =4.184 J", table=place),
         q("5", "1 cal = 4.184 J", "", table="p.5, Table IV, footnote a")]
    got = [(x.status, x.page) for x in compare(a, b)]
    assert got == [("value_differs", "4"), ("value_differs", "5")], got
    # A shared place without a shared number is still two values.
    lines = compare([q("4", "4.184", "", table=place)], [q("4", "1 cal = 4.200 J", "", table=place)])
    assert sorted(x.status for x in lines) == ["only_A", "only_B"]


def test_a_quote_that_is_only_the_number_does_not_pair_across_places():
    # O139 round 7: the text's 32.6 +/- 1.3 was paired with a Table II cell because both quoted "32.6".
    text, cell, sel = "p.4, Sec. III.B", "p.4, Table II, row 12", "p.4, Table III, row (5)"
    a = [q("4", "32.6", "32.6", table=text, uncertainty_printed="1.3"), q("4", "32.6", "32.6", table=cell),
         q("4", "32.6", "", table=sel, uncertainty_printed="1.3")]
    b = [q("4", "32.6", "32.6", table="p.4, Table II, row 2135 K"),
         q("4", "32.6", "32.6 ± 1. 3", table=text, uncertainty_printed="1.3"),
         q("4", "32.6", "", table=sel, uncertainty_printed="1.3")]
    assert [x.status for x in compare(a, b)] == ["agreed", "agreed", "agreed"]


def fig_row(n, value, at, unc="0.8", page="p.1", figure="Fig. 2"):
    return {"row": n, "location": f"{page}, {figure}, heating", "value": value, "value_printed": "",
            "phases": ["ScPO4"], "quote": "Fig. 2. Heat capacity",
            "figure": {"figure": figure, "at": at, "how": "digitised", "reading_uncertainty": float(unc)}}


def test_figure_readings_agree_within_their_reading_uncertainties():
    from parallax.compare import compare, value_rows_from
    a = value_rows_from([fig_row(1, "15.0", "T = 500 K"), fig_row(2, "20.0", "T = 600 K"),
                         fig_row(3, "40.0", "T = 900 K")], "P")
    b = value_rows_from([fig_row(1, "15.6", "T = 501 K"), fig_row(2, "23.0", "T = 600 K", unc="0.5"),
                         fig_row(3, "41.0", "T = 900 K", figure="Fig. 3")], "P")
    lines = compare(a, b)
    got = sorted((x.status, x.value, x.value_b) for x in lines)
    assert ("agreed", "15.0", "") in got                    # 0.6 apart, within 0.8 + 0.8
    assert ("value_differs", "20.0", "23.0") in got         # 3.0 apart, beyond 0.8 + 0.5
    assert ("only_A", "40.0", "") in got and ("only_B", "41.0", "") in got   # another figure
    assert len(lines) == 4


def test_label_diff_pairs_figure_readings():
    from parallax.compare import pair_records
    a = [fig_row(1, "15.0", "T = 500 K")]
    b = [fig_row(1, "15.4", "T = 500 K")]
    pairs, oa, ob = pair_records(a, b)
    assert len(pairs) == 1 and oa == [] and ob == []
