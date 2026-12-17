"""RotoGuru DK salary + DK points history (2014-2021, weeks 1-17, regular season only).

http://rotoguru1.com/cgi-bin/fyday.pl?week=W&year=YYYY&game=dk&scsv=1 -> HTML with a <pre> block of
semicolon-separated rows: Week;Year;GID;Name;Pos;Team;h/a;Oppt;DK points;DK salary

Checked 2026-12-13: robots.txt 404 (none published), no ToS page, footer "All rights reserved". Fetched once,
2 s apart, cached in data/raw/rotoguru/; private research use only, never redistributed (docs/DECISIONS.md).
Salaries are from DK's "all week (Thu-Mon)" classic slate; DK uses one classic salary per player per week,
which we verify against tidyDK 2020 main-slate files (see tests / docs/DATA_SOURCES.md).
"""

from __future__ import annotations

import html
import re
from pathlib import Path

import polars as pl

from dfs.core import http
from dfs.core.paths import RAW
from dfs.core.teams import dst_name_to_team, norm_team

URL = "http://rotoguru1.com/cgi-bin/fyday.pl?week={week}&year={year}&game=dk&scsv=1"
SEASONS = range(2014, 2022)
WEEKS = range(1, 18)
_PRE = re.compile(r"<pre>(.*?)</pre>", re.S | re.I)

SCHEMA = {
    "season": pl.Int32,
    "week": pl.Int32,
    "rg_gid": pl.Utf8,
    "name_rg": pl.Utf8,
    "name": pl.Utf8,
    "dk_pos": pl.Utf8,
    "team": pl.Utf8,
    "opp": pl.Utf8,
    "is_home": pl.Boolean,
    "dk_points": pl.Float64,
    "salary": pl.Int64,
}


def path_for(year: int, week: int) -> Path:
    return RAW / "rotoguru" / "dk" / f"{year}_w{week:02d}.html"


def download(years=SEASONS, weeks=WEEKS) -> list[Path]:
    http_delay = http.MIN_DELAY_S
    http.MIN_DELAY_S = 2.0
    try:
        return [http.fetch(URL.format(week=w, year=y), path_for(y, w)) for y in years for w in weeks]
    finally:
        http.MIN_DELAY_S = http_delay


def _first_last(name: str) -> str:
    # "Fitzpatrick, Ryan" -> "Ryan Fitzpatrick"; "Smith Jr., Odell" -> "Odell Smith Jr."
    if "," in name:
        last, first = (p.strip() for p in name.split(",", 1))
        return f"{first} {last}"
    return name.strip()


def parse(path: Path) -> pl.DataFrame:
    text = path.read_text(encoding="latin-1")
    m = _PRE.search(text)
    rows = []
    if m:
        lines = [html.unescape(x).strip() for x in m.group(1).splitlines() if x.strip()]
        for ln in lines[1:]:
            f = ln.split(";")
            if len(f) < 10 or not f[9].strip() or int(f[9].replace("$", "").replace(",", "") or 0) <= 0:
                continue  # no/zero salary (e.g. Le'Veon Bell 2020 W7 listed at 0) = not in DK's pool
            pos = f[4].strip().upper()
            pos = "DST" if pos in ("DEF", "D", "DST", "D/ST") else pos
            team = norm_team(f[5])
            name = _first_last(f[3])
            if pos == "DST":
                name = team if dst_name_to_team(name) is None else dst_name_to_team(name)
            rows.append(
                {
                    "season": int(f[1]),
                    "week": int(f[0]),
                    "rg_gid": f[2].strip(),
                    "name_rg": f[3].strip(),
                    "name": name,
                    "dk_pos": pos,
                    "team": team,
                    "opp": norm_team(f[7]) if f[7].strip() not in ("", "-") else None,  # 36 rows have "-"
                    "is_home": f[6].strip().lower() == "h",
                    "dk_points": float(f[8]) if f[8].strip() else None,
                    "salary": int(f[9].replace("$", "").replace(",", "")),
                }
            )
    return pl.DataFrame(rows, schema=SCHEMA)


def load_all() -> pl.DataFrame:
    paths = sorted((RAW / "rotoguru" / "dk").glob("*.html"))
    return pl.concat([parse(p) for p in paths]) if paths else pl.DataFrame(schema=SCHEMA)
