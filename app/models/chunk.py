from ..extensions import db
from .types import EmbeddingType


class DocumentChunk(db.Model):
    __tablename__ = "document_chunks"

    id = db.Column(db.Integer, primary_key=True)
    document_id = db.Column(
        db.Integer, db.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Denormalised owner id so every retrieval query can be scoped to the user directly.
    owner_id = db.Column(db.Integer, nullable=False, index=True)
    chunk_index = db.Column(db.Integer, nullable=False, default=0)
    chunk_text = db.Column(db.Text, nullable=False)
    embedding = db.Column(EmbeddingType(), nullable=True)
    page_number = db.Column(db.Integer, nullable=True)
    # Free-form source metadata: sheet, slide, section, cell range, offsets, filename.
    chunk_metadata = db.Column("metadata", db.JSON, nullable=True)
    flagged_injection = db.Column(db.Boolean, nullable=False, default=False)

    document = db.relationship("Document", back_populates="chunks")
