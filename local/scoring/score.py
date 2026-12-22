"""Score readings of one paper against its settled rows, inside the ORCHID-entries scope.

    python score.py O109 --settled <folder of the paper's settled and Sonnet readings> --job jobs/O109_gemma --job jobs/O109_gemma_b

The settled file and the Sonnet readings come from the station's originals_second_reading folder. Those rows predate
property codes, so the scope is cut by topic and value type (IN_SCOPE_TOPICS); rows the local readers wrote carry codes
and are cut by parallax's own scope check. A value is matched by its page and its number, so wording never decides.
What does not match is listed for a reviewer to settle on the page image: a miss, a wrong value, an invented value, or a
value the key itself left out.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from parallax.rows import scope_problems  # noqa: E402

STATION = Path()  # set from --settled in main()
HERE = Path(__file__).parent

# Old topics that hold an ORCHID entry or a calorimetric value the short protocol keeps. composition and other are out:
# in these files they are sample analyses and free text far more often than a phase composition.
IN_SCOPE_TOPICS = {"heat_capacity", "enthalpy_of_formation", "enthalpy_increment", "gibbs_energy", "activity_or_vapor",
                   "entropy", "phase_boundary", "lattice_parameter", "solution_enthalpy", "transformation", "melting",
                   "phase_formation", "solubility"}
IN_SCOPE_TYPES = {"measured", "calculated", "cited", "derived"}
NUMBER = re.compile(r"[-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?")
PAGE = re.compile(r"p\.?\s*(\d+)")


def load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def old_in_scope(r: dict) -> bool:
    return r.get("topic") in IN_SCOPE_TOPICS and r.get("value_type") in IN_SCOPE_TYPES


def signature(r: dict) -> str:
    """A key row's group: topic, value type, quantity with its numbers blanked, and whether it is a figure row."""
    pat = re.sub(r"\d+(?:[.,]\d+)?", "#", r.get("quantity", ""))[:90]
    return "|".join((str(r.get("topic")), str(r.get("value_type")), pat, "FIG" if from_figure(r) else ""))


def from_figure(r: dict) -> bool:
    # The ORCHID pass leaves figure points to ORCHID's figure route.
    return bool(re.match(r"\s*(p\.?\s*\d+\s*,\s*)?fig", str(r.get("location", "")), re.I))


def key_of(r: dict) -> tuple[str, tuple] | None:
    """(page, every number of the value), a decimal comma read as a point and signs unified. Every number, not the
    first, because a cycle line's value is a reaction whose first number (a coefficient, 298 K) many rows share."""
    page = PAGE.search(str(r.get("location", "")))
    value = str(r.get("value", "")).replace("\u2212", "-").replace("\u2013", "-").replace(" ", "")
    nums = []
    for n in NUMBER.findall(value):
        try:
            nums.append(repr(float(n.replace(",", "."))))
        except ValueError:
            nums.append(n)
    if not page:
        return None
    # A value printed in words ("zero", "two") is matched by its words.
    return page.group(1), tuple(nums) or (value.lower(),)


def flipped(k: tuple) -> tuple:
    page, nums = k
    return page, tuple(n[1:] if n.startswith("-") else "-" + n for n in nums)


def wrong_sign(missed: list[dict], extra: list[dict]) -> int:
    """Misses that the reader wrote with the other sign: a sign error, not a missing value (project rules 9, 38, 52)."""
    pool = Counter(k for r in extra if (k := key_of(r)))
    n = 0
    for r in missed:
        k = key_of(r)
        if k and pool[flipped(k)] > 0:
            pool[flipped(k)] -= 1
            n += 1
    return n


def match(key_rows: list[dict], reader_rows: list[dict]) -> tuple[list[dict], list[dict], int]:
    """Key rows the reader missed, reader rows with no key row, and how many key rows were found."""
    pool = Counter(k for r in reader_rows if (k := key_of(r)))
    found, missed = 0, []
    for r in key_rows:
        k = key_of(r)
        if k and pool[k] > 0:
            pool[k] -= 1
            found += 1
        else:
            missed.append(r)
    need = Counter(k for r in key_rows if (k := key_of(r)))
    extra = []
    for r in reader_rows:
        k = key_of(r)
        if k and need[k] > 0:
            need[k] -= 1
        else:
            extra.append(r)
    return missed, extra, found


LIMIT = re.compile(r"\s*(<=|>=|<|>|\u2264|\u2265)")


def limit_lost(key_rows: list[dict], reader_rows: list[dict]) -> int:
    """Key values printed as a limit ("<20") that the reader matched only by number: the number agrees and the
    limit was lost, which the match above cannot see."""
    def with_limit(rows):
        return Counter((k, m.group(1).replace("\u2264", "<=").replace("\u2265", ">=") if (m := LIMIT.match(str(r.get("value", "")))) else "")
                       for r in rows if (k := key_of(r)))
    key, got = with_limit(key_rows), with_limit(reader_rows)
    numbers = Counter(k for (k, _) in got.elements())
    lost = 0
    for (k, sign), n in key.items():
        if sign:
            right = min(n, got[(k, sign)])
            lost += min(n - right, max(0, numbers[k] - got[(k, sign)]))
    return lost


