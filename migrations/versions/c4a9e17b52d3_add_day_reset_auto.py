"""Remember whether the user picked their reset hour

Revision ID: c4a9e17b52d3
Revises: b7d2c4e8f1a0
Create Date: 2026-12-29 21:10:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c4a9e17b52d3'
down_revision = 'b7d2c4e8f1a0'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('day_reset_auto', sa.Boolean(), server_default=sa.true(), nullable=False))


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('day_reset_auto')
