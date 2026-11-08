from ..extensions import db
from .user import utcnow


class AuditEvent(db.Model):
    """Security/deletion audit trail.

    Stores event metadata only: never passwords, tokens, API keys or document
    contents. user_id is intentionally not a foreign key so deletion/security
    records can outlive the account where retention rules require it.
    """

    __tablename__ = "audit_events"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, nullable=True, index=True)
    event_type = db.Column(db.String(64), nullable=False, index=True)
    resource_type = db.Column(db.String(32), nullable=True)
    resource_id = db.Column(db.String(64), nullable=True)
    ip_address = db.Column(db.String(64), nullable=True)
    detail = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)
