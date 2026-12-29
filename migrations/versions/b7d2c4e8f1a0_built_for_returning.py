"""Small versions, day size, return tracking, inbox fading and nudges

Revision ID: b7d2c4e8f1a0
Revises: 1d60a41dff74
Create Date: 2026-12-28 00:00:00.000000

habits.streak and habits.best_streak stay in the table so that the previous
release keeps working if this one is rolled back. Nothing reads them any more, so new rows need a default.
"""
from alembic import op
import sqlalchemy as sa


revision = 'b7d2c4e8f1a0'
down_revision = '1d60a41dff74'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('habits', sa.Column('tiny_version', sa.String(), nullable=True))
    op.add_column('habit_logs', sa.Column('is_tiny', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('brain_dumps', sa.Column('kept_at', sa.DateTime(), nullable=True))
    op.add_column('users', sa.Column('day_size', sa.String(length=10), server_default='full', nullable=False))
    op.add_column('users', sa.Column('day_size_on', sa.Date(), nullable=True))
    op.add_column('users', sa.Column('last_active_on', sa.Date(), nullable=True))
    op.add_column('users', sa.Column('away_since', sa.Date(), nullable=True))
    op.add_column('users', sa.Column('nudge_hour', sa.Integer(), nullable=True))
    op.add_column('users', sa.Column('nudges_unanswered', sa.Integer(), server_default='0', nullable=False))

    for column in ('streak', 'best_streak'):
        op.alter_column('habits', column, existing_type=sa.Integer(), server_default='0')

    # Without this, everyone's first visit after the release looks like their first visit ever.
    op.execute("""
        UPDATE users SET last_active_on = seen.last_day
        FROM (SELECT user_id, CAST(MAX(timestamp) AS DATE) AS last_day
              FROM user_activities GROUP BY user_id) AS seen
        WHERE seen.user_id = users.id
    """)


def downgrade():
    for column in ('streak', 'best_streak'):
        op.alter_column('habits', column, existing_type=sa.Integer(), server_default=None)
    for column in ('nudges_unanswered', 'nudge_hour', 'away_since', 'last_active_on', 'day_size_on', 'day_size'):
        op.drop_column('users', column)
    op.drop_column('brain_dumps', 'kept_at')
    op.drop_column('habit_logs', 'is_tiny')
    op.drop_column('habits', 'tiny_version')
