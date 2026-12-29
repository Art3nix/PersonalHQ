"""Remember when today's question was answered or put away

Revision ID: c4e9a1d7b3f2
Revises: b7d2c4e8f1a0
Create Date: 2026-12-29 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = 'c4e9a1d7b3f2'
down_revision = 'b7d2c4e8f1a0'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('invite_closed_on', sa.Date(), nullable=True))


def downgrade():
    op.drop_column('users', 'invite_closed_on')
