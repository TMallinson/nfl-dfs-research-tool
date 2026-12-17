"""Contest ingest pipeline: parse -> resolve -> validate -> features -> DuckDB -> report."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import duckdb
import polars as pl

from dfs.contest.construction import lineup_features, summarize
from dfs.contest.info import INFO_PATH, field_type, load_info, stakes_tier
from dfs.contest.standings import (
    ContestFile,
    Validation,
    lineup_keys,
    read_standings,
    recompute_ownership,
    slot_names,
    validate,
)
from dfs.core.paths import WAREHOUSE, file_sha256, new_run_id, utcnow_iso
from dfs.staging.resolve import DK_FAMILY, resolve_names
from dfs.staging.slate import Slate, build_slate


@dataclass
class ContestResult:
    cf: ContestFile
    validation: Validation
    resolved: pl.DataFrame
    features: pl.DataFrame
    summary: dict
    run_id: str
    sha256: str


def _dk_positions(cfs: list[ContestFile], mapping: dict[str, str], nfl_pos: dict[str, str]) -> dict[str, str]:
    """DK position = the non-FLEX slot a player was drafted into (any contest); else nflverse family."""
    seen: dict[str, Counter] = defaultdict(Counter)
    for cf in cfs:
        for nm, slot in zip(cf.slots["name"], cf.slots["slot"], strict=True):
            if slot != "FLEX" and nm in mapping:
                seen[mapping[nm]][slot] += 1
    out = {}
    for pid, pos in nfl_pos.items():
        out[pid] = seen[pid].most_common(1)[0][0] if seen.get(pid) else DK_FAMILY.get(pos, pos)
    return out


def run(
    paths: list[Path], season: int, week: int, snapshot_date: str | None = None, persist: bool = True
) -> tuple[Slate, list[ContestResult]]:
    slate = build_slate(season, week, snapshot_date)
    cfs = [read_standings(p) for p in paths]
    names: dict[str, set[str]] = defaultdict(set)
    for cf in cfs:
        for k, v in slot_names(cf).items():
            names[k] |= v
    res = resolve_names(names, slate.players)
    nfl_pos = dict(zip(slate.players["player_id"], slate.players["pos"], strict=True))
    dk_pos = _dk_positions(cfs, res.mapping, nfl_pos)
    pinfo = slate.players.select("player_id", "team", "opp", "game_key", "salary").with_columns(
        pl.col("player_id").replace_strict(dk_pos, default=None).alias("dk_pos")
    )

    results = []
    for cf in cfs:
        run_id = new_run_id(f"contest{cf.contest_id}")
        rs = cf.slots.with_columns(
            pl.col("name").replace_strict(res.mapping, default=None).alias("player_id")
        ).join(pinfo, on="player_id", how="left")
        v = validate(
            cf,
            rs.filter(pl.col("player_id").is_not_null()),
            _subset(res, set(cf.slots["name"]) | set(cf.player_block["name"])),
            slate.players,
            slate.salary_source is not None,
        )
        resolved_ok = rs.filter(
            pl.col("entry_id").is_in(rs.filter(pl.col("player_id").is_null())["entry_id"].implode()).not_()
        )
        feat = lineup_features(resolved_ok, cf.entries)
        summ = summarize(feat, lineup_keys(resolved_ok), cf.entries)
        r = ContestResult(cf, v, rs, feat, summ, run_id, file_sha256(cf.path))
        results.append(r)
        if persist:
            _persist(r, slate, season, week)
    return slate, results


def _subset(res, names: set[str]):
    from dfs.staging.resolve import Resolution

    return Resolution(
        {k: v for k, v in res.mapping.items() if k in names},
        {k: v for k, v in res.method.items() if k in names},
        [n for n in res.unresolved if n in names],
        [n for n in res.ambiguous if n in names],
    )


def _persist(r: ContestResult, slate: Slate, season: int, week: int) -> None:
    cid = r.cf.contest_id
    con = duckdb.connect(str(WAREHOUSE))
    con.begin()  # all-or-nothing per contest
    try:
        con.execute("""
            CREATE TABLE IF NOT EXISTS contest (contest_id BIGINT PRIMARY KEY, season INT, week INT,
              slate VARCHAR, contest_name VARCHAR, entries INT, contest_size INT, fill_rate DOUBLE,
              entry_fee DOUBLE, prize_pool DOUBLE, top_prize DOUBLE, effective_rake DOUBLE,
              max_entries_per_user INT, observed_max_entries_per_user INT, field_type VARCHAR,
              stakes_tier VARCHAR, source_file VARCHAR, source_sha256 VARCHAR, salary_source VARCHAR,
              run_id VARCHAR, ingested_at VARCHAR)""")
        con.execute("""
            CREATE TABLE IF NOT EXISTS contest_payout (contest_id BIGINT, min_rank INT, max_rank INT,
              payout DOUBLE, run_id VARCHAR)""")
        tables = {
            "contest_entry": r.cf.entries.drop("lineup").with_columns(pl.lit(cid).alias("contest_id")),
            "contest_lineup_player": r.resolved.select(
                "entry_id",
                "slot",
                "slot_idx",
                pl.col("name").alias("name_raw"),
                "player_id",
                "dk_pos",
                "team",
                "salary",
            ).with_columns(pl.lit(cid).alias("contest_id")),
            "contest_ownership": recompute_ownership(r.cf).with_columns(
                pl.col("name")
                .replace_strict(
                    dict(zip(r.resolved["name"], r.resolved["player_id"], strict=True)), default=None
                )
                .alias("player_id"),
                pl.lit(cid).alias("contest_id"),
            ),
            "contest_construction": r.features.with_columns(pl.lit(cid).alias("contest_id")),
        }
        for name, df in tables.items():
            df = df.with_columns(pl.col("contest_id").cast(pl.Int64), pl.lit(r.run_id).alias("run_id"))
            con.register("_df", df.to_arrow())
            con.execute(f"CREATE TABLE IF NOT EXISTS {name} AS SELECT * FROM _df WHERE false")
            have = [c[0] for c in con.execute(f"DESCRIBE {name}").fetchall()]
            if set(have) != set(df.columns):
                raise RuntimeError(
                    f"warehouse table {name} schema {sorted(have)} != new {sorted(df.columns)}; it is derived "
                    "data: delete data/warehouse.duckdb and re-run `dfs contest ingest` on all contest files"
                )
            con.execute(f"DELETE FROM {name} WHERE contest_id = ?", [cid])
            con.execute(f"INSERT INTO {name} BY NAME SELECT * FROM _df")
            con.unregister("_df")
        for col, typ in (
            ("places_paid", "INT"),
            ("min_cash", "DOUBLE"),
            ("draft_group_id", "BIGINT"),
            ("cash_line", "DOUBLE"),
            ("info_source", "VARCHAR"),
        ):
            con.execute(f"ALTER TABLE contest ADD COLUMN IF NOT EXISTS {col} {typ}")
        con.execute("DELETE FROM contest WHERE contest_id = ?", [cid])
        con.execute("DELETE FROM contest_payout WHERE contest_id = ?", [cid])
        info = load_info().get(cid, {})
        payouts = info.get("payouts")
        cash_line = None
        if payouts is not None and payouts.height:
            con.register(
                "_p",
                payouts.select("min_rank", "max_rank", "payout")
                .with_columns(
                    pl.lit(cid).cast(pl.Int64).alias("contest_id"), pl.lit(r.run_id).alias("run_id")
                )
                .to_arrow(),
            )
            con.execute("INSERT INTO contest_payout BY NAME SELECT * FROM _p")
            con.unregister("_p")
            places = info["places_paid"]
            # lowest score that still cashed (ties at the boundary cash, splitting the prize)
            cashed = r.cf.entries.filter(pl.col("rank") <= places)
            cash_line = float(cashed["points"].min()) if cashed.height else None
        n = r.cf.entries.height
        size, fee, pool = info.get("contest_size"), info.get("entry_fee"), info.get("prize_pool")
        mepu = info.get("max_entries_per_user") or r.validation.max_entries_per_user
        row = {
            "contest_id": cid,
            "season": season,
            "week": week,
            "slate": "main",
            "contest_name": info.get("contest_name"),
            "entries": n,
            "contest_size": size,
            "fill_rate": n / size if size else None,
            "entry_fee": fee,
            "prize_pool": pool,
            "top_prize": info.get("top_prize"),
            "places_paid": info.get("places_paid"),
            "min_cash": info.get("min_cash"),
            "draft_group_id": info.get("draft_group_id"),
            "cash_line": cash_line,
            "info_source": info.get("info_source", str(INFO_PATH) if info else None),
            # rake actually paid by entrants: 1 - pool / (entries * fee); negative = overlay
            "effective_rake": 1 - pool / (n * fee) if (fee and pool) else None,
            "max_entries_per_user": mepu,
            "observed_max_entries_per_user": r.validation.max_entries_per_user,
            "field_type": field_type(mepu),
            "stakes_tier": stakes_tier(fee),
            "source_file": str(r.cf.path),
            "source_sha256": r.sha256,
            "salary_source": slate.salary_source,
            "run_id": r.run_id,
            "ingested_at": utcnow_iso(),
        }
        con.execute(
            f"INSERT INTO contest ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values())
        )
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
