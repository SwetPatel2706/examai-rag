"""enable_row_level_security

Revision ID: d1a4c7e92b35
Revises: c3e8f0a2d6b9
Create Date: 2026-12-25 10:00:00.000000

Supabase exposes every table in the ``public`` schema through its REST API to
anyone holding the anon key, unless row level security is on. The app never
uses that API: it connects as the tables' owner, which RLS does not restrict.
So RLS is enabled with no policies, which denies the REST API everything.

Every new table must be added to a migration like this one;
tests/test_migrations.py fails otherwise.
"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'd1a4c7e92b35'
down_revision: Union[str, Sequence[str], None] = 'c3e8f0a2d6b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLES = (
    'users',
    'subjects',
    'subject_teachers',
    'student_subjects',
    'materials',
    'quizzes',
    'quiz_questions',
    'quiz_attempts',
    'flashcard_decks',
    'flashcards',
    'alembic_version',
)


def upgrade() -> None:
    """Upgrade schema."""
    for table in _TABLES:
        op.execute(f'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY')


def downgrade() -> None:
    """Downgrade schema."""
    for table in reversed(_TABLES):
        op.execute(f'ALTER TABLE {table} DISABLE ROW LEVEL SECURITY')
