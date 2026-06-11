"""Flask web app to analyze Counter-Strike 2 demo (.dem) files.

Upload a .dem file and get a full match report: team scores, a per-player
scoreboard (K/D/A, ADR, KAST%, HS%, HLTV-style rating), a round-by-round
timeline, and position heatmaps for both sides overlaid on the map radar.

Quick start:
    pip install -r requirements.txt
    awpy get maps          # downloads radar images + map metadata (one time)
    python app.py
"""

import os
import uuid

from flask import Flask, render_template, request, url_for
from werkzeug.utils import secure_filename

from analysis import analyze_demo

app = Flask(__name__)

# Configuration
UPLOAD_FOLDER = "static/uploads"
IMAGE_FOLDER = "static/images"
MAX_CONTENT_LENGTH = 1024 * 1024 * 1024  # 1 GB upload cap (full CS2 matches can exceed 500 MB)
ALLOWED_EXTENSIONS = {"dem"}
HEATMAP_METHODS = {"hist", "hex", "kde"}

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

        method = request.form.get("method", "hist")
        if method not in HEATMAP_METHODS:
            method = "hist"

        filename = secure_filename(file.filename)
        unique_name = f"{uuid.uuid4().hex}_{filename}"
        demo_path = os.path.join(app.config["UPLOAD_FOLDER"], unique_name)
        try:
            file.save(demo_path)
            report = analyze_demo(demo_path, app.config["IMAGE_FOLDER"], method=method)
            for heatmap in report["heatmaps"]:
                heatmap["url"] = url_for("static", filename=f"images/{heatmap['file']}")
            return render_template("results.html", report=report)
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


if __name__ == "__main__":
    debug_mode = os.getenv("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug_mode, host="127.0.0.1", port=int(os.getenv("PORT", "5000")))
