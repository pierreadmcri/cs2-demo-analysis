# Complete code for a Flask web app to analyze CS2 demo files.
# This app allows uploading .dem files, parses them using awpy, analyzes player positions,
# generates a heatmap overlay on a map image (using awpy's visualization tools),
# and displays the results.

# First, install required packages:
# pip install flask awpy pandas numpy matplotlib scipy Pillow

# Project structure:
# - app.py (this file)
# - templates/
#   - index.html
#   - results.html
# - static/
#   - uploads/ (create this folder for demo files)
#   - images/ (create this folder for generated images)
# - maps/ (create this folder and add map images; download radar images from resources like https://github.com/pnxenopoulos/awpy/tree/main/awpy/data/map)

# Note: awpy includes map metadata for coordinate scaling. For map backgrounds,
# you need to place PNG radar images in a 'maps' folder. Example: de_dust2.png
# Download from awpy repo or create them. If missing, the plot will still work but without background.

import os
import uuid
from flask import Flask, request, render_template, redirect, url_for
import awpy
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from awpy.visualization.plot import plot_map, position_transform  # For map overlays
from werkzeug.utils import secure_filename

app = Flask(__name__)

# Configure folders
UPLOAD_FOLDER = 'static/uploads'
IMAGE_FOLDER = 'static/images'
MAP_FOLDER = 'maps'  # Place map PNGs here, e.g., de_dust2.png
MAX_CONTENT_LENGTH = 50 * 1024 * 1024  # 50 MB upload cap to avoid runaway parsing
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['IMAGE_FOLDER'] = IMAGE_FOLDER
app.config['MAP_FOLDER'] = MAP_FOLDER
app.config['MAX_CONTENT_LENGTH'] = MAX_CONTENT_LENGTH
ALLOWED_EXTENSIONS = {'dem'}

# Ensure folders exist
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(IMAGE_FOLDER, exist_ok=True)
os.makedirs(MAP_FOLDER, exist_ok=True)

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

@app.route('/', methods=['GET', 'POST'])
def index():
    if request.method == 'POST':
        if 'file' not in request.files:
            return redirect(request.url)
        file = request.files['file']
        if file.filename == '':
            return redirect(request.url)
        if file and allowed_file(file.filename):
            filename = secure_filename(file.filename)
            unique_name = f"{uuid.uuid4().hex}_{filename}"
            demo_path = os.path.join(app.config['UPLOAD_FOLDER'], unique_name)
            try:
                file.save(demo_path)
                # Parse and analyze
                image_url = process_demo(demo_path)
                return render_template('results.html', image_url=image_url)
            except Exception as e:
                return render_template('index.html', error=str(e))
            finally:
                if os.path.exists(demo_path):
                    os.remove(demo_path)
    return render_template('index.html')

def process_demo(demo_path):
    parser = awpy.DemoParser(demofile=demo_path, parse_rate=128)
    data = parser.parse()
    if not data:
        raise ValueError("Demo parsing returned no data.")
    
    map_name = data.get("mapName")
    if not map_name:
        raise ValueError("Map name missing in demo data.")

    frames = data.get("frames")
    if not frames:
        raise ValueError("No frame data found in demo.")

    frames_df = pd.DataFrame(frames)
    if "players" not in frames_df or "tick" not in frames_df:
        raise ValueError("Expected player frames are missing.")

    frames_df = frames_df.explode("players")
    frames_df = frames_df[frames_df["players"].notna()]
    if frames_df.empty:
        raise ValueError("No player data available after parsing.")

    positions_df = pd.json_normalize(frames_df["players"])
    required_cols = {"steamid", "x", "y", "z", "team_num", "is_alive"}
    missing_cols = required_cols - set(positions_df.columns)
    if missing_cols:
        raise ValueError(f"Player data missing fields: {', '.join(sorted(missing_cols))}")

    positions_df["tick"] = frames_df["tick"].values
    positions_df = positions_df[["tick", "steamid", "x", "y", "z", "team_num", "is_alive"]]
    t_side_positions = positions_df[(positions_df["team_num"] == 2) & positions_df["is_alive"]]  # T-side
    if t_side_positions.empty:
        raise ValueError("No alive T-side positions found in the demo.")
    
    # Transform positions to map coordinates (awpy helper)
    t_side_positions['x_trans'] = t_side_positions.apply(lambda row: position_transform(map_name, row['x'], 'x'), axis=1)
    t_side_positions['y_trans'] = t_side_positions.apply(lambda row: position_transform(map_name, row['y'], 'y'), axis=1)
    t_side_positions = t_side_positions.dropna(subset=['x_trans', 'y_trans'])
    if t_side_positions.empty:
        raise ValueError("No valid transformed positions available for plotting.")
    
    # Generate heatmap
    fig, ax = plt.subplots(figsize=(10, 10))
    try:
        plot_map(map_name=map_name, map_path=app.config['MAP_FOLDER'], ax=ax)  # Draws map background if PNG exists
    except (FileNotFoundError, OSError):
        # Proceed without a background if the map image is missing
        pass
    
    # Plot positions as scatter or heatmap
    ax.scatter(t_side_positions['x_trans'], t_side_positions['y_trans'], alpha=0.1, c='red', s=5)
    
    # For heatmap density (optional, using hist2d)
    x = t_side_positions['x_trans']
    y = t_side_positions['y_trans']
    heatmap, xedges, yedges = np.histogram2d(x, y, bins=50)
    ax.imshow(heatmap.T, extent=[xedges[0], xedges[-1], yedges[0], yedges[-1]], origin='lower', cmap='hot', alpha=0.5)
    
    ax.set_title(f"Heatmap of T-Side Positions on {map_name}")
    
    # Save image
    image_name = f"heatmap_{uuid.uuid4().hex}.png"
    image_path = os.path.join(app.config['IMAGE_FOLDER'], image_name)
    plt.savefig(image_path)
    plt.close()
    
    return url_for('static', filename=f'images/{image_name}')

if __name__ == '__main__':
    debug_mode = os.getenv("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug_mode)
