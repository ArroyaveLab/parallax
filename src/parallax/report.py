"""A one-page report of a project, for a reader who does not read code.

It shows every paper's stage and what it waits for, the disagreement per prompt version (the measure of the refining
loop), what caused the disagreements, the rules the loop added or declined, what the scout found and how the user
decided it, and what is still open. The page is a single HTML file with no scripts, written next to the project's
prompt.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from html import escape

from .project import Extraction
from .state import Cause, Decision, Stage

CAUSE_LABEL = {
    Cause.RULE_UNCLEAR: "prompt unclear",
    Cause.READER_SLIP: "reader slip",
    Cause.TEXT_LAYER: "PDF text misled",
    Cause.PAIRING_ARTIFACT: "pairing artifact",
    Cause.MISPRINT: "misprint in the paper",
}
CAUSE_NOTE = {
    Cause.RULE_UNCLEAR: "both readings follow the prompt; a rule removes it",
    Cause.READER_SLIP: "one reader broke a stated rule; what two readers are there to catch",
    Cause.TEXT_LAYER: "the PDF text differs from the printed page",
    Cause.PAIRING_ARTIFACT: "the readings agree; the comparison paired rows badly",
    Cause.MISPRINT: "the paper itself is inconsistent",
}
# Categorical slots 1-5 of the dataviz reference palette, in its validated order; unsettled is neutral gray.
COLORS = {"light": ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#b3b3b3"],
          "dark": ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#5c5c5c"]}
STAGE_LABEL = {
    Stage.LISTED: "entered", Stage.PACKED: "packed", Stage.READING: "being read", Stage.CHECKING: "being checked",
    Stage.READY_TO_COMPARE: "ready to compare", Stage.SETTLING: "settling", Stage.SCOUTING: "waiting for the scout",
    Stage.READY_TO_FILE: "ready to file", Stage.LEARNING: "waiting for rules",
    Stage.DECIDING: "waiting for the user's decisions", Stage.CONCLUDED: "concluded", Stage.DROPPED: "dropped",
}
DECISION_LABEL = {Decision.RELEVANT: "relevant", Decision.NOT_RELEVANT: "not relevant", Decision.UNSURE: "unsure",
                  Decision.NOT_COVERED: "not the pair's value"}


@dataclass
class Round:
    label: str
    version: str
    papers: list[str]
    lines: int
    counts: list[int]  # one per cause, then unsettled

    @property
    def disagreements(self) -> int:
        return sum(self.counts)

    def share(self, n: int) -> float:
        return n / self.lines if self.lines else 0.0


def _rounds(ex: Extraction) -> list[Round]:
    out = []
    for n, r in enumerate(ex.scoreboard()["rounds"], 1):
        counts = [r["by_cause"][c.value] for c in Cause] + [r["unsettled"]]
        label = f"Round {n}" if r["prompt_version"] != "mixed" else "Mixed prompts"
        out.append(Round(label, r["prompt_version"], r["papers"], r["lines"], counts))
    return out


def _pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def _nice_top(x: float) -> float:
    for top in (0.01, 0.02, 0.05, 0.1, 0.2, 0.25, 0.5, 1.0):
        if x <= top:
            return top
    return 1.0


def chart(rounds: list[Round]) -> str:
    """Stacked columns, one per prompt version: the share of compared lines the readers disagreed on, by cause."""
    if not rounds:
        return "<p class='muted'>No paper has been compared yet.</p>"
    names = [CAUSE_LABEL[c] for c in Cause] + ["not settled yet"]
    top = _nice_top(max(r.share(r.disagreements) for r in rounds) * 1.15 or 0.01)
    band, bar, left, h, pad_top = 96, 24, 52, 220, 24
    w = left + band * len(rounds) + 16

    def y(v: float) -> float:
        return pad_top + h - h * v / top

    parts = [f"<svg class='chart' viewBox='0 0 {w} {pad_top + h + 44}' width='{w}' role='img' "
             f"aria-label='Disagreement share per prompt version, by cause'>"]
    for k in range(5):
        v = top * k / 4
        parts.append(f"<line class='grid' x1='{left}' x2='{w - 8}' y1='{y(v):.1f}' y2='{y(v):.1f}'/>"
                     f"<text class='tick' x='{left - 6}' y='{y(v) + 4:.1f}' text-anchor='end'>{_pct(v)}</text>")
    for i, r in enumerate(rounds):
        x = left + band * i + (band - bar) / 2
        base = 0.0
        segs = [(j, n) for j, n in enumerate(r.counts) if n]
        for s, (j, n) in enumerate(segs):
            lo, hi = y(base), y(base + r.share(n))
            gap = 2 if s else 0  # surface gap between stacked segments
            y0, y1 = hi, lo - gap
            tip = f"{escape(r.label)}, {names[j]}: {n} of {r.lines} lines ({_pct(r.share(n))})"
            if s == len(segs) - 1 and y1 - y0 > 4:  # rounded data-end on the top segment only
                d = (f"M{x},{y1:.1f} V{y0 + 4:.1f} Q{x},{y0:.1f} {x + 4},{y0:.1f} H{x + bar - 4} "
                     f"Q{x + bar},{y0:.1f} {x + bar},{y0 + 4:.1f} V{y1:.1f} Z")
                parts.append(f"<path class='s{j}' d='{d}'><title>{tip}</title></path>")
            else:
                parts.append(f"<rect class='s{j}' x='{x}' y='{y0:.1f}' width='{bar}' height='{max(y1 - y0, 1):.1f}'>"
                             f"<title>{tip}</title></rect>")
            base += r.share(n)
        cx = x + bar / 2
        parts.append(f"<text class='val' x='{cx}' y='{y(base) - 6:.1f}' text-anchor='middle'>"
                     f"{_pct(r.share(r.disagreements))}</text>"
                     f"<text class='tick' x='{cx}' y='{pad_top + h + 18}' text-anchor='middle'>{escape(r.label)}</text>"
                     f"<text class='tick small' x='{cx}' y='{pad_top + h + 34}' text-anchor='middle'>"
                     f"{escape(r.version)}</text>")
    parts.append(f"<line class='axis' x1='{left}' x2='{w - 8}' y1='{y(0)}' y2='{y(0)}'/></svg>")
    legend = "".join(f"<span class='key'><i class='s{j}'></i>{escape(n)}</span>" for j, n in enumerate(names))
    return f"<div class='legend'>{legend}</div>{''.join(parts)}"


@dataclass
class Scout:
    """What the scout found, per paper, and where each candidate the pair did not read stands with the user."""
    papers: list[list[str]]
    decided: list[list[str]]
    waiting: list[list[str]]
    total: int = 0
    covered: int = 0


def _scout(papers) -> Scout:
    out = Scout([], [], [])
    for _, p in papers:
        if p.candidates is None:
            continue
        cands = list(p.candidates.values())
        out.total += len(cands)
        out.covered += sum(c.covered for c in cands)
        count = {d: sum(not c.covered and c.decision is d for c in cands) for d in Decision}
        out.papers.append([escape(p.id), str(len(cands)), str(sum(c.covered for c in cands)),
                           str(count[Decision.RELEVANT]), str(count[Decision.NOT_RELEVANT]),
                           str(sum(c.open for c in cands))])
        for c in cands:
            where = [escape(c.id), f"p.{escape(c.page)}", escape(c.material), escape(c.prop), escape(c.value)]
            if c.open:
                out.waiting.append(where + ["unsure" if c.decision is Decision.UNSURE else ""])
            elif not c.covered:
                rule = (f"declined: {escape(c.rule or '')}" if c.rule_declined else escape(c.rule or "")) \
                    if c.decision is Decision.RELEVANT else ""
                out.decided.append(where + [DECISION_LABEL[c.decision], escape(c.user_words), escape(c.reason), rule])
    return out


def _table(head: list[str], rows: list[list[str]], empty: str) -> str:
    if not rows:
        return f"<p class='muted'>{escape(empty)}</p>"
    th = "".join(f"<th>{escape(h)}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>"


def build(ex: Extraction) -> str:
    folders = ex.siblings()
    name = (ex.project or ex.root).name
    papers = [(f, p) for f in folders for p in f.ledger.papers.values()]
    titles = {pid: rec.get("title", "") for f in folders for pid, rec in f.papers().items()}
    rounds = _rounds(ex)

    stages = [p.stage for _, p in papers]
    n_open = sum(s not in (Stage.CONCLUDED, Stage.DROPPED) for s in stages)
    summary = (f"{len(papers)} papers in {len(folders)} extractor folder{'s' * (len(folders) != 1)}: "
               f"{stages.count(Stage.CONCLUDED)} concluded, {n_open} open, {stages.count(Stage.DROPPED)} dropped. "
               f"Current prompt {escape(ex.prompt_version())}.")
    if len(rounds) >= 2:
        a, b = rounds[-2], rounds[-1]
        summary += (f" From {escape(a.label)} to {escape(b.label)} the readers' disagreement went from "
                    f"{_pct(a.share(a.disagreements))} to {_pct(b.share(b.disagreements))} of compared lines, and "
                    f"the share caused by an unclear prompt from {_pct(a.share(a.counts[0]))} to "
                    f"{_pct(b.share(b.counts[0]))}.")
    scout = _scout(papers)
    misprint_rows = [[escape(pp.id), r, escape(str(m.get("location", ""))), escape(str(m.get("quote", ""))),
                      escape(str(m.get("what", "")))]
                     for f, pp in papers for r, ms in f.misprints(pp.id).items() for m in ms]
    if scout.papers:
        n_dec, n_wait = len(scout.decided), len(scout.waiting)
        summary += (f" The scout read {len(scout.papers)} paper{'s' * (len(scout.papers) != 1)} and listed "
                    f"{scout.total} values: {scout.covered} {'is' if scout.covered == 1 else 'are'} also in the "
                    f"pair's rows, {n_dec} {'was' if n_dec == 1 else 'were'} decided by the user, {n_wait} "
                    f"wait{'s' * (n_wait == 1)} for a decision.")

    paper_rows = []
    for f, p in sorted(papers, key=lambda fp: (fp[1].stage is Stage.CONCLUDED, fp[0].root.name, fp[1].id)):
        settled = sum(i.settled for i in p.items.values())
        dis = f"{settled} of {len(p.items)} settled" if p.compared is not None else ""
        nxt = p.next_action() if p.stage is not Stage.DROPPED else f"dropped: {p.dropped}"
        paper_rows.append([escape(p.id), escape(titles.get(p.id) or p.title), escape(f.root.name),
                           STAGE_LABEL[p.stage], dis, escape(nxt)])

    round_rows = [[escape(r.label), f"<code>{escape(r.version)}</code>", escape(", ".join(r.papers)), str(r.lines),
                   str(r.disagreements), _pct(r.share(r.disagreements)), _pct(r.share(r.counts[0])),
                   *[str(n) for n in r.counts]] for r in rounds]
    round_head = ["Round", "Prompt", "Papers", "Lines compared", "Disagreements", "Share", "Prompt-unclear share",
                  *[CAUSE_LABEL[c] for c in Cause], "not settled"]

    cause_rows = [[CAUSE_LABEL[c], escape(CAUSE_NOTE[c]), str(sum(r.counts[k] for r in rounds))]
                  for k, c in enumerate(Cause)]

    log = ex.prompt_dir / "rules.jsonl"
    added = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x.strip()] if log.exists() else []
    rule_rows = [[str(r["rule"]), escape(r["title"]), escape(r["text"]),
                  escape(", ".join(r["items"] + r.get("candidates", [])) or "basis: " + r.get("basis", "")),
                  escape(r.get("by", "")), f"<code>{escape(r['version_before'])}</code> to "
                  f"<code>{escape(r['version_after'])}</code>"] for r in added]
    declined = [[escape(i.id), escape(i.rule or "")] for _, p in papers for i in p.items.values() if i.rule_declined]
    waiting = [[escape(i.id), f"p.{escape(i.page)}", escape(i.value), escape(i.status)]
               for _, p in papers for i in p.items.values() if not i.settled]
    no_rule = [[escape(i.id), f"p.{escape(i.page)}", escape(i.value)]
               for _, p in papers for i in p.items.values() if i.settled and not i.learned]

    def css_colors(mode: str) -> str:
        return "".join(f".s{j}{{fill:{c};background:{c}}}" for j, c in enumerate(COLORS[mode]))

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>parallax report: {escape(name)}</title>
<style>
:root{{color-scheme:light;--bg:#fff;--text:#191919;--muted:#666;--line:#e3e3e3;--axis:#bdbdbd}}
@media (prefers-color-scheme:dark){{:root{{color-scheme:dark;--bg:#191919;--text:#efefef;--muted:#9c9c9c;
--line:#333;--axis:#555}}}}
body{{font:15px/1.5 system-ui,sans-serif;background:var(--bg);color:var(--text);max-width:1100px;margin:2em auto;
padding:0 1.2em}}
h1{{font-size:1.5em;margin:0 0 .2em}} h2{{font-size:1.15em;margin:2em 0 .5em}}
.muted,.tick{{color:var(--muted);fill:var(--muted)}} .tick{{font-size:12px}} .small{{font-size:10px}}
.val{{font-size:12px;fill:var(--text)}}
.grid{{stroke:var(--line);stroke-width:1}} .axis{{stroke:var(--axis);stroke-width:1}}
table{{border-collapse:collapse;width:100%;font-size:13px}} th,td{{text-align:left;padding:.35em .6em;
border-bottom:1px solid var(--line);vertical-align:top}} th{{color:var(--muted);font-weight:600}}
code{{font-size:12px}} .legend{{display:flex;flex-wrap:wrap;gap:.4em 1.2em;font-size:13px;margin:.4em 0}}
.key i{{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:.4em}}
{css_colors("light")}
@media (prefers-color-scheme:dark){{{css_colors("dark")}}}
</style></head><body>
<h1>{escape(name)}</h1>
<p class="muted">parallax report, {date.today().isoformat()}. Two independent readers per paper; a reviewer settles
each disagreement on the page image. A scout, where one was packed, lists every value of a material the page prints,
and the user decides each one the pair did not read.</p>
<p>{summary}</p>

<h2>Is the refining loop working?</h2>
<p class="muted">Each column is one version of the prompt. Its height is the share of compared lines the two readers
disagreed on; the colors say why. A falling "prompt unclear" part means the rules are working.</p>
{chart(rounds)}
{_table(round_head, round_rows, "No round yet.")}

<h2>Papers</h2>
{_table(["Paper", "Title", "Extractor folder", "Stage", "Disagreements", "Waiting for"], paper_rows,
        "No paper entered yet.")}

<h2>What caused the disagreements</h2>
{_table(["Cause", "Meaning", "Count"], cause_rows, "")}

<h2>Rules the loop added</h2>
{_table(["Rule", "Title", "Text", "Disagreements it settles, or its basis", "By", "Prompt"], rule_rows,
        "No rule added yet.")}

<h2>Rules declined, with the reason</h2>
{_table(["Disagreement", "Reason"], declined, "None declined.")}

<h2>What the scout found</h2>
<p class="muted">Values the scout listed, how many the pair's rows already hold, and the user's decisions on the
rest. A relevant value becomes a rule for the pair, or a reason why not.</p>
{_table(["Paper", "Values listed", "In the pair's rows", "Relevant", "Not relevant", "Waiting for the user"],
        scout.papers, "No scout was packed.")}
<p class="muted">The user's decisions, in the user's own words:</p>
{_table(["Candidate", "Page", "Material", "Property", "Value", "Decision", "User's words", "Reason", "Rule"],
        scout.decided, "None decided yet.")}

<h2>Misprints the readers noted</h2>
<p class="muted">Places where a reader found the paper contradicting itself. They are not disagreements, so each is
checked here on the page image.</p>
{_table(["Paper", "Reader", "Location", "Quote", "What"], misprint_rows, "None noted.")}

<h2>Still open</h2>
<p class="muted">Disagreements not yet settled on the page image:</p>
{_table(["Disagreement", "Page", "Value", "Kind"], waiting, "None.")}
<p class="muted">Settled as "prompt unclear" but without a rule or a reason yet:</p>
{_table(["Disagreement", "Page", "Value"], no_rule, "None.")}
<p class="muted">Scout values waiting for the user's decision:</p>
{_table(["Candidate", "Page", "Material", "Property", "Value", "Note"], scout.waiting, "None.")}
</body></html>
"""


def write(ex: Extraction):
    """Write report.html in the project folder (or the standalone folder) and return its path."""
    path = (ex.project or ex.root) / "report.html"
    path.write_text(build(ex), encoding="utf-8")
    return path
