from flask import Flask, render_template, jsonify, request, send_from_directory
from threading import Thread
from werkzeug.exceptions import HTTPException
import math
import os
from dotenv import load_dotenv
from get_gas_prices import get_gas_prices
import places

load_dotenv()
app = Flask(__name__)
# Pick up edits to templates/index.html without restarting
app.config["TEMPLATES_AUTO_RELOAD"] = True

def firebase_config():
    # Login is optional: only turned on once the Firebase settings are in the environment
    if not os.getenv("FIREBASE_API_KEY"):
        return None
    project = os.getenv("FIREBASE_PROJECT_ID", "")
    return {
        "apiKey": os.getenv("FIREBASE_API_KEY"),
        "authDomain": os.getenv("FIREBASE_AUTH_DOMAIN", f"{project}.firebaseapp.com"),
        "projectId": project,
        "appId": os.getenv("FIREBASE_APP_ID", ""),
    }

@app.route('/')
def home():
    return render_template('index.html', firebase_config=firebase_config())

# The service worker has to be served from the root so it covers the whole app
@app.route('/sw.js')
def service_worker():
    rsp = send_from_directory(app.static_folder, 'sw.js', mimetype='application/javascript')
    rsp.headers['Cache-Control'] = 'no-cache'
    return rsp

@app.route('/manifest.webmanifest')
def manifest():
    return send_from_directory(app.static_folder, 'manifest.webmanifest', mimetype='application/manifest+json')

def error_reply(message, code, status, retry=False):
    return jsonify({"error": message, "code": code, "retry": retry}), status

@app.errorhandler(places.PlacesError)
def places_failed(e):
    return error_reply(str(e), e.code, e.status, e.retry)

@app.errorhandler(Exception)
def unexpected_error(e):
    # The app always expects JSON from /api, never an HTML error page
    if isinstance(e, HTTPException):
        return e
    app.logger.exception("Unexpected error")
    return error_reply("Something went wrong on our side. Please try again.", "server", 500, retry=True)

@app.route('/api/data')
def api_data():
    # State average (CollectAPI), kept for the original dashboard
    raw_text = get_gas_prices("New York")
    return jsonify({"text": raw_text})

@app.route('/api/nearby')
def api_nearby():
    # Station-by-station prices around the phone's location
    try:
        lat = float(request.args["lat"])
        lng = float(request.args["lng"])
    except (KeyError, ValueError):
        return error_reply("lat and lng are required", "bad_request", 400)
    if not (math.isfinite(lat) and math.isfinite(lng) and abs(lat) <= 90 and abs(lng) <= 180):
        return error_reply("That location isn't valid.", "bad_request", 400)
    return jsonify({"stations": places.stations_near(lat, lng)})

@app.route('/api/search')
def api_search():
    # Same thing but for a typed zip code / town
    query = request.args.get("q", "").strip()
    if not query or len(query) > 80:
        return error_reply("Type a zip code or town to search.", "bad_request", 400)
    stations, origin = places.stations_for_place(query)
    return jsonify({"stations": stations, "origin": origin})

def run():
    # Use PORT env var if available (Clouds usage), else 5000
    port = int(os.environ.get("PORT", 5000))
    # Host 0.0.0.0 is important for cloud access
    app.run(host='0.0.0.0', port=port)

def keep_alive():
    t = Thread(target=run)
    t.daemon = True
    t.start()

if __name__ == "__main__":
    # Run just the web app without the Discord bot
    run()
