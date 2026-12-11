"""Every paper and every disagreement, followed until it is concluded.

The ledger is an append-only JSONL file of events. The current state is never stored, it is replayed from the
events, so the history of each paper stays readable and nothing can be marked done without the event that did it.

A paper is concluded when it is filed, every disagreement of its comparison is settled, and every disagreement
settled as "rule unclear" has a rule added to the prompt or a written reason for adding none. A paper that will not
be read is dropped with a reason. Anything else is open, and `next_action` says what it waits for.
"""
from __future__ import annotations

import contextlib
import copy
import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path


class Kind(str, Enum):
    LISTED = "listed"
    PACKED = "packed"
    RETURNED = "returned"
    READING_REOPENED = "reading_reopened"
    READING_EXTENDED = "reading_extended"
    CHECKED = "checked"
    COMPARED = "compared"
    SETTLED = "settled"
    REOPENED = "reopened"
    RULE_ADDED = "rule_added"
    RULE_DECLINED = "rule_declined"
    FILED = "filed"
    DROPPED = "dropped"
    WITHDRAWN = "withdrawn"   # a filed paper replaced by another listed paper (a better copy of the same article)
    UNFILED = "unfiled"   # a filed paper taken back to be filed again from a changed settle file, on the user's word
    SCOUT_PACKED = "scout_packed"
    SCOUT_RETURNED = "scout_returned"
    CANDIDATES_FILTERED = "candidates_filtered"
    CANDIDATE_DECIDED = "candidate_decided"
    CANDIDATE_RULE_ADDED = "candidate_rule_added"
    CANDIDATE_RULE_DECLINED = "candidate_rule_declined"
    # The discovery pass: a first pass imported from ORCHID's route, two sealed scouts, the three-way match.
    FIRST_PASS_IMPORTED = "first_pass_imported"
    SCOUTS_PACKED = "scouts_packed"
    SCOUT_FINISHED = "scout_finished"
    MATCHED = "matched"
    CHECK_SETTLED = "check_settled"
    CHECK_REOPENED = "check_reopened"
    SCOUT_RULE_ADDED = "scout_rule_added"
    SCOUT_RULE_DECLINED = "scout_rule_declined"
    FIND_DECIDED = "find_decided"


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


class Decision(str, Enum):
    """What the user decides about a scout candidate. Only the user sets one; nothing drops a candidate by itself."""
    RELEVANT = "relevant"
    NOT_RELEVANT = "not_relevant"
    UNSURE = "unsure"            # stays open
    NOT_COVERED = "not_covered"  # a candidate the filter matched to a pair row is not really that row's value


class MatchKind(str, Enum):
    """How the filter linked a scout candidate to pair rows, shown with the link so the user sees how strong it is."""
    QUOTE = "by_quote_and_number"
    PAGE_NUMBERS = "by_page_and_numbers"   # no quote agrees; the page's rows hold every number of the value
    FIGURE = "by_figure_reading"


class FindDecision(str, Enum):
    """What the user decides about a property the first pass did not read. Only the user sets one."""
    KEEP = "keep"                 # wanted as it is
    SECOND_PASS = "second_pass"   # wanted, read again by a full reading for that property
    NOT_RELEVANT = "not_relevant"


SCOUTS = ("S1", "S2")


class Stage(str, Enum):
    LISTED = "listed"
    PACKED = "packed"
    READING = "reading"
    CHECKING = "checking"
    READY_TO_COMPARE = "ready_to_compare"
    READY_TO_MATCH = "ready_to_match"
    SETTLING = "settling"
    SCOUTING = "scouting"
    READY_TO_FILE = "ready_to_file"
    LEARNING = "learning"
    DECIDING = "deciding"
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
class Candidate:
    """A property and value of a material the scout found. covered_by lists the pair rows it matched ("A:12"); a
    covered candidate is linked, never dropped. A candidate with no pair row waits for the user's decision."""
    id: str
    page: str
    material: str
    prop: str
    value: str
    covered_by: list[str] = field(default_factory=list)
    match_kind: str = ""             # a MatchKind value; empty when open, and for links filtered before it existed
    decision: Decision | None = None
    reason: str = ""
    user_words: str = ""
    rule: str | None = None          # rule number added for a relevant candidate, or the reason none was added
    rule_declined: bool = False
    previous: list[str] = field(default_factory=list)

    @property
    def covered(self) -> bool:
        return bool(self.covered_by)

    @property
    def open(self) -> bool:
        """Waits for the user: not covered, and no decision or "unsure"."""
        return not self.covered and self.decision in (None, Decision.UNSURE)

    @property
    def learned(self) -> bool:
        return self.decision is not Decision.RELEVANT or self.rule is not None


