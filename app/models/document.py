from ..extensions import db
from .user import new_public_id, utcnow

PROCESSING_STATUSES = (
    "queued",
    "verifying",
    "verified",
    "processing",
    "indexed",
    "failed",
    "rejected",
)


class Document(db.Model):
    __tablename__ = "documents"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(32), unique=True, nullable=False, default=new_public_id, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    filename = db.Column(db.String(255), nullable=False)
    file_type = db.Column(db.String(16), nullable=False)
    detected_mime = db.Column(db.String(128), nullable=True)
    storage_path = db.Column(db.String(512), nullable=True)
    file_size = db.Column(db.Integer, nullable=False, default=0)
    checksum_sha256 = db.Column(db.String(64), nullable=True)
    processing_status = db.Column(db.String(16), nullable=False, default="queued", index=True)
    status_detail = db.Column(db.String(255), nullable=True)
    verification_report = db.Column(db.JSON, nullable=True)
    is_favorite = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    indexed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    owner = db.relationship("User", back_populates="documents")
    chunks = db.relationship(
        "DocumentChunk", back_populates="document", cascade="all, delete-orphan", lazy="dynamic"
    )
    versions = db.relationship(
        "DocumentVersion",
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="DocumentVersion.version_number",
        lazy="dynamic",
    )

    __table_args__ = (db.Index("ix_documents_owner_status", "user_id", "processing_status"),)

    def to_dict(self) -> dict:
        """Minimal, owner-safe representation. Never exposes storage paths."""
        return {
            "id": self.public_id,
            "filename": self.filename,
            "file_type": self.file_type,
            "file_size": self.file_size,
            "status": self.processing_status,
            "status_detail": self.status_detail,
            "is_favorite": self.is_favorite,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "indexed_at": self.indexed_at.isoformat() if self.indexed_at else None,
        }
