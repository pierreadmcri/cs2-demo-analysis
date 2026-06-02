"""Flask web app to analyze Counter-Strike 2 demo (.dem) files.

Upload a .dem file, parse it with awpy 2.x, then render a heatmap of player
positions for a chosen side, overlaid on the official map radar.

Quick start:
    pip install -r requirements.txt
    awpy get maps          # downloads radar images + map metadata (one time)
    python app.py

awpy 2.x ships the coordinate metadata and radar images via ``awpy get maps``.
The heatmap helper handles the world->radar coordinate transform internally,
so we only feed it raw in-game (X, Y, Z) coordinates.
"""

import os
import uuid

import awpy.plot
import matplotlib

matplotlib.use("Agg")  # headless backend; we only save figures to disk
import matplotlib.pyplot as plt
from awpy import Demo
from flask import Flask, redirect, render_template, request, url_for
from werkzeug.utils import secure_filename

app = Flask(__name__)

# Configuration
UPLOAD_FOLDER = "static/uploads"
IMAGE_FOLDER = "static/images"
MAX_CONTENT_LENGTH = 500 * 1024 * 1024  # 500 MB upload cap (CS2 demos are large)
ALLOWED_EXTENSIONS = {"dem"}
HEATMAP_METHODS = {"hist", "hex", "kde"}
# awpy uses "ct" / "t" for the side column after parsing.
SIDES = {"t": "T side", "ct": "CT side"}

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["IMAGE_FOLDER"] = IMAGE_FOLDER
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(IMAGE_FOLDER, exist_ok=True)


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "POST":
        file = request.files.get("file")
        if file is None or file.filename == "":
            return render_template("index.html", error="Please choose a .dem file to upload.")
        if not allowed_file(file.filename):
            return render_template("index.html", error="Only .dem files are supported.")

        side = request.form.get("side", "t")
        if side not in SIDES:
            side = "t"
        method = request.form.get("method", "hist")
        if method not in HEATMAP_METHODS:
            method = "hist"

        filename = secure_filename(file.filename)
        unique_name = f"{uuid.uuid4().hex}_{filename}"
        demo_path = os.path.join(app.config["UPLOAD_FOLDER"], unique_name)
        try:
            file.save(demo_path)
            image_url, map_name = process_demo(demo_path, side=side, method=method)
            return render_template(
                "results.html",
                image_url=image_url,
                map_name=map_name,
                side_label=SIDES[side],
            )
        except FileNotFoundError as exc:
            # Most likely the radar images / map metadata are not downloaded yet.
            return render_template(
                "index.html",
                error=(
                    f"{exc} Run `awpy get maps` once to download the radar "
                    "images and map metadata, then try again."
                ),
            )
        except Exception as exc:  # noqa: BLE001 - surface any parsing error to the user
            return render_template("index.html", error=str(exc))
        finally:
            if os.path.exists(demo_path):
                os.remove(demo_path)

    return render_template("index.html")


def process_demo(demo_path, side="t", method="hist"):
    """Parse a demo and render a position heatmap for the given side.

    Returns a tuple of ``(image_url, map_name)``.
    """
    demo = Demo(path=demo_path)
    demo.parse()

    map_name = (demo.header or {}).get("map_name")
    if not map_name:
        raise ValueError("Could not determine the map name from the demo header.")

    ticks = demo.ticks
    if ticks is None or ticks.is_empty():
        raise ValueError("No tick data found in the demo.")

    # Keep alive players (health > 0) on the requested side.
    side_ticks = ticks.filter((ticks["side"] == side) & (ticks["health"] > 0))
    if side_ticks.is_empty():
        raise ValueError(f"No alive {SIDES[side]} positions found in the demo.")

    # awpy.plot.heatmap expects raw in-game coordinates as (x, y, z) tuples and
    # handles the radar transform itself.
    points = list(
        zip(
            side_ticks["X"].to_list(),
            side_ticks["Y"].to_list(),
            side_ticks["Z"].to_list(),
        )
    )

    fig, ax = awpy.plot.heatmap(map_name=map_name, points=points, method=method)
    ax.set_title(f"{SIDES[side]} positions on {map_name}")

    image_name = f"heatmap_{uuid.uuid4().hex}.png"
    image_path = os.path.join(app.config["IMAGE_FOLDER"], image_name)
    fig.savefig(image_path, bbox_inches="tight")
    plt.close(fig)

    return url_for("static", filename=f"images/{image_name}"), map_name


if __name__ == "__main__":
    debug_mode = os.getenv("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug_mode, host="127.0.0.1", port=int(os.getenv("PORT", "5000")))
