from ..extensions import db
from .user import utcnow


class ConsentRecord(db.Model):
    __tablename__ = "consent_records"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    privacy_version = db.Column(db.String(40), nullable=False)
    terms_version = db.Column(db.String(40), nullable=False)
    accepted_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    user = db.relationship("User", back_populates="consents")