@dataclass
class Check:
    """One line of the three-way match a person settles on the page image (discovery.CheckKind)."""
    id: str
    kind: str
    page: str
    value: str
    other: str = ""
    note: str = ""
    finding: str | None = None
    cause: Cause | None = None
    rule: str | None = None          # scout rule number added, or the reason none was added
    rule_declined: bool = False
    previous: list[str] = field(default_factory=list)

    @property
    def settled(self) -> bool:
        return self.finding is not None

    @property
    def learned(self) -> bool:
        return self.cause is not Cause.RULE_UNCLEAR or self.rule is not None


@dataclass
class Find:
    """A property and value the scouts found that the first pass does not hold. held_by names the check a person
    settles first; until then the user does not see it, and a check that finds no such value closes it."""
    id: str
    page: str
    material: str
    prop: str
    value: str
    scouts: list[str] = field(default_factory=list)
    held_by: str | None = None
    decision: FindDecision | None = None
    reason: str = ""
    user_words: str = ""
    previous: list[str] = field(default_factory=list)


@dataclass
class Discovery:
    """The discovery pass of one paper: first pass, the two scouts, and what the match left for people."""
    first_pass: dict | None = None                         # source kind, file, rows
    packed: dict[str, str] = field(default_factory=dict)   # S1/S2 -> scout prompt version
    returned: dict[str, str] = field(default_factory=dict)  # S1/S2 -> done | partial
    errors: dict[str, int] = field(default_factory=dict)
    matched: dict | None = None                            # counts of the last match
    checks: dict[str, Check] = field(default_factory=dict)
    finds: dict[str, Find] = field(default_factory=dict)

    def shown(self, f: Find) -> bool | None:
        """True when the user sees the find, False when its check closed it, None while it is held."""
        from .discovery import find_shown
        c = self.checks.get(f.held_by) if f.held_by else None
        return find_shown(c.kind if c else None, c.finding if c else None)

    def open_finds(self) -> list[Find]:
        return [f for f in self.finds.values() if self.shown(f) and f.decision is None]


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
    replaced_by: str | None = None      # set when a filed paper is withdrawn; `filed` keeps its rows file for history
    scout_packed: str | None = None     # prompt version of the scout's packet; None when no scout was packed
    scout_returned: str | None = None   # done | partial
    scout_errors: int | None = None
    candidates: dict[str, Candidate] | None = None   # None until the filter has run
    # reader -> rows it had at the comparison, for a compared reading reopened to add rows only; cleared when the
    # added rows are compared
    extending: dict[Reader, int] = field(default_factory=dict)
    # reader (A, B, or "S" for the scout) -> what the reviewer asked it to read when its reading was last reopened;
    # its brief shows this
    reopen_task: dict[Reader | str, str] = field(default_factory=dict)
    discovery: Discovery | None = None   # set once the paper is read in the discovery pass

    @property
    def scout_pending(self) -> bool:
        """A scout was packed and its candidates are not yet filtered against the pair's rows."""
        return self.scout_packed is not None and self.candidates is None

    @property
    def stage(self) -> Stage:
        if self.dropped is not None:
            return Stage.DROPPED
        if self.discovery is not None:
            return self._discovery_stage()
        both = set(Reader)
        if self.filed is not None:
            if not all(i.learned for i in self.items.values()):
                return Stage.LEARNING
            cands = (self.candidates or {}).values()
            return Stage.CONCLUDED if all(not c.open and c.learned for c in cands) else Stage.DECIDING
        if self.compared is not None and self.extending:
            if any(r not in self.returned for r in self.extending):
                return Stage.READING
            if any(self.checked.get(r) != 0 for r in self.extending):
                return Stage.CHECKING
            return Stage.READY_TO_COMPARE
        if self.compared is not None:
            if not all(i.settled for i in self.items.values()):
                return Stage.SETTLING
            return Stage.SCOUTING if self.scout_pending else Stage.READY_TO_FILE
        if set(self.checked) == both and all(n == 0 for n in self.checked.values()):
            return Stage.READY_TO_COMPARE
        if set(self.returned) == both:
            return Stage.CHECKING
        if self.packed and set(self.packed) == both:
            return Stage.READING
        return Stage.PACKED if self.packed else Stage.LISTED

    def _discovery_stage(self) -> Stage:
        d = self.discovery
        if d.matched is not None:
            if not all(c.settled for c in d.checks.values()):
                return Stage.SETTLING
            if not all(c.learned for c in d.checks.values()):
                return Stage.LEARNING
            return Stage.DECIDING if d.open_finds() else Stage.CONCLUDED
        if set(d.packed) != set(SCOUTS) or d.first_pass is None:
            return Stage.PACKED if d.packed or d.first_pass else Stage.LISTED
        if set(d.returned) != set(SCOUTS):
            return Stage.READING
        if any(v != "done" for v in d.returned.values()) or any(d.errors.get(s) for s in SCOUTS):
            return Stage.CHECKING
        return Stage.READY_TO_MATCH

    def _discovery_action(self) -> str:
        d, s = self.discovery, self.stage
        if s in (Stage.LISTED, Stage.PACKED):
            todo = (["import the first pass (import_first_pass)"] if d.first_pass is None else []) + \
                   ([f"pack scout {', '.join(x for x in SCOUTS if x not in d.packed)} (pack_scouts)"]
                    if set(d.packed) != set(SCOUTS) else [])
            return "; ".join(todo)
        if s is Stage.READING:
            return "waiting for scout " + ", ".join(x for x in SCOUTS if x not in d.returned)
        if s is Stage.CHECKING:
            partial = [x for x in SCOUTS if d.returned.get(x) == "partial"]
            bad = [f"{x} ({d.errors[x]} errors)" for x in SCOUTS if d.errors.get(x)]
            return "; ".join((["reopen scout " + ", ".join(partial) + " (partial reading; no volume limit, it reads "
                               "to the end)"] if partial else []) + (["reopen scout " + ", ".join(bad)] if bad else []))
        if s is Stage.READY_TO_MATCH:
            return "match the two scouts and the first pass (match)"
        if s is Stage.SETTLING:
            n = sum(not c.settled for c in d.checks.values())
            return f"settle {n} checks on the page image"
        if s is Stage.LEARNING:
            n = sum(not c.learned for c in d.checks.values())
            return f"add a scout rule, or say why not, for {n} checks settled as rule_unclear"
        if s is Stage.DECIDING:
            return f"the user decides {len(d.open_finds())} properties the first pass did not read"
        return ""

    def next_action(self) -> str:
        if self.discovery is not None:
            return self._discovery_action() if self.dropped is None else ""
        action = self._next_action()
        # A partial scout is reopened, never filtered; before its stage comes, it is said beside the pair's next step.
        early = self.stage not in (Stage.SCOUTING, Stage.DROPPED)
        if self.scout_returned == "partial" and self.candidates is None and early:
            return f"{action}; {SCOUT_PARTIAL}"
        return action

    def _next_action(self) -> str:
        s = self.stage

        def missing(d):
            return ", ".join(r.value for r in Reader if r not in d)

        if s is Stage.LISTED:
            return "import the first pass (import_first_pass) and pack the two scouts (pack_scouts)"
        if s is Stage.PACKED:
            return f"pack reader {missing(self.packed)}"
        partial = [r.value for r in Reader if self.returned.get(r) == "partial"]
        if partial and s in (Stage.READING, Stage.CHECKING, Stage.READY_TO_COMPARE):
            wait = f"; waiting for reader {missing(self.returned)}" if s is Stage.READING else ""
            return f"reopen reader {', '.join(partial)} (partial reading; no volume limit, it reads to the end){wait}"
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
        if s is Stage.SCOUTING:
            if self.scout_returned == "partial":
                return SCOUT_PARTIAL
            if self.scout_returned is None:
                return "waiting for the scout"
            return "filter the scout's candidates against the pair's rows"
        if s is Stage.READY_TO_FILE:
            return "file the settled rows"
        if s is Stage.LEARNING:
            n = sum(not i.learned for i in self.items.values())
            return f"add a prompt rule, or say why not, for {n} unclear-rule disagreements"
        if s is Stage.DECIDING:
            cands = (self.candidates or {}).values()
            n = sum(c.open for c in cands)
            m = sum(not c.open and not c.learned for c in cands)
            parts = []
            if n:
                parts.append(f"the user decides {n} scout candidates")
            if m:
                parts.append(f"add a rule, or say why not, for {m} relevant ones")
            return ", ".join(parts)
        return ""


