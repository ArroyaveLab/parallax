"""Models parallax refuses to run: those from developers on the Texas prohibited technologies list.

Texas Cyber Command's list (published by DIR, last updated 2026-02-04) bars the software of these developers, and of
"any subsidiary or affiliate", from state-owned devices and networks; the Texas A&M System applies it to personal
devices used for state business too, and reads it to cover a listed developer's open-weight models run locally.
A model built on such a model (a fine-tune of Qwen, say) is refused as well.

    python -m parallax.prohibited <model name or folder>    # exit 1 and the reason when refused
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

LIST_URL = "https://dir.texas.gov/information-security/covered-applications-and-prohibited-technologies"

# Listed developer -> words that name it or its models in a model id, folder name, config or base_model entry.
DEVELOPERS: dict[str, list[str]] = {
    "Alibaba": [r"alibaba", r"qwen", r"qwq", r"tongyi", r"damo"],
    "Baichuan": [r"baichuan"],
    "Baidu": [r"baidu", r"\bernie\b", r"paddle"],
    "Beijing Academy of Artificial Intelligence": [r"\bbaai\b", r"\bbge-", r"\bemu3", r"aquila"],
    "ByteDance": [r"bytedance", r"\bseed-", r"ui-tars", r"doubao"],
    "DeepSeek": [r"deepseek"],
    "iFlytek": [r"iflytek", r"sparkdesk"],
    "Megvii": [r"megvii"],
    "MiniMax": [r"minimax"],
    "Moonshot AI": [r"moonshot", r"\bkimi\b"],
    "SenseTime": [r"sensetime", r"internlm", r"internvl"],  # InternLM was released with SenseTime
    "StepFun": [r"stepfun"],
    "Tencent": [r"tencent", r"hunyuan"],
    "Xiaomi": [r"xiaomi", r"\bmimo\b"],
    "Yitu": [r"\byitu\b"],
    "CloudWalk": [r"cloudwalk"],
    "Zhipu/Z.ai": [r"zhipu", r"\bz\.ai\b", r"zai-org", r"\bglm", r"chatglm", r"cogvlm", r"cogagent"],
}
_PATTERNS = [(dev, re.compile(p, re.I)) for dev, ps in DEVELOPERS.items() for p in ps]


class ProhibitedModel(Exception):
    pass


def developer_of(text: str) -> str | None:
    """The listed developer a name or model description points to, if any."""
    for dev, pat in _PATTERNS:
        if pat.search(text):
            return dev
    return None


def _model_facts(folder: Path) -> str:
    # Only what a model says about itself: its config and the base_model entry of its card. The card's prose is left
    # out, since cards compare themselves with Qwen and DeepSeek in their tables.
    facts = []
    cfg = folder / "config.json"
    if cfg.exists():
        facts.append(cfg.read_text(encoding="utf-8", errors="replace"))
    card = folder / "README.md"
    if card.exists():
        head = card.read_text(encoding="utf-8", errors="replace").split("\n---", 1)[0]
        facts += re.findall(r"^\s*(?:base_model\S*|-\s+\S+/\S+).*$", head, re.M)
    return "\n".join(facts)


def check(model: str) -> None:
    """Raise ProhibitedModel when the name, or the model folder's config or base model, points to a listed developer."""
    text = model
    path = Path(model)
    if path.is_dir():
        text += "\n" + _model_facts(path)
    dev = developer_of(text)
    if dev:
        raise ProhibitedModel(f"{model}: models from {dev} (or built on them) are on the Texas prohibited "
                              f"technologies list and may not run on A&M devices or networks; see {LIST_URL}")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print(__doc__.splitlines()[-1].strip(), file=sys.stderr)
        return 2
    try:
        check(args[0])
    except ProhibitedModel as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
