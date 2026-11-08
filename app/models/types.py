"""Custom column types."""
import json

from sqlalchemy.types import Text, TypeDecorator

try:  # pgvector is only required in production
    from pgvector.sqlalchemy import Vector
except Exception:  # pragma: no cover - optional dependency
    Vector = None

EMBEDDING_DIM = 384


class EmbeddingType(TypeDecorator):
    """Stores embeddings as pgvector on PostgreSQL and as JSON text on SQLite."""

    impl = Text
    cache_ok = True

    def __init__(self, dim: int = EMBEDDING_DIM):
        super().__init__()
        self.dim = dim

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql" and Vector is not None:
            return dialect.type_descriptor(Vector(self.dim))
        return dialect.type_descriptor(Text())

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        values = [float(x) for x in value]
        if dialect.name == "postgresql" and Vector is not None:
            return values
        return json.dumps(values)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, str):
            return json.loads(value)
        return [float(x) for x in value]
