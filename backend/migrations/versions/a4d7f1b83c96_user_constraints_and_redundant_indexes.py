"""user_constraints_and_redundant_indexes

Revision ID: a4d7f1b83c96
Revises: f3a8d5c61e20
Create Date: 2026-12-25 14:00:00.000000

- users.email is stored in lower case, which makes the unique index
  case-insensitive. Fails, changing nothing, if two accounts differ only in case.
- users.role only takes the three known roles.
- Drops the ix_<table>_id indexes: each duplicated its primary key.
"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'a4d7f1b83c96'
down_revision: Union[str, Sequence[str], None] = 'f3a8d5c61e20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = (
    'users', 'subjects', 'materials', 'quizzes', 'quiz_questions', 'quiz_attempts', 'flashcard_decks', 'flashcards',
)


def upgrade() -> None:
    """Upgrade schema."""
    op.execute('UPDATE users SET email = lower(email) WHERE email <> lower(email)')
    op.create_check_constraint('ck_users_email_lowercase', 'users', 'email = lower(email)')
    op.create_check_constraint('ck_users_role', 'users', "role IN ('student', 'teacher', 'admin')")
    for table in TABLES:
        op.drop_index(f'ix_{table}_id', table_name=table)


def downgrade() -> None:
    """Downgrade schema."""
    for table in TABLES:
        op.create_index(f'ix_{table}_id', table, ['id'], unique=False)
    op.drop_constraint('ck_users_role', 'users', type_='check')
    op.drop_constraint('ck_users_email_lowercase', 'users', type_='check')
