from ..extensions import db
from .user import new_public_id, utcnow

VERSION_STATES = ("candidate", "accepted", "rejected")


class DocumentVersion(db.Model):
    """A saved copy of a document. Version 0 is never created: the original file
    stays on Document.storage_path and is never overwritten. Every edit becomes a
    new row here, first as a 'candidate' and then 'accepted' or 'rejected'."""

    __tablename__ = "document_versions"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(32), unique=True, nullable=False, default=new_public_id)
    document_id = db.Column(
        db.Integer, db.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    owner_id = db.Column(db.Integer, nullable=False, index=True)
    storage_path = db.Column(db.String(512), nullable=False)
    version_number = db.Column(db.Integer, nullable=False)
    change_description = db.Column(db.String(500), nullable=True)
    state = db.Column(db.String(12), nullable=False, default="candidate")
    edit_plan = db.Column(db.JSON, nullable=True)
    diff_preview = db.Column(db.JSON, nullable=True)
    file_size = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    document = db.relationship("Document", back_populates="versions")

    __table_args__ = (
        db.UniqueConstraint("document_id", "version_number", name="uq_document_version_number"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.public_id,
            "version_number": self.version_number,
            "change_description": self.change_description,
            "state": self.state,
            "file_size": self.file_size,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
