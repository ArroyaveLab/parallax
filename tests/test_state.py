import json

import pytest

from parallax.state import Kind, Ledger, LedgerError, Stage

ITEMS = [{"id": "P1-002", "status": "only_A", "page": "3", "value": "44.2"},
         {"id": "P1-005", "status": "unc_differs", "page": "4", "value": "-679.7"}]


def to_compare(tmp_path):
    lg = Ledger(tmp_path / "ledger.jsonl")
    lg.record(Kind.LISTED, "P1", "parallax", title="test paper")
    for r in "AB":
        lg.record(Kind.PACKED, "P1", "parallax", reader=r, prompt_version="v1")
    for r in "AB":
        lg.record(Kind.RETURNED, "P1", "parallax", reader=r, status="done")
        lg.record(Kind.CHECKED, "P1", "parallax", reader=r, errors=0)
    return lg


def test_full_lifecycle_concludes_only_when_every_item_is_closed(tmp_path):
    lg = to_compare(tmp_path)
    assert lg.paper("P1").stage is Stage.READY_TO_COMPARE
    lg.record(Kind.COMPARED, "P1", "parallax", counts={"agreed": 10}, items=ITEMS)
    assert lg.paper("P1").stage is Stage.SETTLING
    assert "settle 2" in lg.paper("P1").next_action()
    lg.record(Kind.SETTLED, "P1", "Opus", item="P1-002", verdict="A", cause="reader_slip", basis="p.3 image")
    lg.record(Kind.SETTLED, "P1", "Opus", item="P1-005", verdict="both", cause="rule_unclear", basis="p.4 image")
    assert lg.paper("P1").stage is Stage.READY_TO_FILE
    lg.record(Kind.FILED, "P1", "Opus", output="output/P1.jsonl")
    assert lg.paper("P1").stage is Stage.LEARNING
    lg.record(Kind.RULE_ADDED, "P1", "Opus", item="P1-005", rule="84")
    assert lg.paper("P1").stage is Stage.CONCLUDED
    assert lg.open_papers() == []


def test_replay_gives_the_same_state(tmp_path):
    lg = to_compare(tmp_path)
    lg.record(Kind.COMPARED, "P1", "parallax", counts={"agreed": 10}, items=ITEMS)
    lg.record(Kind.SETTLED, "P1", "Opus", item="P1-002", verdict="A", cause="reader_slip", basis="p.3 image")
    again = Ledger(tmp_path / "ledger.jsonl")
    assert again.paper("P1").stage is Stage.SETTLING
    assert again.paper("P1").items["P1-002"].settled
    assert not again.paper("P1").items["P1-005"].settled


@pytest.mark.parametrize("kind,data,match", [
    (Kind.FILED, {"output": "x"}, "filed at stage settling"),
    (Kind.SETTLED, {"item": "P1-999", "verdict": "A", "cause": "reader_slip", "basis": "p.1"}, "no disagreement"),
    (Kind.SETTLED, {"item": "P1-002", "verdict": "A", "cause": "reader_slip"}, "needs basis"),
    (Kind.RULE_ADDED, {"item": "P1-002", "rule": "84"}, "not settled as rule_unclear"),
])
def test_refusals_leave_the_file_unchanged(tmp_path, kind, data, match):
    lg = to_compare(tmp_path)
    lg.record(Kind.COMPARED, "P1", "parallax", counts={"agreed": 10}, items=ITEMS)
    before = (tmp_path / "ledger.jsonl").read_bytes()
    with pytest.raises(LedgerError, match=match):
        lg.record(kind, "P1", "Opus", **data)
    assert (tmp_path / "ledger.jsonl").read_bytes() == before


def test_compare_needs_both_readers_checked_clean(tmp_path):
    lg = Ledger(tmp_path / "ledger.jsonl")
    lg.record(Kind.LISTED, "P1", "parallax")
    for r in "AB":
        lg.record(Kind.PACKED, "P1", "parallax", reader=r, prompt_version="v1")
        lg.record(Kind.RETURNED, "P1", "parallax", reader=r, status="done")
    lg.record(Kind.CHECKED, "P1", "parallax", reader="A", errors=0)
    lg.record(Kind.CHECKED, "P1", "parallax", reader="B", errors=3)
    assert "B (3 errors)" in lg.paper("P1").next_action()
    with pytest.raises(LedgerError, match="both readers must pass"):
        lg.record(Kind.COMPARED, "P1", "parallax", counts={"agreed": 1}, items=[])


def test_a_settled_item_is_settled_again_or_reopened_with_a_reason(tmp_path):
    lg = to_compare(tmp_path)
    lg.record(Kind.COMPARED, "P1", "parallax", counts={"agreed": 10}, items=ITEMS)
    lg.record(Kind.SETTLED, "P1", "Opus", item="P1-002", verdict="A", cause="reader_slip", basis="p.3")
    lg.record(Kind.SETTLED, "P1", "Opus", item="P1-002", verdict="B", cause="reader_slip", basis="p.3 again")
    assert lg.paper("P1").items["P1-002"].previous == ["A/reader_slip"]
    with pytest.raises(LedgerError, match="needs reason"):
        lg.record(Kind.REOPENED, "P1", "Opus", item="P1-002")
    lg.record(Kind.REOPENED, "P1", "Opus", item="P1-002", reason="misread the column")
    lg.record(Kind.SETTLED, "P1", "Opus", item="P1-002", verdict="B", cause="reader_slip", basis="p.3 zoomed")
    assert lg.paper("P1").items["P1-002"].verdict.value == "B"
    assert lg.paper("P1").items["P1-002"].previous == ["A/reader_slip", "B/reader_slip"]


