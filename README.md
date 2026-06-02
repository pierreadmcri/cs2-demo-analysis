# CS2 Demo Analysis

A small Flask web app that turns a Counter-Strike 2 demo (`.dem`) file into a
**player-position heatmap** overlaid on the official map radar.

Upload a demo, pick a side (T / CT) and a heatmap style, and the app parses the
demo with [awpy 2.x](https://github.com/pnxenopoulos/awpy) and renders the
result.

![flow](https://img.shields.io/badge/CS2-demo%20analysis-d9534f)

## Features

- Upload `.dem` files through a simple web UI.
- Choose the side to visualize: **T** or **CT**.
- Choose the heatmap style: **histogram**, **hexbin**, or **density (KDE)**.
- Positions are filtered to **alive players during live rounds** (awpy filters
  out warmup/freeze-time ticks automatically).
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
> to convert in-game coordinates to radar pixels. The heatmap will not render
> without it — the app shows a clear message reminding you to run it.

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

1. The uploaded demo is parsed with `awpy.Demo(path).parse()`.
2. The map name is read from the demo header (`demo.header["map_name"]`).
3. The tick-level position table (`demo.ticks`, a Polars DataFrame) is filtered
   to alive players (`health > 0`) on the selected `side` (`"t"` / `"ct"`).
4. The raw `(X, Y, Z)` coordinates are passed to `awpy.plot.heatmap`, which
   handles the world-to-radar transform and draws the overlay.
5. The resulting PNG is saved under `static/images/` and shown to the user.

## Project structure

```
.
├── app.py                # Flask app + demo processing
├── requirements.txt
├── templates/
│   ├── index.html        # upload form
│   └── results.html      # heatmap result
└── static/
    ├── uploads/          # transient demo uploads (git-ignored, auto-deleted)
    └── images/           # generated heatmaps (git-ignored)
```

## Notes & limitations

- CS2 demos are large; the upload cap is **500 MB** (`MAX_CONTENT_LENGTH` in
  `app.py`). Parsing a full match can take a while.
- This app is intended for **local / development use**. Run it behind a proper
  WSGI server (e.g. gunicorn) and add authentication before exposing it
  publicly.
- Generated heatmaps accumulate in `static/images/`; clean it up periodically.

## License

No license specified yet. Add one if you intend to share or distribute this.
