from ..extensions import db
from .user import new_public_id, utcnow

# Documents a conversation is grounded in (many-to-many).
conversation_documents = db.Table(
    "conversation_documents",
    db.Column(
        "conversation_id",
        db.Integer,
        db.ForeignKey("conversations.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    db.Column(
        "document_id",
        db.Integer,
        db.ForeignKey("documents.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class Conversation(db.Model):
    __tablename__ = "conversations"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(32), unique=True, nullable=False, default=new_public_id, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title = db.Column(db.String(200), nullable=False, default="New conversation")
    model_id = db.Column(db.String(120), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    owner = db.relationship("User", back_populates="conversations")
    documents = db.relationship("Document", secondary=conversation_documents, lazy="selectin")
    messages = db.relationship(
        "Message",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="Message.id",
        lazy="dynamic",
    )

    __table_args__ = (db.Index("ix_conversations_owner_date", "user_id", "created_at"),)

    def to_dict(self) -> dict:
        return {
            "id": self.public_id,
            "title": self.title,
            "model_id": self.model_id,
            "document_ids": [d.public_id for d in self.documents],
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
