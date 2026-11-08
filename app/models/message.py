from ..extensions import db
from .user import utcnow


class Message(db.Model):
    """Only completed messages are stored. Partial or failed streams are never
    persisted as assistant messages."""

    __tablename__ = "messages"

    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(
        db.Integer, db.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role = db.Column(db.String(12), nullable=False)  # user | assistant
    content = db.Column(db.Text, nullable=False)
    # Document citations and, separately, external (Exa) sources.
    citations = db.Column(db.JSON, nullable=True)
    external_sources = db.Column(db.JSON, nullable=True)
    model_id = db.Column(db.String(120), nullable=True)
    prompt_tokens = db.Column(db.Integer, nullable=True)
    completion_tokens = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    conversation = db.relationship("Conversation", back_populates="messages")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "role": self.role,
            "content": self.content,
            "citations": self.citations or [],
            "external_sources": self.external_sources or [],
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
