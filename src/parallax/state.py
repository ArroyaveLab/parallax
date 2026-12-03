"""Every paper and every disagreement, followed until it is concluded.

The ledger is an append-only JSONL file of events. The current state is never stored, it is replayed from the
events, so the history of each paper stays readable and nothing can be marked done without the event that did it.

A paper is concluded when it is filed, every disagreement of its comparison is settled, and every disagreement
settled as "rule unclear" has a rule added to the prompt or a written reason for adding none. A paper that will not
be read is dropped with a reason. Anything else is open, and `next_action` says what it waits for.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path


class Kind(str, Enum):
    LISTED = "listed"
    PACKED = "packed"
    RETURNED = "returned"
    READING_REOPENED = "reading_reopened"
    CHECKED = "checked"
    COMPARED = "compared"
    SETTLED = "settled"
    REOPENED = "reopened"
    RULE_ADDED = "rule_added"
    RULE_DECLINED = "rule_declined"
    FILED = "filed"
    DROPPED = "dropped"


class Reader(str, Enum):
    A = "A"
    B = "B"


class Cause(str, Enum):
    RULE_UNCLEAR = "rule_unclear"          # both readings follow the prompt; the prompt allows both
    READER_SLIP = "reader_slip"            # one reader broke a rule the prompt states
    TEXT_LAYER = "text_layer"              # the PDF text misled a reader (lost minus, +/- printed as 7)
    PAIRING_ARTIFACT = "pairing_artifact"  # the comparison paired rows badly; the readings agree
    MISPRINT = "misprint"                  # the paper itself is inconsistent


class Verdict(str, Enum):
    A = "A"
    B = "B"
    BOTH = "both"        # both right (pairing artifact, or both rows belong)
    NEITHER = "neither"  # the page image says something else


class Stage(str, Enum):
    LISTED = "listed"
    PACKED = "packed"
    READING = "reading"
    CHECKING = "checking"
    READY_TO_COMPARE = "ready_to_compare"
    SETTLING = "settling"
    READY_TO_FILE = "ready_to_file"
    LEARNING = "learning"
    CONCLUDED = "concluded"
    DROPPED = "dropped"


class LedgerError(ValueError):
    pass


@dataclass
class Item:
    """One non-agreed line of a comparison."""
    id: str
    status: str
    page: str
    value: str
    verdict: Verdict | None = None
    cause: Cause | None = None
    rule: str | None = None          # rule number added, or the reason none was added
    rule_declined: bool = False
    value_b: str = ""               # value_differs only: the number reader B printed
    previous: list[str] = field(default_factory=list)   # earlier "verdict/cause" of a reopened or re-settled item
    changed_after_filing: bool = False                  # the verdict changed after the paper had been filed

    @property
    def settled(self) -> bool:
        return self.verdict is not None

    @property
    def learned(self) -> bool:
        return self.cause is not Cause.RULE_UNCLEAR or self.rule is not None


@dataclass
class Paper:
    id: str
    title: str = ""
    packed: dict[Reader, str] = field(default_factory=dict)       # reader -> prompt version
    returned: dict[Reader, str] = field(default_factory=dict)     # reader -> done | partial
    checked: dict[Reader, int] = field(default_factory=dict)      # reader -> errors left
    compared: dict | None = None                                  # counts of the last comparison
    items: dict[str, Item] = field(default_factory=dict)
    filed: str | None = None
    stale_output: str | None = None   # the filed rows file a later change made out of date
    dropped: str | None = None

    @property
    def stage(self) -> Stage:
        if self.dropped is not None:
            return Stage.DROPPED
        both = set(Reader)
        if self.filed is not None:
            return Stage.CONCLUDED if all(i.learned for i in self.items.values()) else Stage.LEARNING
        if self.compared is not None:
            return Stage.READY_TO_FILE if all(i.settled for i in self.items.values()) else Stage.SETTLING
        if set(self.checked) == both and all(n == 0 for n in self.checked.values()):
            return Stage.READY_TO_COMPARE
        if set(self.returned) == both:
            return Stage.CHECKING
        if self.packed and set(self.packed) == both:
            return Stage.READING
        return Stage.PACKED if self.packed else Stage.LISTED

    def next_action(self) -> str:
        s = self.stage

        def missing(d):
            return ", ".join(r.value for r in Reader if r not in d)

        if s is Stage.LISTED:
            return "pack the reader folders"
        if s is Stage.PACKED:
            return f"pack reader {missing(self.packed)}"
        if s is Stage.READING:
            return f"waiting for reader {missing(self.returned)}"
        if s is Stage.CHECKING:
            bad = [f"{r.value} ({n} errors)" for r, n in self.checked.items() if n]
            todo = [r.value for r in Reader if r not in self.checked]
            return "check reader " + ", ".join(todo + bad)
        if s is Stage.READY_TO_COMPARE:
            return "compare the readings"
        if s is Stage.SETTLING:
            n = sum(not i.settled for i in self.items.values())
            return f"settle {n} disagreements on the page image"
        if s is Stage.READY_TO_FILE:
            return "file the settled rows"
        if s is Stage.LEARNING:
            n = sum(not i.learned for i in self.items.values())
            return f"add a prompt rule, or say why not, for {n} unclear-rule disagreements"
        return ""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Ledger:
    """Replays and appends events. Every append is checked against the state it changes, then written."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.papers: dict[str, Paper] = {}
        if self.path.exists():
            for n, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
                if line.strip():
                    try:
                        self._apply(json.loads(line))
                    except LedgerError as e:
                        raise LedgerError(f"{self.path.name}:{n} {e}") from None

    def record(self, kind: Kind, paper: str, by: str, **data) -> dict:
        event = {"time": _now(), "kind": Kind(kind).value, "paper": paper, "by": by, **data}
        self._apply(event)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
        return event

    def allowed(self, kind: Kind, paper: str, by: str, **data) -> None:
        """Raise LedgerError if the event would be refused, without recording it."""
        trial = Ledger.__new__(Ledger)
        trial.path, trial.papers = self.path, copy.deepcopy(self.papers)
        trial._apply({"kind": Kind(kind).value, "paper": paper, "by": by, **data})

    def paper(self, pid: str) -> Paper:
        if pid not in self.papers:
            raise LedgerError(f"paper {pid} is not listed")
        return self.papers[pid]

    def open_papers(self) -> list[Paper]:
        return [p for p in self.papers.values() if p.stage not in (Stage.CONCLUDED, Stage.DROPPED)]

    def _apply(self, e: dict) -> None:
        kind, pid = Kind(e["kind"]), e["paper"]
        if not e.get("by"):
            raise LedgerError(f"{kind.value} on {pid} without who did it")
        if kind is Kind.LISTED:
            if pid in self.papers:
                raise LedgerError(f"paper {pid} is listed twice")
            self.papers[pid] = Paper(pid, e.get("title", ""))
            return
        p = self.paper(pid)
        if p.dropped is not None:
            raise LedgerError(f"paper {pid} was dropped ({p.dropped})")
        if p.filed is not None and kind not in (Kind.RULE_ADDED, Kind.RULE_DECLINED, Kind.REOPENED, Kind.SETTLED):
            raise LedgerError(f"paper {pid} is filed; only rule events and changing a settled item may follow")
        if kind is Kind.PACKED:
            r = Reader(e["reader"])
            if p.compared is not None:
                raise LedgerError(f"{pid} is already compared; its readings can no longer be replaced")
            p.packed[r] = _need(e, "prompt_version")
            # A new packet is a new reading: the reader's earlier one (kept in packets/<paper>/superseded/) is done.
            p.returned.pop(r, None)
            p.checked.pop(r, None)
        elif kind is Kind.RETURNED:
            r = Reader(e["reader"])
            if r not in p.packed:
                raise LedgerError(f"reader {r.value} of {pid} returned without being packed")
            if e.get("status") not in ("done", "partial"):
                raise LedgerError("returned status must be done or partial")
            p.returned[r] = e["status"]
        elif kind is Kind.READING_REOPENED:
            # The same reader goes on with its own reading (fix rows, read what it left); the comparison has not
            # seen it yet, so neither reading has been shown against the other. A reading that never finished
            # (its reader agent stopped with its session) is resumed the same way, keeping the rows it wrote.
            r = Reader(e["reader"])
            if p.compared is not None:
                raise LedgerError(f"{pid} is already compared; a reading cannot change after the comparison")
            if r not in p.packed:
                raise LedgerError(f"reader {r.value} of {pid} is not packed; there is nothing to reopen")
            _need(e, "reason")
            p.returned.pop(r, None)
            p.checked.pop(r, None)
        elif kind is Kind.CHECKED:
            r = Reader(e["reader"])
            if r not in p.returned:
                raise LedgerError(f"reader {r.value} of {pid} checked before it returned")
            p.checked[r] = int(e["errors"])
        elif kind is Kind.COMPARED:
            if p.stage is not Stage.READY_TO_COMPARE and p.compared is None:
                raise LedgerError(f"{pid} compared at stage {p.stage.value}; both readers must pass the check")
            if any(i.settled for i in p.items.values()):
                raise LedgerError(f"{pid} has settled disagreements; reopen them before comparing again")
            p.compared = _need(e, "counts")
            p.items = {i["id"]: Item(i["id"], i["status"], i["page"], i["value"], value_b=i.get("value_b", ""))
                       for i in e.get("items", [])}
        elif kind is Kind.SETTLED:
            it = _item(p, e)
            verdict, cause = Verdict(_need(e, "verdict")), Cause(_need(e, "cause"))
            _need(e, "basis")  # what was looked at: the page image crop, the table, the misprint
            if it.settled:   # a second look: the earlier verdict is kept in previous, and a filed paper is unfiled
                it.previous.append(f"{it.verdict.value}/{it.cause.value}")
                if not (cause is Cause.RULE_UNCLEAR and it.cause is Cause.RULE_UNCLEAR):
                    it.rule, it.rule_declined = None, False
                _unfile(p, it)
            it.verdict, it.cause = verdict, cause
        elif kind is Kind.REOPENED:
            it = _item(p, e)
            _need(e, "reason")
            if it.settled:
                it.previous.append(f"{it.verdict.value}/{it.cause.value}")
            it.verdict = it.cause = it.rule = None
            it.rule_declined = False
            _unfile(p, it)
        elif kind in (Kind.RULE_ADDED, Kind.RULE_DECLINED):
            it = _item(p, e)
            if it.cause is not Cause.RULE_UNCLEAR:
                raise LedgerError(f"{it.id} was not settled as rule_unclear")
            if it.rule is not None:
                raise LedgerError(f"{it.id} already has a rule outcome")
            it.rule = _need(e, "rule" if kind is Kind.RULE_ADDED else "reason")
            it.rule_declined = kind is Kind.RULE_DECLINED
        elif kind is Kind.FILED:
            if p.stage is not Stage.READY_TO_FILE:
                raise LedgerError(f"{pid} filed at stage {p.stage.value}; {p.next_action()}")
            p.filed, p.stale_output = _need(e, "output"), None
        elif kind is Kind.DROPPED:
            p.dropped = _need(e, "reason")


def _unfile(p: Paper, it: Item) -> None:
    """A verdict changed. The filed rows rest on the old one, so the paper must be settled and filed again, and the
    item shows that it changed after filing."""
    if p.filed is not None:
        p.stale_output, p.filed = p.filed, None
        it.changed_after_filing = True


def _need(e: dict, key: str):
    v = e.get(key)
    if v in (None, "", [], {}):
        raise LedgerError(f"{e['kind']} on {e['paper']} needs {key}")
    return v


def _item(p: Paper, e: dict) -> Item:
    iid = _need(e, "item")
    if iid not in p.items:
        raise LedgerError(f"{p.id} has no disagreement {iid}")
    return p.items[iid]