def brief(r: dict) -> dict:
    return {k: r.get(k, "") for k in ("location", "property_code", "topic", "quantity", "value", "unit",
                                      "uncertainty", "phases", "value_type", "quote")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paper")
    ap.add_argument("--job", action="append", default=[], type=Path, help="a local-reader job folder (repeat)")
    ap.add_argument("--settled", required=True, type=Path,
                    help="folder with <paper>_settled.jsonl and, if there are, the Sonnet readings <paper>_readerA.jsonl, "
                         "<paper>_readerB.jsonl")
    args = ap.parse_args()
    global STATION
    STATION = args.settled
    p = args.paper
    scope_file = HERE / "key_scope" / f"{p}.json"
    settled = load(STATION / f"{p}_settled.jsonl")
    if scope_file.exists():
        # Groups marked in scope by hand (a reviewer read each group against the prompt), not the topic cut.
        scope = json.loads(scope_file.read_text(encoding="utf-8"))
        keep = set(scope["in"])
        key = [r for r in settled if signature(r) in keep]
        key_figures = scope.get("figures", [])
        added = HERE / "key_scope" / f"{p}_added.json"
        if added.exists():
            # Values the settled file lacks that are in scope now (reaction Gibbs energies and equilibrium constants), read off the page.
            key += json.loads(added.read_text(encoding="utf-8"))
    elif any(r.get("property_code") for r in settled):
        # Settled rows that carry ORCHID codes (the Fe-Mn-Ga full pass): the key is what the ORCHID-entries checker
        # accepts. Coarser than a hand-marked scope, so read the differences on the page before counting them.
        key = [r for r in settled if not scope_problems(r, "orchid_entries") and not from_figure(r)]
        key_figures = []
    else:
        key = [r for r in settled if old_in_scope(r) and not from_figure(r)]
        key_figures = []
    readers = {}
    for name in ("readerA", "readerB"):
        rows = load(STATION / f"{p}_{name}.jsonl")
        if rows:  # the Sonnet readings are optional
            readers[f"sonnet_{name[-1]}"] = [r for r in rows if not from_figure(r)]
    out_of_scope, detail_flags = {}, {}
    for job in args.job:
        files = list((job / "output").glob("*.jsonl"))
        rows = load(files[0]) if files else []
        tag = job.name.split("_", 1)[1]
        if tag in readers:  # two runs of one reader (s001-inkling-medium, s001-inkling-tuned): name each by its run
            tag = f"{job.resolve().parent.parent.name}/{tag}"
        out_of_scope[tag] = sum(1 for r in rows if scope_problems(r, "orchid_entries"))
        readers[tag] = [r for r in rows if not from_figure(r)]
        flags = job / "figures_to_read.jsonl"
        detail_flags[tag] = load(flags) if flags.exists() else []

    summary, detail = [], {"paper": p, "key_rows": len(key), "key_figures": key_figures, "readers": {},
                           "figure_flags": detail_flags}
    for tag, rows in readers.items():
        missed, extra, found = match(key, rows)
        summary.append({"paper": p, "reader": tag, "key_rows": len(key), "reader_rows": len(rows), "found": found,
                        "missed": len(missed), "wrong_sign": wrong_sign(missed, extra),
                        "limit_lost": limit_lost(key, rows), "extra": len(extra),
                        "recall": round(found / len(key), 3) if key else "",
                        "out_of_scope_rows": out_of_scope.get(tag, ""),
                        "figures_in_key": len(key_figures), "figures_flagged": len(detail_flags.get(tag, [])) if tag in detail_flags else ""})
        detail["readers"][tag] = {"missed": [brief(r) for r in missed], "extra": [brief(r) for r in extra]}

    # Values both local readers wrote alike that the key does not hold: agreement there would hide an error.
    local = [t for t in readers if not t.startswith("sonnet")]
    if len(local) == 2:
        a = Counter(key_of(r) for r in detail["readers"][local[0]]["extra"] if key_of(r))
        b = Counter(key_of(r) for r in detail["readers"][local[1]]["extra"] if key_of(r))
        both = sorted((a & b).elements())
        detail["both_local_extra"] = [list(k) for k in both]
        for s in summary:
            if s["reader"] in local:
                s["both_local_extra"] = len(both)

    out = HERE / "scores"
    out.mkdir(exist_ok=True)
    (out / f"{p}_detail.json").write_text(json.dumps(detail, indent=1, ensure_ascii=False), encoding="utf-8")
    with (out / f"{p}_summary.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0]) + (["both_local_extra"] if "both_local_extra" not in summary[0] else []),
                           extrasaction="ignore")
        w.writeheader()
        w.writerows(summary)
    for s in summary:
        print(s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
