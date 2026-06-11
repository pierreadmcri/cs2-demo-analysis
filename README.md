# CS2 Demo Analysis

A Flask web app that turns a Counter-Strike 2 demo (`.dem`) file into a full
**match report**: team scores, a per-player scoreboard, a round-by-round
timeline, and player-position heatmaps overlaid on the official map radar.

Upload a demo and the app parses it with
[awpy 2.x](https://github.com/pnxenopoulos/awpy) and renders the result.

![flow](https://img.shields.io/badge/CS2-demo%20analysis-d9534f)

## Features

- Upload `.dem` files through a simple web UI.
- **Team scores** detected from the demo (clan names when available), with the
  final round count for each team.
- **Player scoreboard** per team, sorted by rating:
  - Kills / Deaths / Assists, +/- and K/D
  - Headshot percentage
  - ADR (average damage per round)
  - KAST% (rounds with a kill, assist, survival or trade)
  - Impact and an HLTV-style **rating**, computed by `awpy.stats`
- **Round timeline**: winner, end reason (elimination, defuse, explosion,
  time) and bomb-plant site for every round.
- **Position heatmaps** for both T and CT sides (histogram, hexbin or KDE),
  filtered to alive players during live rounds. Heatmaps are best-effort: if
  the radar assets are missing the stats report still renders.
- Uploaded demos are deleted from disk right after processing.

## Requirements

- Python 3.11+
- The Python packages in [`requirements.txt`](requirements.txt)
  (`flask`, `awpy`, `matplotlib`).

## Setup

```bash
# 1. (Recommended) create a virtual environment
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Download the map radar images + coordinate metadata (one time)
awpy get maps
```

> `awpy get maps` downloads the radar PNGs and the map metadata that awpy uses
> to convert in-game coordinates to radar pixels. Without it the app still
> produces the full stats report, just without heatmaps.

## Running

```bash
python app.py
```

Then open <http://127.0.0.1:5000> in your browser.

Environment variables:

| Variable      | Default     | Description                              |
| ------------- | ----------- | ---------------------------------------- |
| `PORT`        | `5000`      | Port the server listens on.              |
| `FLASK_DEBUG` | `0`         | Set to `1` to enable Flask debug mode.   |

## How it works

1. The uploaded demo is parsed once with `awpy.Demo(path).parse()`, requesting
   the extra `team_clan_name` player property so players can be grouped into
   their actual teams.
2. `analysis.py` builds the report:
   - **Scoreboard** — kills/deaths/assists/HS% are aggregated from the kill
     feed (`demo.kills`, team kills excluded); ADR, KAST%, impact and rating
     come from [`awpy.stats`](https://awpy.readthedocs.io/).
   - **Teams & score** — players are grouped by clan name (with a
     starting-side fallback), and each round's winning side is mapped to a
     team through the per-round side assignments, so half-time and overtime
     swaps are handled.
   - **Rounds** — winner, end reason and bomb site from `demo.rounds`.
   - **Heatmaps** — alive-player `(X, Y, Z)` positions for each side are
     passed to `awpy.plot.heatmap`, which handles the world-to-radar
     transform.
3. The Flask layer (`app.py`) only handles the upload and renders the report.

## Project structure

```
.
├── app.py                # Flask routes + upload handling
├── analysis.py           # demo parsing, stats, teams, rounds, heatmaps
├── requirements.txt
├── templates/
│   ├── index.html        # upload form
│   └── results.html      # match report (scoreboard, rounds, heatmaps)
└── static/
    ├── uploads/          # transient demo uploads (git-ignored, auto-deleted)
    └── images/           # generated heatmaps (git-ignored)
```

## Notes & limitations

- CS2 demos are large; the upload cap is **1 GB** (`MAX_CONTENT_LENGTH` in
  `app.py`). Parsing a full match takes ~30 s for a pro demo.
- awpy requires the standard round events (`round_officially_ended`, …);
  some early-2023 CS2 beta demos lack them and will fail to parse.
- This app is intended for **local / development use**. Run it behind a proper
  WSGI server (e.g. gunicorn) and add authentication before exposing it
  publicly.
- Generated heatmaps accumulate in `static/images/`; clean it up periodically.

## License

No license specified yet. Add one if you intend to share or distribute this.
