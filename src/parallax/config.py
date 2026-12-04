"""Where this user's parallax projects live, asked at setup and kept in a small settings file.

A project is a named folder (Downloads\\ORCHID) holding one prompt and its extractor folders (originals_extractor,
ree_carbonates_extractor). PDFs usually arrive in Downloads first, so that is the location offered. The settings file
is %APPDATA%\\parallax\\config.json on Windows and ~/.config/parallax/config.json elsewhere; PARALLAX_CONFIG overrides.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

PROJECT_FILE = "project.json"
EXTRACTOR_SUFFIX = "_extractor"
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,60}$")


class ConfigError(ValueError):
    pass


def config_path() -> Path:
    if os.environ.get("PARALLAX_CONFIG"):
        return Path(os.environ["PARALLAX_CONFIG"])
    base = os.environ.get("APPDATA") if os.name == "nt" else None
    return (Path(base) if base else Path.home() / ".config") / "parallax" / "config.json"


def suggested_location() -> Path:
    return Path.home() / "Downloads"


def load() -> dict:
    p = config_path()
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def location() -> Path | None:
    loc = load().get("location")
    return Path(loc) if loc else None


def set_location(path: Path) -> Path:
    path = Path(path).expanduser().resolve()
    if path.exists() and not path.is_dir():
        raise ConfigError(f"{path} is a file, not a folder")
    path.mkdir(parents=True, exist_ok=True)
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    cfg = load()
    cfg["location"] = str(path)
    p.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
    return path


def orchid_data(path: str | Path | None = None) -> Path | None:
    """The orchid-data checkout whose phase registry maps phase labels: the path given (and kept for next time),
    else ORCHID_DATA, else the one kept. None when there is none."""
    if path:
        p = Path(path).expanduser().resolve()
        if not (p / "phases" / "systems").is_dir():
            raise ConfigError(f"{p} is not an orchid-data checkout (no phases/systems)")
        cp = config_path()
        cp.parent.mkdir(parents=True, exist_ok=True)
        cfg = load()
        cfg["orchid_data"] = str(p)
        cp.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
        return p
    found = os.environ.get("ORCHID_DATA") or load().get("orchid_data")
    return Path(found) if found else None


def require_location() -> Path:
    loc = location()
    if loc is None:
        raise ConfigError("no location for parallax projects yet: run `python -m parallax setup` (or ask the user and "
                          "call the new_project tool with a location); Downloads is the usual choice")
    return loc


def check_name(name: str, what: str) -> str:
    if not NAME.match(name or ""):
        raise ConfigError(f"a {what} name is letters, digits, - and _, starting with a letter or digit "
                          "(e.g. ORCHID, HEC, ree_carbonates)")
    return name


def projects(loc: Path | None = None) -> list[Path]:
    loc = loc or require_location()
    return sorted(p.parent for p in loc.glob(f"*/{PROJECT_FILE}"))


def project_folder(name: str, loc: Path | None = None) -> Path:
    return (loc or require_location()) / check_name(name, "project")


def extractor_folder(project: Path, name: str) -> Path:
    name = check_name(name, "extractor")
    return Path(project) / (name if name.endswith(EXTRACTOR_SUFFIX) else name + EXTRACTOR_SUFFIX)


def extractors(project: Path) -> list[Path]:
    return sorted(p for p in Path(project).glob(f"*{EXTRACTOR_SUFFIX}") if (p / "ledger.jsonl").exists()
                  or (p / "papers").is_dir())