SCOUT_PARTIAL = "reopen the scout (partial reading; no volume limit, it reads to the end)"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextlib.contextmanager
def _locked(path: Path, wait: float = 60.0):
    """One writer at a time, across processes: an exclusive lock file next to the ledger."""
    lock = path.with_name(path.name + ".lock")
    deadline = time.monotonic() + wait
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except (FileExistsError, PermissionError):   # Windows: a lock being removed is PermissionError
            # A lock left by a process that died is older than any write takes.
            with contextlib.suppress(OSError):
                if time.time() - lock.stat().st_mtime > wait:
                    lock.unlink()
                    continue
            if time.monotonic() > deadline:
                raise LedgerError(f"{lock.name} is held; another writer did not finish") from None
            time.sleep(0.02)
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        with contextlib.suppress(OSError):
            lock.unlink()


class Ledger:
    """Replays and appends events. Every append is checked against the state it changes, then written."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.papers: dict[str, Paper] = {}
        self._replay()

    def _replay(self) -> None:
        self.papers = {}
        if self.path.exists():
            for n, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
                if line.strip():
                    try:
                        self._apply(json.loads(line))
                    except LedgerError as e:
                        raise LedgerError(f"{self.path.name}:{n} {e}") from None

    def record(self, kind: Kind, paper: str, by: str, **data) -> dict:
        # Many agents write at once (femnga batch, F080: a "returned" line was lost). Under the lock the ledger is
        # read again, so the event is checked against every event written since this one was loaded.
        event = {"time": _now(), "kind": Kind(kind).value, "paper": paper, "by": by, **data}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with _locked(self.path):
            self._replay()
            self._apply(event)
            with self.path.open("a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(event, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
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
        after_filing = (Kind.RULE_ADDED, Kind.RULE_DECLINED, Kind.REOPENED, Kind.SETTLED, Kind.CANDIDATE_DECIDED,
                        Kind.CANDIDATE_RULE_ADDED, Kind.CANDIDATE_RULE_DECLINED, Kind.WITHDRAWN,
                        Kind.READING_EXTENDED, Kind.UNFILED)
        if p.filed is not None and kind not in after_filing:
            raise LedgerError(f"paper {pid} is filed; only rule events and changing a settled item may follow")
        discovery_kind = kind in DISCOVERY_KINDS or (kind is Kind.READING_REOPENED and e.get("reader") in SCOUTS)
        if discovery_kind:
            if p.packed or p.scout_packed is not None:
                raise LedgerError(f"{pid} is read by the reader pair; the discovery pass starts on a paper of its own")
            _apply_discovery(p, kind, e)
            return
        if p.discovery is not None and kind not in (Kind.DROPPED,):
            raise LedgerError(f"{pid} is read in the discovery pass; {kind.value} belongs to the reader pair")
        if kind is Kind.PACKED:
            r = Reader(e["reader"])
            if p.compared is not None:
                raise LedgerError(f"{pid} is already compared; its readings can no longer be replaced")
            p.packed[r] = _need(e, "prompt_version")
            # A new packet is a new reading: the reader's earlier one (kept in packets/<paper>/superseded/) is done.
            p.returned.pop(r, None)
            p.checked.pop(r, None)
            p.reopen_task.pop(r, None)
        elif kind is Kind.RETURNED:
            r = Reader(e["reader"])
            if r not in p.packed:
                raise LedgerError(f"reader {r.value} of {pid} returned without being packed")
            if e.get("status") not in ("done", "partial"):
                raise LedgerError("returned status must be done or partial")
            p.returned[r] = e["status"]
        elif kind is Kind.READING_REOPENED and e.get("reader") == "S":
            # The scout goes on with its own reading, rows kept. Its candidates are filtered again afterwards, so a
            # filtering already made is set aside; once the user has decided a candidate the scout stays as it is.
            if p.scout_packed is None:
                raise LedgerError(f"the scout of {pid} is not packed; there is nothing to reopen")
            if p.candidates is not None and any(c.decision for c in p.candidates.values()):
                raise LedgerError(f"{pid} has scout candidates the user decided; the scout can no longer be reopened")
            _need(e, "reason")
            p.scout_returned = p.scout_errors = p.candidates = None
            if str(e.get("task") or "").strip():
                p.reopen_task["S"] = e["task"]
            else:
                p.reopen_task.pop("S", None)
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
            # The task of the last reopening is the one in force; a reopening without one (fix what the check names)
            # must not show the reader an older task again.
            if str(e.get("task") or "").strip():
                p.reopen_task[r] = e["task"]
            else:
                p.reopen_task.pop(r, None)
        elif kind is Kind.READING_EXTENDED:
            # After the comparison a reader may only add rows (what a rule written since asks for, or a figure read in
            # part): the rows the comparison saw stay as they are, and only what is added is compared next.
            r = Reader(e["reader"])
            if p.compared is None:
                raise LedgerError(f"{pid} is not compared yet; reopen_reading lets the reader go on")
            if r not in p.packed:
                raise LedgerError(f"reader {r.value} of {pid} is not packed; there is nothing to extend")
            # Extending again before the reader returned gives it a new key (its agent stopped with its session); the
            # rows it added stay and still count from the same rows_before.
            _need(e, "task")
            # A filed paper may be extended too (values the user decided relevant from the scout): its filed rows lack
            # what is added, so it is settled and filed again, the way a verdict changed after filing does.
            if p.filed is not None:
                p.stale_output, p.filed = p.filed, None
            p.extending.setdefault(r, int(_need(e, "rows_before")))
            p.returned.pop(r, None)
            p.checked.pop(r, None)
        elif kind is Kind.CHECKED:
            r = Reader(e["reader"])
            if r not in p.returned:
                raise LedgerError(f"reader {r.value} of {pid} checked before it returned")
            p.checked[r] = int(e["errors"])
        elif kind is Kind.COMPARED and e.get("added"):
            if not p.extending or p.stage is not Stage.READY_TO_COMPARE:
                raise LedgerError(f"{pid}: no added rows ready to compare ({p.next_action()})")
            new = {i["id"]: Item(i["id"], i["status"], i["page"], i["value"], value_b=i.get("value_b", ""))
                   for i in e.get("items", [])}
            if clash := set(new) & set(p.items):
                raise LedgerError(f"{pid}: added disagreements reuse ids {sorted(clash)[:3]}")
            p.items.update(new)
            p.compared = _need(e, "counts")
            p.extending = {}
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
        elif kind is Kind.SCOUT_PACKED:
            if p.candidates is not None and any(c.decision for c in p.candidates.values()):
                raise LedgerError(f"{pid} has decided scout candidates; the scout can no longer be replaced")
            p.scout_packed = _need(e, "prompt_version")
            p.scout_returned = p.scout_errors = p.candidates = None
            p.reopen_task.pop("S", None)
        elif kind is Kind.SCOUT_RETURNED:
            if p.scout_packed is None:
                raise LedgerError(f"the scout of {pid} returned without being packed")
            if e.get("status") not in ("done", "partial"):
                raise LedgerError("returned status must be done or partial")
            p.scout_returned, p.scout_errors = e["status"], int(e.get("errors", 0))
        elif kind is Kind.CANDIDATES_FILTERED:
            if p.scout_returned is None or p.scout_errors:
                raise LedgerError(f"the scout of {pid} must return with 0 errors before its candidates are filtered")
            if set(p.returned) != set(Reader):
                raise LedgerError(f"{pid} needs both readers' rows before the scout's candidates are filtered")
            if p.candidates is not None and any(c.decision for c in p.candidates.values()):
                raise LedgerError(f"{pid} has decided scout candidates; reopen them before filtering again")
            p.candidates = {c["id"]: Candidate(c["id"], str(c.get("page", "")), c.get("material", ""),
                                               c.get("property", ""), c.get("value", ""),
                                               list(c.get("covered_by", [])), str(c.get("match_kind", "")))
                            for c in e.get("candidates", [])}
        elif kind is Kind.CANDIDATE_DECIDED:
            c = _candidate(p, e)
            d = Decision(_need(e, "decision"))
            _need(e, "user_words")   # what the user said, kept as the record of who decided
            if d is Decision.NOT_RELEVANT:
                _need(e, "reason")
            if d is Decision.NOT_COVERED and not c.covered:
                raise LedgerError(f"{c.id} is not matched to a pair row; there is nothing to uncover")
            if c.decision is not None:
                c.previous.append(c.decision.value)
            if d is not Decision.RELEVANT or c.decision is not Decision.RELEVANT:
                c.rule, c.rule_declined = None, False
            if d is Decision.NOT_COVERED:
                c.covered_by, c.match_kind, c.decision = [], "", None
            else:
                c.decision = d
            c.reason, c.user_words = e.get("reason", ""), e["user_words"]
        elif kind in (Kind.CANDIDATE_RULE_ADDED, Kind.CANDIDATE_RULE_DECLINED):
            c = _candidate(p, e)
            if c.decision is not Decision.RELEVANT:
                raise LedgerError(f"{c.id} was not decided relevant")
            if c.rule is not None:
                raise LedgerError(f"{c.id} already has a rule outcome")
            c.rule = _need(e, "rule" if kind is Kind.CANDIDATE_RULE_ADDED else "reason")
            c.rule_declined = kind is Kind.CANDIDATE_RULE_DECLINED
        elif kind is Kind.FILED:
            if p.stage is not Stage.READY_TO_FILE:
                raise LedgerError(f"{pid} filed at stage {p.stage.value}; {p.next_action()}")
            p.filed, p.stale_output = _need(e, "output"), None
        elif kind is Kind.UNFILED:
            # A paper filed with no disagreement has no settled item to reopen, so a decision the user makes after
            # filing (how a value is recorded) has no other way back. The filed rows stay as the stale output.
            if p.filed is None:
                raise LedgerError(f"paper {pid} is not filed; there is nothing to take back")
            if not str(e.get("reason") or "").strip() or not str(e.get("user_words") or "").strip():
                raise LedgerError(f"unfiled on {pid} needs a reason and the user_words that decided it")
            p.stale_output, p.filed = p.filed, None
        elif kind is Kind.DROPPED:
            p.dropped = _need(e, "reason")
        elif kind is Kind.WITHDRAWN:
            # Filed rows cannot be dropped, and a packet is tied to its PDF, so a better copy of an article is read as
            # a new paper and the old one is withdrawn: closed like a dropped paper and left out of every export.
            if p.filed is None and p.stale_output is None:
                raise LedgerError(f"paper {pid} is not filed; drop it instead")
            new, reason = _need(e, "replaced_by"), _need(e, "reason")
            if new == pid:
                raise LedgerError(f"paper {pid} cannot replace itself")
            self.paper(new)
            p.replaced_by, p.dropped = new, f"withdrawn, replaced by {new}: {reason}"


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


def _candidate(p: Paper, e: dict) -> Candidate:
    cid = _need(e, "candidate")
    if p.candidates is None or cid not in p.candidates:
        raise LedgerError(f"{p.id} has no scout candidate {cid}")
    return p.candidates[cid]


DISCOVERY_KINDS = (Kind.FIRST_PASS_IMPORTED, Kind.SCOUTS_PACKED, Kind.SCOUT_FINISHED, Kind.MATCHED,
                   Kind.CHECK_SETTLED, Kind.CHECK_REOPENED, Kind.SCOUT_RULE_ADDED, Kind.SCOUT_RULE_DECLINED,
                   Kind.FIND_DECIDED)


def _apply_discovery(p: Paper, kind: Kind, e: dict) -> None:
    from .discovery import finding_allowed

    d = p.discovery = p.discovery or Discovery()
    pid = p.id
    decided = any(f.decision for f in d.finds.values())
    if kind is Kind.FIRST_PASS_IMPORTED:
        # Before the match only, since the checks a person settles were made against the first pass as it was.
        if d.matched is not None:
            raise LedgerError(f"{pid} is matched; its first pass can no longer be replaced")
        d.first_pass = {"source": _need(e, "source"), "file": _need(e, "file"), "rows": int(_need(e, "rows"))}
    elif kind is Kind.SCOUTS_PACKED:
        s = e.get("scout")
        if s not in SCOUTS:
            raise LedgerError(f"scout must be one of {', '.join(SCOUTS)}")
        if d.matched is not None:
            raise LedgerError(f"{pid} is matched; its scouts can no longer be replaced")
        d.packed[s] = _need(e, "prompt_version")
        d.returned.pop(s, None)
        d.errors.pop(s, None)
        p.reopen_task.pop(s, None)
    elif kind is Kind.SCOUT_FINISHED:
        s = e.get("scout")
        if s not in d.packed:
            raise LedgerError(f"scout {s} of {pid} finished without being packed")
        if e.get("status") not in ("done", "partial"):
            raise LedgerError("returned status must be done or partial")
        d.returned[s], d.errors[s] = e["status"], int(e.get("errors", 0))
    elif kind is Kind.READING_REOPENED:
        s = e["reader"]
        if s not in d.packed:
            raise LedgerError(f"scout {s} of {pid} is not packed; there is nothing to reopen")
        if d.matched is not None:
            raise LedgerError(f"{pid} is matched; a scout's reading cannot change after the match")
        _need(e, "reason")
        d.returned.pop(s, None)
        d.errors.pop(s, None)
        if str(e.get("task") or "").strip():
            p.reopen_task[s] = e["task"]
        else:
            p.reopen_task.pop(s, None)
    elif kind is Kind.MATCHED:
        if p.stage is not Stage.READY_TO_MATCH and d.matched is None:
            raise LedgerError(f"{pid} matched at stage {p.stage.value}; {p.next_action()}")
        if any(c.settled for c in d.checks.values()) or decided:
            raise LedgerError(f"{pid} has settled checks or decided finds; reopen them before matching again")
        d.matched = _need(e, "counts")
        d.checks = {c["id"]: Check(c["id"], c["kind"], str(c.get("page", "")), c.get("value", ""),
                                   c.get("other", ""), c.get("note", "")) for c in e.get("checks", [])}
        d.finds = {f["id"]: Find(f["id"], str(f.get("page", "")), f.get("material", ""), f.get("property", ""),
                                 f.get("value", ""), list(f.get("scouts", [])), f.get("held_by"))
                   for f in e.get("finds", [])}
    elif kind is Kind.CHECK_SETTLED:
        c = _check(p, e)
        finding = _need(e, "finding")
        if not finding_allowed(c.kind, finding):
            from .discovery import FINDINGS, CheckKind
            raise LedgerError(f"{c.id} is a {c.kind} check; its finding is one of "
                              f"{', '.join(FINDINGS[CheckKind(c.kind)])}")
        cause = Cause(_need(e, "cause"))
        _need(e, "basis")
        held = [f for f in d.finds.values() if f.held_by == c.id]
        if c.settled:
            if any(f.decision for f in held):
                raise LedgerError(f"the user decided the find {c.id} holds; that decision stands on this finding")
            c.previous.append(f"{c.finding}/{c.cause.value}")
            if not (cause is Cause.RULE_UNCLEAR and c.cause is Cause.RULE_UNCLEAR):
                c.rule, c.rule_declined = None, False
        c.finding, c.cause = finding, cause
    elif kind is Kind.CHECK_REOPENED:
        c = _check(p, e)
        _need(e, "reason")
        if any(f.decision for f in d.finds.values() if f.held_by == c.id):
            raise LedgerError(f"the user decided the find {c.id} holds; that decision stands on this finding")
        if c.settled:
            c.previous.append(f"{c.finding}/{c.cause.value}")
        c.finding = c.cause = c.rule = None
        c.rule_declined = False
    elif kind in (Kind.SCOUT_RULE_ADDED, Kind.SCOUT_RULE_DECLINED):
        c = _check(p, e)
        if c.cause is not Cause.RULE_UNCLEAR:
            raise LedgerError(f"{c.id} was not settled as rule_unclear")
        if c.rule is not None:
            raise LedgerError(f"{c.id} already has a rule outcome")
        c.rule = _need(e, "rule" if kind is Kind.SCOUT_RULE_ADDED else "reason")
        c.rule_declined = kind is Kind.SCOUT_RULE_DECLINED
    elif kind is Kind.FIND_DECIDED:
        fid = _need(e, "find")
        if fid not in d.finds:
            raise LedgerError(f"{pid} has no find {fid}")
        f = d.finds[fid]
        shown = d.shown(f)
        if shown is None:
            raise LedgerError(f"{fid} waits for check {f.held_by} to be settled on the page image")
        if not shown:
            raise LedgerError(f"{fid} was closed by check {f.held_by}: the value is not printed as the scout read it")
        dec = FindDecision(_need(e, "decision"))
        _need(e, "user_words")
        if dec is FindDecision.NOT_RELEVANT:
            _need(e, "reason")
        if f.decision is not None:
            f.previous.append(f.decision.value)
        f.decision, f.reason, f.user_words = dec, e.get("reason", ""), e["user_words"]


def _check(p: Paper, e: dict) -> Check:
    cid = _need(e, "check")
    if p.discovery is None or cid not in p.discovery.checks:
        raise LedgerError(f"{p.id} has no check {cid}")
    return p.discovery.checks[cid]
