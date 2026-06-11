"""Demo analysis built on awpy 2.x: match stats, scoreboard and heatmaps.

Everything here is Flask-agnostic: ``analyze_demo`` takes a demo path and an
output folder for images, and returns a plain dict that the web layer turns
into a results page. Heatmap images are referenced by file name only.
"""

import uuid
from pathlib import Path

import awpy.plot
import matplotlib

matplotlib.use("Agg")  # headless backend; we only save figures to disk
import matplotlib.pyplot as plt
import polars as pl
from awpy import Demo
from awpy.converters import ROUND_END_REASON_MAP
from awpy.stats import adr, kast, rating

SIDES = {"t": "T side", "ct": "CT side"}


def analyze_demo(demo_path, image_folder, method="hist"):
    """Parse a demo and compute match info, per-player stats and heatmaps.

    Returns a dict with keys ``map_name``, ``teams``, ``rounds`` and
    ``heatmaps`` (see the helpers below for the exact shapes).
    """
    demo = Demo(path=demo_path)
    # team_clan_name lets us group players into their actual teams.
    demo.parse(player_props=["team_clan_name"])

    map_name = (demo.header or {}).get("map_name")
    if not map_name:
        raise ValueError("Could not determine the map name from the demo header.")

    ticks = demo.ticks
    if ticks is None or ticks.is_empty():
        raise ValueError("No tick data found in the demo.")

    team_of = _assign_teams(ticks)
    rounds = _round_summaries(demo.rounds, ticks, team_of)
    players = _player_stats(demo)

    teams = _build_teams(players, rounds, team_of)

    # Heatmaps are best-effort: stats should still render when the radar
    # assets from `awpy get maps` are missing.
    heatmap_error = None
    try:
        heatmaps = _render_heatmaps(ticks, map_name, image_folder, method)
    except (FileNotFoundError, KeyError):
        heatmaps = []
        heatmap_error = (
            "Heatmaps could not be rendered: radar images / map metadata are "
            "missing. Run `awpy get maps` once and analyze the demo again."
        )

    return {
        "map_name": map_name,
        "teams": teams,
        "rounds": rounds,
        "heatmaps": heatmaps,
        "heatmap_error": heatmap_error,
    }


def _steamid_str(col):
    return pl.col(col).cast(pl.Utf8).alias(col)


def _player_stats(demo):
    """Per-player scoreboard rows, keyed by steamid (as str)."""
    kills = demo.kills

    # Kills against the other side only (no team kills / suicides).
    valid_kills = kills.filter(
        pl.col("attacker_steamid").is_not_null()
        & (pl.col("attacker_side") != pl.col("victim_side"))
    )
    kill_agg = (
        valid_kills.group_by("attacker_steamid")
        .agg(
            pl.len().alias("kills"),
            pl.col("headshot").cast(pl.Int64).sum().alias("headshots"),
        )
        .rename({"attacker_steamid": "steamid"})
        .with_columns(_steamid_str("steamid"))
    )

    death_agg = (
        kills.group_by("victim_steamid")
        .agg(pl.len().alias("deaths"))
        .rename({"victim_steamid": "steamid"})
        .with_columns(_steamid_str("steamid"))
    )

    assists = kills.filter(pl.col("assister_steamid").is_not_null())
    if "assister_side" in kills.columns:
        assists = assists.filter(pl.col("assister_side") != pl.col("victim_side"))
    assist_agg = (
        assists.group_by("assister_steamid")
        .agg(pl.len().alias("assists"))
        .rename({"assister_steamid": "steamid"})
        .with_columns(_steamid_str("steamid"))
    )

    # awpy stat helpers return one row per (player, side) with side == "all"
    # holding the match totals.
    adr_all = (
        adr(demo)
        .filter(pl.col("side") == "all")
        .select(["steamid", "adr"])
        .with_columns(_steamid_str("steamid"))
    )
    kast_all = (
        kast(demo)
        .filter(pl.col("side") == "all")
        .select(["steamid", "kast"])
        .with_columns(_steamid_str("steamid"))
    )
    rating_all = rating(demo).filter(pl.col("side") == "all")
    rating_cols = [c for c in ("impact", "rating") if c in rating_all.columns]
    rating_all = rating_all.select(["steamid", *rating_cols]).with_columns(
        _steamid_str("steamid")
    )

    roster = (
        demo.player_round_totals.filter(pl.col("side") == "all")
        .select(["name", "steamid", "n_rounds"])
        .with_columns(_steamid_str("steamid"))
    )

    stats = (
        roster.join(kill_agg, on="steamid", how="left")
        .join(death_agg, on="steamid", how="left")
        .join(assist_agg, on="steamid", how="left")
        .join(adr_all, on="steamid", how="left")
        .join(kast_all, on="steamid", how="left")
        .join(rating_all, on="steamid", how="left")
        .fill_null(0)
    )

    players = []
    for row in stats.iter_rows(named=True):
        kills_n = int(row.get("kills", 0))
        deaths_n = int(row.get("deaths", 0))
        headshots = int(row.get("headshots", 0))
        players.append(
            {
                "steamid": row["steamid"],
                "name": row["name"],
                "n_rounds": int(row["n_rounds"]),
                "kills": kills_n,
                "deaths": deaths_n,
                "assists": int(row.get("assists", 0)),
                "diff": kills_n - deaths_n,
                "kd": round(kills_n / deaths_n, 2) if deaths_n else float(kills_n),
                "hs_pct": round(100 * headshots / kills_n, 1) if kills_n else 0.0,
                "adr": round(float(row.get("adr", 0.0)), 1),
                "kast": round(float(row.get("kast", 0.0)), 1),
                "impact": round(float(row.get("impact", 0.0)), 2),
                "rating": round(float(row.get("rating", 0.0)), 2),
            }
        )
    return players


