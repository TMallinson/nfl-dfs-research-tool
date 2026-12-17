"""Historical DK salary files from public GitHub repos (cached, pinned by commit SHA).

Sources (docs/DATA_SOURCES.md; user approved 2026-12-13 "use whatever you can find"):
  * Dmunslow/tidyDK   data/salaries/*.csv   2020   MIT
  * pureslurp/DKNFL   20xx/**/DKSalaries*.csv 2022-2024 no licence -> private research use only, never redistributed

Files land in data/raw/github/<owner>__<repo>/<sha>/<path>; a past SHA is never refetched.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from dfs.core.http import fetch, fetch_json
from dfs.core.paths import RAW


@dataclass(frozen=True)
class RepoSource:
    owner: str
    repo: str
    path_re: str
    licence: str


SOURCES = (
    RepoSource("Dmunslow", "tidyDK", r"^data/salaries/DKSalaries_NFL\d{4}_.*\.csv$", "MIT"),
    RepoSource("pureslurp", "DKNFL", r"^20\d\d/.*DKSalaries[^/]*\.csv$", "none (private research use only)"),
)


# Full DK contest-standings CSVs, 2020 (MIT): 16 "nickel" 3-max + 14 Fantasy Football Millionaire 150-max.
# About 800 MB; fetched once into the raw layer (Phase 5 ownership labels).
CONTEST_SOURCES = (RepoSource("Dmunslow", "tidyDK", r"^data/contests/NFL2020_.*\.csv$", "MIT"),)


def _base(src: RepoSource) -> Path:
    return RAW / "github" / f"{src.owner}__{src.repo}"


def resolve_sha(src: RepoSource, pin: str | None = None) -> str:
    """Use a pinned SHA if given, else the newest SHA already cached, else ask GitHub once."""
    if pin:
        return pin
    base = _base(src)
    cached = (
        sorted(
            (p for p in base.glob("*") if p.is_dir() and not p.name.startswith("_")),
            key=lambda p: p.stat().st_mtime,
        )
        if base.exists()
        else []
    )
    if cached:
        return cached[-1].name
    from datetime import date

    meta = fetch_json(
        f"https://api.github.com/repos/{src.owner}/{src.repo}/commits/HEAD",
        base / "_head" / f"{date.today().isoformat()}.json",
    )
    return meta["sha"]


def download(src: RepoSource, sha: str | None = None) -> list[Path]:
    sha = resolve_sha(src, sha)
    root = _base(src) / sha
    tree = fetch_json(
        f"https://api.github.com/repos/{src.owner}/{src.repo}/git/trees/{sha}?recursive=1",
        root / "_tree.json",
    )
    assert not tree.get("truncated"), "tree listing truncated"
    pat = re.compile(src.path_re)
    out = []
    for item in tree["tree"]:
        if item["type"] == "blob" and pat.search(item["path"]):
            url = f"https://raw.githubusercontent.com/{src.owner}/{src.repo}/{sha}/{item['path']}"
            out.append(fetch(url, root / item["path"]))
    return out


def download_all() -> dict[str, list[Path]]:
    return {f"{s.owner}/{s.repo}": download(s) for s in SOURCES}
