"""quiz_sessions_and_teacher_restrict

Revision ID: e6b2f09d4c17
Revises: d1a4c7e92b35
Create Date: 2026-12-25 11:00:00.000000

- quiz_sessions: when each student opened a quiz, with their saved answers.
- materials.teacher_id / quizzes.teacher_id: ON DELETE RESTRICT instead of
  CASCADE, which used to erase students' attempts along with the teacher.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e6b2f09d4c17'
down_revision: Union[str, Sequence[str], None] = 'd1a4c7e92b35'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _set_teacher_ondelete(action: str) -> None:
    for table in ('materials', 'quizzes'):
        name = f'{table}_teacher_id_fkey'
        op.drop_constraint(name, table, type_='foreignkey')
        op.create_foreign_key(name, table, 'users', ['teacher_id'], ['id'], ondelete=action)


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'quiz_sessions',
        sa.Column('quiz_id', sa.UUID(), nullable=False),
        sa.Column('student_id', sa.UUID(), nullable=False),
        sa.Column('answers', sa.JSON(), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['quiz_id'], ['quizzes.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['student_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('quiz_id', 'student_id'),
    )
    op.create_index(op.f('ix_quiz_sessions_student_id'), 'quiz_sessions', ['student_id'], unique=False)
    op.execute('ALTER TABLE quiz_sessions ENABLE ROW LEVEL SECURITY')
    _set_teacher_ondelete('RESTRICT')


def downgrade() -> None:
    """Downgrade schema."""
    _set_teacher_ondelete('CASCADE')
    op.drop_index(op.f('ix_quiz_sessions_student_id'), table_name='quiz_sessions')
    op.drop_table('quiz_sessions')