def _assign_teams(ticks):
    """Map each steamid (str) to a stable team label.

    Prefers the in-game clan names when the demo carries exactly two of them;
    otherwise falls back to the side each player held in the first round
    ("Team A" started CT, "Team B" started T).
    """
    base = ticks.select(["round_num", "steamid", "side"]).unique().with_columns(
        _steamid_str("steamid")
    )

    if "team_clan_name" in ticks.columns:
        clans = (
            ticks.select(["steamid", "team_clan_name"])
            .with_columns(_steamid_str("steamid"))
            .filter(
                pl.col("team_clan_name").is_not_null()
                & (pl.col("team_clan_name").str.strip_chars() != "")
            )
            .group_by(["steamid", "team_clan_name"])
            .len()
            .sort("len", descending=True)
            .unique(subset="steamid", keep="first")
        )
        if clans["team_clan_name"].n_unique() == 2 and clans.height == base[
            "steamid"
        ].n_unique():
            return dict(zip(clans["steamid"].to_list(), clans["team_clan_name"].to_list()))

    first_round = base["round_num"].min()
    first = base.filter(pl.col("round_num") == first_round)
    team_of = {
        sid: ("Team A" if side == "ct" else "Team B")
        for sid, side in zip(first["steamid"].to_list(), first["side"].to_list())
    }

    # Late joiners: copy the team of a player who shared their side in the
    # earliest round where they appear.
    for sid in base["steamid"].unique().to_list():
        if sid in team_of:
            continue
        seen = base.filter(pl.col("steamid") == sid).sort("round_num")
        for row in seen.iter_rows(named=True):
            mates = base.filter(
                (pl.col("round_num") == row["round_num"])
                & (pl.col("side") == row["side"])
                & (pl.col("steamid") != sid)
            )
            known = [team_of[m] for m in mates["steamid"].to_list() if m in team_of]
            if known:
                team_of[sid] = max(set(known), key=known.count)
                break
        team_of.setdefault(sid, "Team A")
    return team_of


def _reason_label(reason):
    if isinstance(reason, int):
        return ROUND_END_REASON_MAP.get(reason, f"reason {reason}")
    return str(reason).replace("_", " ")


def _round_summaries(rounds_df, ticks, team_of):
    """One dict per round: number, winning side/team, end reason, bomb site."""
    # Majority team per (round, side), so the winner side maps to a team name
    # even across half-time and overtime swaps.
    side_team = (
        ticks.select(["round_num", "steamid", "side"])
        .unique()
        .with_columns(_steamid_str("steamid"))
        .with_columns(
            pl.col("steamid")
            .map_elements(lambda s: team_of.get(s, ""), return_dtype=pl.Utf8)
            .alias("team")
        )
        .group_by(["round_num", "side", "team"])
        .len()
        .sort("len", descending=True)
        .unique(subset=["round_num", "side"], keep="first")
    )
    winner_team = {
        (row["round_num"], row["side"]): row["team"]
        for row in side_team.iter_rows(named=True)
    }

    rounds = []
    for row in rounds_df.iter_rows(named=True):
        num = row["round_num"]
        winner = row.get("winner")
        rounds.append(
            {
                "num": int(num),
                "winner": winner,
                "winner_team": winner_team.get((num, winner)),
                "reason": _reason_label(row.get("reason")),
                "bomb_site": (row.get("bomb_site") or "not_planted").replace(
                    "bombsite_", "site "
                ),
            }
        )
    return rounds


def _build_teams(players, rounds, team_of):
    """Group player rows by team, attach scores, sort for display."""
    wins = {}
    for rnd in rounds:
        if rnd["winner_team"]:
            wins[rnd["winner_team"]] = wins.get(rnd["winner_team"], 0) + 1

    grouped = {}
    for player in players:
        team = team_of.get(player["steamid"], "Team A")
        grouped.setdefault(team, []).append(player)

    teams = [
        {
            "name": name,
            "score": wins.get(name, 0),
            "players": sorted(members, key=lambda p: p["rating"], reverse=True),
        }
        for name, members in grouped.items()
    ]
    teams.sort(key=lambda t: t["score"], reverse=True)
    return teams


def _render_heatmaps(ticks, map_name, image_folder, method):
    """Render one position heatmap per side; returns [{side_label, file}]."""
    image_folder = Path(image_folder)
    heatmaps = []
    for side, label in SIDES.items():
        side_ticks = ticks.filter((pl.col("side") == side) & (pl.col("health") > 0))
        if side_ticks.is_empty():
            continue
        points = list(
            zip(
                side_ticks["X"].to_list(),
                side_ticks["Y"].to_list(),
                side_ticks["Z"].to_list(),
            )
        )
        fig, ax = awpy.plot.heatmap(map_name=map_name, points=points, method=method)
        ax.set_title(f"{label} positions on {map_name}")
        image_name = f"heatmap_{side}_{uuid.uuid4().hex}.png"
        fig.savefig(image_folder / image_name, bbox_inches="tight")
        plt.close(fig)
        heatmaps.append({"side": side, "side_label": label, "file": image_name})
    return heatmaps
