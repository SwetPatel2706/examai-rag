"""material_processing_started_at

Revision ID: f3a8d5c61e20
Revises: e6b2f09d4c17
Create Date: 2026-12-25 13:30:00.000000

When the current ingestion run began, so that a run cut off by a server restart
can be recognised and retried.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f3a8d5c61e20'
down_revision: Union[str, Sequence[str], None] = 'e6b2f09d4c17'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('materials', sa.Column('processing_started_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('materials', 'processing_started_at')
