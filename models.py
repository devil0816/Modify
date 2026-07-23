from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect, text

db = SQLAlchemy()




class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    face_encoding = db.Column(db.Text, nullable=True)

    def __init__(self, username=None, full_name=None, email=None, password_hash=None, face_encoding=None, **kwargs):
        super().__init__(**kwargs)
        if username is not None:
            self.username = username
        if full_name is not None:
            self.full_name = full_name
        if email is not None:
            self.email = email
        if password_hash is not None:
            self.password_hash = password_hash
        if face_encoding is not None:
            self.face_encoding = face_encoding


def ensure_user_schema():
    inspector = inspect(db.engine)
    tables = inspector.get_table_names()
    if 'user' in tables:
        columns = [column['name'] for column in inspector.get_columns('user')]
        with db.engine.begin() as connection:
            if 'password_hash' not in columns or 'email' not in columns:
                connection.execute(text("DROP TABLE user"))
                db.create_all()
            elif 'face_encoding' not in columns:
                connection.execute(text("ALTER TABLE user ADD COLUMN face_encoding TEXT"))


