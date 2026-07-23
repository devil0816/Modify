from flask import render_template, redirect, url_for, request, session, jsonify, flash
from werkzeug.security import generate_password_hash, check_password_hash
from flask_mail import Message
from itsdangerous import URLSafeTimedSerializer
import requests
import json
from models import db, User
from __init__ import create_app, mail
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

# --- Password Reset ---

def get_reset_token(email):
    s = URLSafeTimedSerializer(app.config['SECRET_KEY'])
    return s.dumps(email, salt='password-reset-salt')

def verify_reset_token(token, max_age=1800):
    s = URLSafeTimedSerializer(app.config['SECRET_KEY'])
    email = s.loads(token, salt='password-reset-salt', max_age=max_age)
    return email

@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        user = User.query.filter_by(email=email).first()
        # Always show success to prevent email enumeration
        if user:
            token = get_reset_token(user.email)
            reset_url = url_for('reset_password', token=token, _external=True)
            msg = Message(
                subject='MOODIFY - Password Reset Request',
                recipients=[user.email]
            )
            msg.html = render_template('email_reset.html', user=user, reset_url=reset_url)
            mail.send(msg)
        flash('If that email is registered, a reset link has been sent.', 'success')
        return redirect(url_for('login'))
    return render_template('forgot_password.html')

@app.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    email = verify_reset_token(token)
    if not email:
        flash('The reset link is invalid or has expired (30 min limit).', 'error')
        return redirect(url_for('forgot_password'))

    user = User.query.filter_by(email=email).first()
    if not user:
        flash('User not found.', 'error')
        return redirect(url_for('forgot_password'))

    if request.method == 'POST':
        password = request.form.get('password', '')
        confirm = request.form.get('confirm_password', '')
        if len(password) < 6:
            flash('Password must be at least 6 characters.', 'error')
            return render_template('reset_password.html', token=token)
        if password != confirm:
            flash('Passwords do not match.', 'error')
            return render_template('reset_password.html', token=token)
        user.password_hash = generate_password_hash(password)
        db.session.commit()
        flash('Password updated successfully! Please log in.', 'success')
        return redirect(url_for('login'))

    return render_template('reset_password.html', token=token)

def get_access_token():
    token_info = app.spotify_auth_manager.get_cached_token()
    if token_info and not app.spotify_auth_manager.is_token_expired(token_info):
        return token_info["access_token"]
    elif token_info:
        token_info = app.spotify_auth_manager.refresh_access_token(token_info["refresh_token"])
        return token_info["access_token"]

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

@app.route('/spotify/login')
def spotify_login():
    auth_url = app.spotify_auth_manager.get_authorize_url()
    return redirect(auth_url)

@app.route('/callback')
def callback():
    code = request.args.get('code')
    if code:
        token_info = app.spotify_auth_manager.get_access_token(code)
        flash("Successfully connected to Spotify!", "success")
    return redirect(url_for('dashboard'))

@app.route("/api/spotify-token")
def spotify_token():
    token = get_access_token()
    return jsonify({"access_token": token})

# --- Recommendation endpoint ---
MOOD_MAP = {
    "happy": "party",
    "energetic": "rock",
    "sad": "acoustic",
    "chill": "chill"
}

@app.route("/api/recommendation/<mood>")
def recommendation(mood):
    token = get_access_token()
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

def get_active_device_id(token):
    headers = {"Authorization": f"Bearer {token}"}
    resp = requests.get("https://api.spotify.com/v1/me/player/devices", headers=headers)
    if resp.status_code == 200:
        devices = resp.json().get("devices", [])
        for d in devices:
            if d.get("is_active"):
                return d.get("id")
        if devices:
            return devices[0].get("id")
    return None

# --- Playback endpoints ---
@app.route("/api/play-track", methods=["POST"])
def play_track():
    token = get_access_token()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    data = request.get_json() or {}
    track_id = data.get("track_id")
    device_id = data.get("device_id") or get_active_device_id(token)

    url = "https://api.spotify.com/v1/me/player/play"
    if device_id:
        url += f"?device_id={device_id}"

    body = {"uris": [f"spotify:track:{track_id}"]} if track_id else {}
    resp = requests.put(url, headers=headers, json=body)
    if resp.status_code in (200, 204):
        return jsonify({"status": "playing"})

    err_json = resp.json() if resp.headers.get("content-type") == "application/json" else {}
    if resp.status_code == 404 or (isinstance(err_json, dict) and err_json.get("error", {}).get("reason") == "NO_ACTIVE_DEVICE"):
        return jsonify({"error": "No active Spotify player found. Please open Spotify or load the Web Player."}), 404
    return jsonify({"error": resp.text}), resp.status_code

@app.route("/api/play-playlist", methods=["POST"])
def play_playlist():
    token = get_access_token()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    data = request.get_json() or {}
    playlist_id = data.get("playlist_id")
    device_id = data.get("device_id") or get_active_device_id(token)

    url = "https://api.spotify.com/v1/me/player/play"
    if device_id:
        url += f"?device_id={device_id}"

    body = {"context_uri": f"spotify:playlist:{playlist_id}"}
    resp = requests.put(url, headers=headers, json=body)
    if resp.status_code in (200, 204):
        return jsonify({"status": "playing"})

    err_json = resp.json() if resp.headers.get("content-type") == "application/json" else {}
    if resp.status_code == 404 or (isinstance(err_json, dict) and err_json.get("error", {}).get("reason") == "NO_ACTIVE_DEVICE"):
        return jsonify({"error": "No active Spotify player found. Please open Spotify (Web or Desktop) on your device to start playback."}), 404
    return jsonify({"error": resp.text}), resp.status_code

@app.route("/api/player/seek", methods=["POST"])
def player_seek():
    token = get_access_token()
    headers = {"Authorization": f"Bearer {token}"}
    data = request.get_json() or {}
    position_ms = data.get("position_ms", 0)
    device_id = data.get("device_id") or get_active_device_id(token)

    url = f"https://api.spotify.com/v1/me/player/seek?position_ms={position_ms}"
    if device_id:
        url += f"&device_id={device_id}"

    resp = requests.put(url, headers=headers)
    if resp.status_code in (200, 204):
        return jsonify({"status": "success"})
    return jsonify({"error": resp.text}), resp.status_code

@app.route("/api/player/<action>", methods=["POST"])
def player_action(action):
    token = get_access_token()
    headers = {"Authorization": f"Bearer {token}"}
    data = request.get_json() or {}
    device_id = data.get("device_id")

    endpoints = {
        "pause": ("PUT", "https://api.spotify.com/v1/me/player/pause"),
        "play": ("PUT", "https://api.spotify.com/v1/me/player/play"),
        "next": ("POST", "https://api.spotify.com/v1/me/player/next"),
        "previous": ("POST", "https://api.spotify.com/v1/me/player/previous")
    }
    if action not in endpoints:
        return jsonify({"error": "Invalid action"}), 400

    method, url = endpoints[action]
    if device_id:
        url += f"?device_id={device_id}"

    if method == "PUT":
        resp = requests.put(url, headers=headers)
    else:
        resp = requests.post(url, headers=headers)

    if resp.status_code in (200, 204):
        return jsonify({"status": "success"})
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
        stored_enc = json.loads(user.face_encoding)
        is_match, score = compare_face_encodings(encoding, stored_enc, threshold=0.55)
        if is_match and score > best_score:
            best_score = score
            best_match_user = user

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