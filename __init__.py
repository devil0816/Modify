from flask import Flask
import os
from dotenv import load_dotenv
import spotipy
from spotipy.oauth2 import SpotifyOAuth
from models import db, ensure_user_schema
load_dotenv()

class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY', '5911')
    SPOTIFY_CLIENT_ID = os.getenv("SPOTIFY_CLIENT_ID")
    SPOTIFY_CLIENT_SECRET = os.getenv("SPOTIFY_CLIENT_SECRET")
    SPOTIFY_REFRESH_TOKEN = os.getenv("SPOTIFY_REFRESH_TOKEN")
    SQLALCHEMY_DATABASE_URI = 'sqlite:///mood.db'
    SQLALCHEMY_TRACK_MODIFICATIONS = False


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    db.init_app(app)

    with app.app_context():
        db.create_all()
        ensure_user_schema()

        # Set up Spotify OAuth with refresh support
        auth_manager = SpotifyOAuth(
            client_id=app.config["SPOTIFY_CLIENT_ID"],
            client_secret=app.config["SPOTIFY_CLIENT_SECRET"],
            redirect_uri="http://127.0.0.1:5000/callback",  # adjust if needed
            scope="user-read-playback-state,user-modify-playback-state"
        )

        # Manually inject refresh token if you already have one
        if app.config["SPOTIFY_REFRESH_TOKEN"]:
            try:
                auth_manager.refresh_access_token(app.config["SPOTIFY_REFRESH_TOKEN"])
            except Exception as e:
                print(f"Warning: Could not refresh Spotify token on startup: {e}")

        sp = spotipy.Spotify(auth_manager=auth_manager)

        # Attach Spotify client and auth manager to app context
        app.spotify = sp
        app.spotify_auth_manager = auth_manager

    return app
