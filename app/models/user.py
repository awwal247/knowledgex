import uuid
from datetime import datetime, timezone

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from ..extensions import db, login_manager


def utcnow():
    return datetime.now(timezone.utc)


def new_public_id() -> str:
    return uuid.uuid4().hex


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(32), unique=True, nullable=False, default=new_public_id)
    username = db.Column(db.String(64), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    theme = db.Column(db.String(10), nullable=False, default="light")
    deletion_requested_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    documents = db.relationship("Document", back_populates="owner", lazy="dynamic")
    conversations = db.relationship("Conversation", back_populates="owner", lazy="dynamic")
    consents = db.relationship("ConsentRecord", back_populates="user", lazy="dynamic")

    @staticmethod
    def normalize_email(email: str) -> str:
        return (email or "").strip().lower()

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password, method="scrypt")

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def get_id(self) -> str:
        # Include a hash fragment so changing the password invalidates old sessions.
        return f"{self.id}:{self.password_hash[-12:]}"


@login_manager.user_loader
def load_user(user_id: str):
    try:
        raw_id, fragment = user_id.split(":", 1)
        user = db.session.get(User, int(raw_id))
    except (ValueError, AttributeError):
        return None
    if user is None or user.password_hash[-12:] != fragment:
        return None
    if user.deletion_requested_at is not None:
        return None
    return user