def test_filed_and_dropped_papers_are_closed(tmp_path):
    lg = to_compare(tmp_path)
    lg.record(Kind.COMPARED, "P1", "parallax", counts={"agreed": 10}, items=[])
    lg.record(Kind.FILED, "P1", "Opus", output="o.jsonl")
    assert lg.paper("P1").stage is Stage.CONCLUDED
    with pytest.raises(LedgerError, match="only rule events"):
        lg.record(Kind.COMPARED, "P1", "parallax", counts={"agreed": 1}, items=[])
    lg.record(Kind.LISTED, "P2", "parallax")
    lg.record(Kind.DROPPED, "P2", "Michael", reason="no measured data")
    with pytest.raises(LedgerError, match="was dropped"):
        lg.record(Kind.PACKED, "P2", "parallax", reader="A", prompt_version="v1")


def test_a_filed_paper_is_withdrawn_only_for_a_listed_replacement(tmp_path):
    lg = to_compare(tmp_path)
    lg.record(Kind.COMPARED, "P1", "parallax", counts={"agreed": 10}, items=[])
    lg.record(Kind.FILED, "P1", "Opus", output="o.jsonl")
    with pytest.raises(LedgerError, match="only rule events"):
        lg.record(Kind.DROPPED, "P1", "Michael", reason="better copy")
    with pytest.raises(LedgerError, match="P9 is not listed"):
        lg.record(Kind.WITHDRAWN, "P1", "Michael", reason="better copy", replaced_by="P9")
    with pytest.raises(LedgerError, match="itself"):
        lg.record(Kind.WITHDRAWN, "P1", "Michael", reason="better copy", replaced_by="P1")
    lg.record(Kind.LISTED, "P1P", "parallax")
    with pytest.raises(LedgerError, match="needs reason"):
        lg.record(Kind.WITHDRAWN, "P1", "Michael", replaced_by="P1P")
    lg.record(Kind.WITHDRAWN, "P1", "Michael", reason="publisher copy", replaced_by="P1P")
    p = Ledger(tmp_path / "ledger.jsonl").paper("P1")
    assert p.stage is Stage.DROPPED and p.replaced_by == "P1P"
    assert p.filed == "o.jsonl"        # the history stays; only the export leaves it out
    assert "P1P" in p.dropped and "publisher copy" in p.dropped
    with pytest.raises(LedgerError, match="was dropped"):
        lg.record(Kind.RULE_DECLINED, "P1", "Opus", item="x", reason="y")


def test_only_a_filed_paper_is_withdrawn(tmp_path):
    lg = to_compare(tmp_path)
    lg.record(Kind.LISTED, "P2", "parallax")
    with pytest.raises(LedgerError, match="not filed; drop"):
        lg.record(Kind.WITHDRAWN, "P1", "Michael", reason="r", replaced_by="P2")


def test_a_tampered_ledger_is_refused_on_load(tmp_path):
    lg = to_compare(tmp_path)
    lg.record(Kind.COMPARED, "P1", "parallax", counts={"agreed": 10}, items=ITEMS)
    # Someone appends "filed" by hand while two disagreements are open.
    with (tmp_path / "ledger.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"time": "t", "kind": "filed", "paper": "P1", "by": "x", "output": "o"}) + "\n")
    with pytest.raises(LedgerError, match=r"ledger.jsonl:\d+ P1 filed at stage settling"):
        Ledger(tmp_path / "ledger.jsonl")


def test_every_event_names_who_did_it(tmp_path):
    lg = Ledger(tmp_path / "ledger.jsonl")
    with pytest.raises(LedgerError, match="without who"):
        lg.record(Kind.LISTED, "P1", "")


def _write_notes(args):
    path, n, who = args
    lg = Ledger(path)
    for i in range(n):
        lg.record(Kind.SETTLED, "P1", f"{who}-{i}", item="P1-002", verdict="A", cause="reader_slip", basis="p.3")


def test_many_writers_at_once_lose_no_line(tmp_path):
    """F080: with about 20 agents writing, one "returned" line never reached the file and the ledger stopped
    replaying. Eight processes, each holding a ledger loaded before the others wrote, append 25 events each."""
    from concurrent.futures import ProcessPoolExecutor
    lg = to_compare(tmp_path)
    lg.record(Kind.COMPARED, "P1", "parallax", counts={"agreed": 10}, items=ITEMS)
    before = len((tmp_path / "ledger.jsonl").read_text(encoding="utf-8").splitlines())
    with ProcessPoolExecutor(8) as pool:
        list(pool.map(_write_notes, [(tmp_path / "ledger.jsonl", 25, f"w{k}") for k in range(8)]))
    lines = (tmp_path / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == before + 200 and all(json.loads(x) for x in lines)
    assert not (tmp_path / "ledger.jsonl.lock").exists()
    Ledger(tmp_path / "ledger.jsonl")


def test_an_event_is_checked_against_what_others_wrote_since(tmp_path):
    """A ledger loaded before another holder settled the last item may still file the paper."""
    lg = to_compare(tmp_path)
    lg.record(Kind.COMPARED, "P1", "parallax", counts={"agreed": 10}, items=ITEMS)
    stale = Ledger(tmp_path / "ledger.jsonl")
    for item in ("P1-002", "P1-005"):
        lg.record(Kind.SETTLED, "P1", "Opus", item=item, verdict="A", cause="reader_slip", basis="p.3")
    stale.record(Kind.FILED, "P1", "Opus", output="output/P1.jsonl")
    assert Ledger(tmp_path / "ledger.jsonl").paper("P1").stage is Stage.CONCLUDED
