"""Deposit a release of this repository on Zenodo, in three separate steps.

    python scripts/zenodo_deposit.py                      dry run: checks and prints what would be sent, sends nothing
    python scripts/zenodo_deposit.py --draft              makes a private draft on Zenodo and uploads the archive
    python scripts/zenodo_deposit.py --publish ID         publishes draft ID (this mints the DOI and cannot be undone)

Add --sandbox to use sandbox.zenodo.org for a trial run. The token is read from ZENODO_TOKEN (ZENODO_SANDBOX_TOKEN
with --sandbox), a personal token with the deposit:write and deposit:actions scopes; it is never written anywhere.
The archive is `git archive` of the committed HEAD, so files that are not committed are never sent. Standard library
only.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOSTS = {False: "https://zenodo.org", True: "https://sandbox.zenodo.org"}


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def versions() -> dict[str, str]:
    pyproject = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    citation = re.search(r'^version: "([^"]+)"', (ROOT / "CITATION.cff").read_text(encoding="utf-8"), re.M)
    return {"pyproject.toml": pyproject and pyproject.group(1), "CITATION.cff": citation and citation.group(1),
            ".zenodo.json": json.loads((ROOT / ".zenodo.json").read_text(encoding="utf-8")).get("version")}


def problems(meta: dict) -> list[str]:
    out = []
    found = versions()
    if len(set(found.values())) != 1:
        out.append(f"versions differ: {found}")
    if git("status", "--porcelain").strip():
        out.append("uncommitted changes (they would not be in the archive)")
    for k in ("title", "creators", "description", "license", "upload_type", "version"):
        if not meta.get(k):
            out.append(f".zenodo.json has no {k}")
    return out


def archive(meta: dict) -> tuple[str, bytes]:
    name = f"parallax-{meta['version']}"
    data = subprocess.run(["git", "archive", "--format=zip", f"--prefix={name}/", "HEAD"], cwd=ROOT,
                          capture_output=True, check=True).stdout
    return f"{name}.zip", data


def summary(meta: dict, fname: str, data: bytes, host: str) -> str:
    files = zipfile.ZipFile(io.BytesIO(data)).namelist()
    creators = "; ".join(f"{c['name']} ({c.get('orcid', 'no ORCID')}), {c.get('affiliation', '')}"
                         for c in meta["creators"])
    lines = [f"Target: {host} (a draft first, published only with --publish)",
             f"Commit: {git('rev-parse', 'HEAD').strip()} ({git('log', '-1', '--format=%s').strip()})",
             f"Title: {meta['title']}", f"Version: {meta['version']}", f"Type: {meta['upload_type']}",
             f"License: {meta['license']}", f"Creators: {creators}", f"Keywords: {', '.join(meta.get('keywords', []))}",
             "Related: " + "; ".join(f"{r['relation']} {r['identifier']}" for r in meta.get("related_identifiers", [])),
             f"File: {fname}, {len(data):,} bytes, sha256 {hashlib.sha256(data).hexdigest()}",
             f"Archive holds {len([f for f in files if not f.endswith('/')])} files:"]
    lines += [f"  {f}" for f in files if not f.endswith("/")]
    return "\n".join(lines)


def call(method: str, url: str, token: str, body: bytes | None = None, ctype: str = "application/json") -> dict:
    req = urllib.request.Request(url, data=body, method=method,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": ctype})
    with urllib.request.urlopen(req) as r:
        text = r.read()
    return json.loads(text) if text else {}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sandbox", action="store_true")
    ap.add_argument("--draft", action="store_true")
    ap.add_argument("--publish", metavar="ID")
    a = ap.parse_args(argv)
    meta = json.loads((ROOT / ".zenodo.json").read_text(encoding="utf-8"))
    host = HOSTS[a.sandbox]
    bad = problems(meta)
    fname, data = archive(meta)
    print(summary(meta, fname, data, host))
    if bad:
        print("\nNot ready:\n  " + "\n  ".join(bad))
        return 1
    if not (a.draft or a.publish):
        print("\nDry run: nothing was sent.")
        return 0
    token = os.environ.get("ZENODO_SANDBOX_TOKEN" if a.sandbox else "ZENODO_TOKEN")
    if not token:
        print("\nNo token in the environment; nothing was sent.")
        return 1
    if a.publish:
        dep = call("POST", f"{host}/api/deposit/depositions/{a.publish}/actions/publish", token)
        print(f"\nPublished: DOI {dep.get('doi')}, {dep.get('links', {}).get('html')}")
        return 0
    dep = call("POST", f"{host}/api/deposit/depositions", token, b"{}")
    call("PUT", f"{dep['links']['bucket']}/{fname}", token, data, "application/octet-stream")
    dep = call("PUT", f"{host}/api/deposit/depositions/{dep['id']}", token, json.dumps({"metadata": meta}).encode())
    print(f"\nDraft {dep['id']} made, not published. Review it at {dep['links']['html']}, "
          f"then run with --publish {dep['id']}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
