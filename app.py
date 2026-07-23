from flask import render_template, redirect, url_for, request, session, jsonify, flash
from werkzeug.security import generate_password_hash, check_password_hash
import requests
import json
from models import db, User
from __init__ import create_app
from face_detector import detect_face_and_emotion, extract_face_encoding, compare_face_encodings


app = create_app()

@app.route('/')
def index():
    return redirect(url_for('dashboard'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username')
        full_name = request.form.get('full_name')
        email = request.form.get('email')
        password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')

        if not username or not full_name or not email or not password:
            flash("All fields are required!", "error")
            return redirect(url_for('register'))

        if password != confirm_password:
            flash("Passwords do not match!", "error")
            return redirect(url_for('register'))

        existing_user = User.query.filter_by(username=username).first()
        if existing_user:
            flash("Username already exists!", "error")
            return redirect(url_for('register'))

        password_hash = generate_password_hash(password)
        new_user = User(username=username, full_name=full_name, email=email, password_hash=password_hash)

        db.session.add(new_user)
        db.session.commit()
        flash("Registration successful! Please log in.", "success")
        return redirect(url_for('login'))

    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')

        user = User.query.filter_by(username=username).first()
        if user and check_password_hash(user.password_hash, password):
            session['username'] = username
            flash(f"Welcome back, {user.full_name}!", "success")
            return redirect(url_for('dashboard'))
        else:
            flash("Invalid credentials!", "error")
            return redirect(url_for('login'))

    return render_template('login.html')

@app.route('/dashboard')
def dashboard():
    if 'username' not in session:
        return redirect(url_for('login'))
    username = session['username']
    return render_template('dashboard.html', username=username)

@app.route('/logout')
def logout():
    session.pop('username', None)
    return redirect(url_for('login'))

def get_access_token():
    try:
        token_info = app.spotify_auth_manager.get_cached_token()
        if token_info and not app.spotify_auth_manager.is_token_expired(token_info):
            return token_info["access_token"]
        elif token_info:
            token_info = app.spotify_auth_manager.refresh_access_token(token_info["refresh_token"])
            return token_info["access_token"]
    except Exception as e:
        app.logger.warning(f"Failed getting/refreshing token from cache: {e}")

    refresh_token = app.config.get("SPOTIFY_REFRESH_TOKEN")
    client_id = app.config.get("SPOTIFY_CLIENT_ID")
    client_secret = app.config.get("SPOTIFY_CLIENT_SECRET")
    
    if not refresh_token:
        raise Exception("No Spotify refresh token found. Please login via /spotify/login.")
        
    url = "https://accounts.spotify.com/api/token"
    payload = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": client_id,
        "client_secret": client_secret,
    }
    response = requests.post(url, data=payload)
    response.raise_for_status()
    return response.json()["access_token"]

@app.route('/callback')
def callback():
    code = request.args.get('code')
    if code:
        try:
            token_info = app.spotify_auth_manager.get_access_token(code)
            flash("Successfully connected to Spotify!", "success")
        except Exception as e:
            flash(f"Failed to authenticate with Spotify: {e}", "error")
    return redirect(url_for('dashboard'))

# --- Provide token to frontend ---
@app.route("/api/spotify-token")
def spotify_token():
    try:
        token = get_access_token()
        return jsonify({"access_token": token})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# --- Recommendation endpoint ---
MOOD_MAP = {
    "happy": "party",
    "energetic": "rock",
    "sad": "acoustic",
    "chill": "chill"
}

@app.route("/api/recommendation/<mood>")
def recommendation(mood):
    try:
        token = get_access_token()
    except Exception as e:
        return jsonify({"error": str(e)}), 401
        
    headers = {"Authorization": f"Bearer {token}"}
    query = MOOD_MAP.get(mood, "chill")
    resp = requests.get(
        "https://api.spotify.com/v1/search",
        headers=headers,
        params={"q": query, "type": "track", "limit": 1}
    )
    if resp.status_code != 200:
        return jsonify({"error": f"Spotify API error: {resp.text}"}), resp.status_code
        
    data = resp.json()
    if not data.get("tracks") or not data["tracks"].get("items"):
        return jsonify({"error": "No track found"}), 404
    track = data["tracks"]["items"][0]
    return jsonify({
        "spotify_track_id": track["id"],
        "title": track["name"],
        "artist": ", ".join([a["name"] for a in track["artists"]])
    })

# --- Mood Playlist Selection ---
@app.route('/mood-buttons')
def mood_buttons():
    if 'username' not in session:
        return redirect(url_for('login'))
    return render_template('mood_button.html')

@app.route('/playlist/<mood>')
def playlist(mood):
    if 'username' not in session:
        return redirect(url_for('login'))
    try:
        token = get_access_token()
        headers = {"Authorization": f"Bearer {token}"}
        query = MOOD_MAP.get(mood, mood)
        
        resp = requests.get(
            "https://api.spotify.com/v1/search",
            headers=headers,
            params={"q": query, "type": "playlist", "limit": 1}
        )
        if resp.status_code == 200:
            data = resp.json()
            if data.get("playlists") and data["playlists"].get("items") and len(data["playlists"]["items"]) > 0:
                playlist_item = data["playlists"]["items"][0]
                playlist_url = playlist_item["external_urls"]["spotify"]
                playlist_id = playlist_item["id"]
                return render_template('playlists.html', mood=mood, playlist_url=playlist_url, playlist_id=playlist_id)
        
        flash("Could not find a playlist for that mood.", "error")
        return render_template('playlists.html', mood=mood, playlist_url="#", playlist_id=None)
    except Exception as e:
        flash(f"Error fetching Spotify playlist: {str(e)}", "error")
        return render_template('playlists.html', mood=mood, playlist_url="#", playlist_id=None)

# --- Playback endpoint ---
@app.route("/api/play-track", methods=["POST"])
def play_track():
    try:
        token = get_access_token()
    except Exception as e:
        return jsonify({"error": str(e)}), 401
        
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    data = request.get_json()
    track_id = data.get("track_id")
    device_id = data.get("device_id")
    body = {"uris": [f"spotify:track:{track_id}"]}
    if device_id:
        body["device_id"] = device_id
    resp = requests.put("https://api.spotify.com/v1/me/player/play", headers=headers, json=body)
    if resp.status_code in (200, 204):
        return jsonify({"status": "playing"})
    return jsonify({"error": resp.text}), resp.status_code

# --- Face Recognition & Mood Detection Endpoints ---

@app.route("/api/detect-mood", methods=["POST"])
def detect_mood_route():
    data = request.get_json() or {}
    image_b64 = data.get("image")
    if not image_b64:
        return jsonify({"error": "No image data provided"}), 400

    analysis = detect_face_and_emotion(image_b64)
    mood = analysis.get("mood", "chill")
    
    # Automatically query recommended Spotify track for detected mood
    track_info = None
    try:
        token = get_access_token()
        headers = {"Authorization": f"Bearer {token}"}
        query = MOOD_MAP.get(mood, "chill")
        resp = requests.get(
            "https://api.spotify.com/v1/search",
            headers=headers,
            params={"q": query, "type": "track", "limit": 1}
        )
        if resp.status_code == 200:
            tr_data = resp.json()
            items = tr_data.get("tracks", {}).get("items", [])
            if items:
                t = items[0]
                album_images = t.get("album", {}).get("images", [])
                track_info = {
                    "spotify_track_id": t["id"],
                    "title": t["name"],
                    "artist": ", ".join([a["name"] for a in t["artists"]]),
                    "album_art": album_images[0]["url"] if album_images else None
                }
    except Exception as e:
        app.logger.warning(f"Could not fetch track recommendation for mood {mood}: {e}")

    return jsonify({
        "face_found": analysis.get("face_found", False),
        "mood": mood,
        "confidence": analysis.get("confidence", 0.0),
        "details": analysis.get("details", {}),
        "track": track_info,
        "message": analysis.get("message", "Mood scanned successfully")
    })

@app.route("/api/register-face", methods=["POST"])
def register_face():
    if 'username' not in session:
        return jsonify({"error": "Authentication required"}), 401
    
    data = request.get_json() or {}
    image_b64 = data.get("image")
    if not image_b64:
        return jsonify({"error": "No image provided"}), 400

    encoding = extract_face_encoding(image_b64)
    if not encoding:
        return jsonify({"error": "No face detected in camera image. Please center your face."}), 400

    user = User.query.filter_by(username=session['username']).first()
    if not user:
        return jsonify({"error": "User not found"}), 404

    user.face_encoding = json.dumps(encoding)
    db.session.commit()
    return jsonify({"success": True, "message": "Face registered successfully for Face ID login!"})

@app.route("/api/face-login", methods=["POST"])
def face_login():
    data = request.get_json() or {}
    image_b64 = data.get("image")
    if not image_b64:
        return jsonify({"error": "No camera image provided"}), 400

    encoding = extract_face_encoding(image_b64)
    if not encoding:
        return jsonify({"error": "No face detected in webcam view. Please face the camera."}), 400

    users = User.query.filter(User.face_encoding.isnot(None)).all()
    best_match_user = None
    best_score = 0.0

    for user in users:
        try:
            stored_enc = json.loads(user.face_encoding)
            is_match, score = compare_face_encodings(encoding, stored_enc, threshold=0.55)
            if is_match and score > best_score:
                best_score = score
                best_match_user = user
        except Exception:
            continue

    if best_match_user:
        session['username'] = best_match_user.username
        return jsonify({
            "success": True,
            "username": best_match_user.username,
            "full_name": best_match_user.full_name,
            "match_score": best_score
        })
    
    return jsonify({"error": "Face not recognized. Please sign in with password or register your face profile."}), 401

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)