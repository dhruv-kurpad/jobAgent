"""resume_chunks.embedding: vector(512) -> vector(768)

Revision ID: 0003
Revises: 0002
Create Date: 2026-08-12

Switches the pinned embedding dimension from Voyage's voyage-3-lite (512) to
Ollama's nomic-embed-text (768) for local dev without API keys — see
specs/profile.md. Truncates resume_chunks first: no chunk has ever been
ingested against a working embedding backend, and a dimension change can't
be expressed as an in-place data conversion.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_DIM = 512
NEW_DIM = 768


def upgrade() -> None:
    op.drop_index("ix_resume_chunks_embedding_hnsw", table_name="resume_chunks")
    op.execute("TRUNCATE TABLE resume_chunks")
    op.alter_column(
        "resume_chunks", "embedding", type_=Vector(NEW_DIM), postgresql_using="embedding"
    )
    op.create_index(
        "ix_resume_chunks_embedding_hnsw",
        "resume_chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    op.drop_index("ix_resume_chunks_embedding_hnsw", table_name="resume_chunks")
    op.execute("TRUNCATE TABLE resume_chunks")
    op.alter_column(
        "resume_chunks", "embedding", type_=Vector(OLD_DIM), postgresql_using="embedding"
    )
    op.create_index(
        "ix_resume_chunks_embedding_hnsw",
        "resume_chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
