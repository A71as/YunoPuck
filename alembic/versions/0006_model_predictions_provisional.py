"""model_predictions.provisional: early picks, made days ahead and never graded

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-04 17:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('model_predictions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('provisional', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('model_predictions', schema=None) as batch_op:
        batch_op.drop_column('provisional')
