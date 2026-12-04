"""team season stats served table

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-04 15:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('team_season_stats',
    sa.Column('team', sa.String(length=3), nullable=False),
    sa.Column('season', sa.Integer(), nullable=True),
    sa.Column('games_played', sa.Integer(), nullable=True),
    sa.Column('wins', sa.Integer(), nullable=True),
    sa.Column('losses', sa.Integer(), nullable=True),
    sa.Column('ot_losses', sa.Integer(), nullable=True),
    sa.Column('points', sa.Integer(), nullable=True),
    sa.Column('goals_for', sa.Integer(), nullable=True),
    sa.Column('goals_against', sa.Integer(), nullable=True),
    sa.Column('goals_for_per_game', sa.Float(), nullable=True),
    sa.Column('goals_against_per_game', sa.Float(), nullable=True),
    sa.Column('xgf_pct_5v5', sa.Float(), nullable=True),
    sa.Column('cf_pct_5v5', sa.Float(), nullable=True),
    sa.Column('power_play_pct', sa.Float(), nullable=True),
    sa.Column('penalty_kill_pct', sa.Float(), nullable=True),
    sa.Column('exported_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('team')
    )


def downgrade() -> None:
    op.drop_table('team_season_stats')
