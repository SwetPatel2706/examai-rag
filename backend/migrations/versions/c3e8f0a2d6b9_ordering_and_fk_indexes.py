"""ordering_and_fk_indexes

Revision ID: c3e8f0a2d6b9
Revises: a7c9e5b3d1f4
Create Date: 2026-12-24 12:00:00.000000

Adds:
- quiz_questions.position / flashcards.position — explicit order within a quiz
  or deck. Primary keys are random UUIDs and Postgres guarantees no row order,
  so rating a flashcard (an UPDATE) could move it within its deck. Existing
  rows are backfilled in their current physical order, which for rows never
  updated is their insertion order; seeded questions use their dataset index.
- Indexes on every foreign key that is filtered, joined, or cascaded on.
  Postgres does not index foreign keys by itself.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3e8f0a2d6b9'
down_revision: Union[str, Sequence[str], None] = 'a7c9e5b3d1f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# quiz_attempts.quiz_id is already the leading column of its unique constraint,
# and so is subject_id in both membership tables.
_FK_INDEXES = (
    ('materials', 'subject_id'),
    ('materials', 'teacher_id'),
    ('quizzes', 'subject_id'),
    ('quizzes', 'teacher_id'),
    ('quiz_questions', 'quiz_id'),
    ('quiz_attempts', 'student_id'),
    ('flashcard_decks', 'student_id'),
    ('flashcard_decks', 'subject_id'),
    ('flashcards', 'deck_id'),
    ('subject_teachers', 'teacher_id'),
    ('student_subjects', 'student_id'),
)


def upgrade() -> None:
    """Upgrade schema."""
    for table, parent in (('quiz_questions', 'quiz_id'), ('flashcards', 'deck_id')):
        op.add_column(table, sa.Column('position', sa.Integer(), server_default='0', nullable=False))
        op.execute(
            f"UPDATE {table} AS t SET position = ranked.rn FROM ("
            f"SELECT id, row_number() OVER (PARTITION BY {parent} ORDER BY ctid) - 1 AS rn FROM {table}"
            f") AS ranked WHERE ranked.id = t.id"
        )
    op.execute(
        "UPDATE quiz_questions SET position = substring(seed_key from '::q([0-9]+)$')::integer "
        "WHERE seed_key ~ '::q[0-9]+$'"
    )
    for table, column in _FK_INDEXES:
        op.create_index(op.f(f'ix_{table}_{column}'), table, [column], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    for table, column in reversed(_FK_INDEXES):
        op.drop_index(op.f(f'ix_{table}_{column}'), table_name=table)
    op.drop_column('flashcards', 'position')
    op.drop_column('quiz_questions', 'position')
