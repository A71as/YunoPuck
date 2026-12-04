"""trade block served tables

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-04 12:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('trade_block_players',
    sa.Column('player_id', sa.Integer(), nullable=False),
    sa.Column('season', sa.Integer(), nullable=True),
    sa.Column('player_name', sa.String(length=100), nullable=False),
    sa.Column('team', sa.String(length=3), nullable=False),
    sa.Column('contract_team', sa.String(length=3), nullable=True),
    sa.Column('position', sa.String(length=2), nullable=True),
    sa.Column('position_group', sa.String(length=1), nullable=False),
    sa.Column('headshot_url', sa.String(length=300), nullable=True),
    sa.Column('birth_date', sa.String(length=10), nullable=True),
    sa.Column('games_played', sa.Integer(), nullable=True),
    sa.Column('toi_minutes', sa.Float(), nullable=True),
    sa.Column('goals', sa.Float(), nullable=True),
    sa.Column('assists', sa.Float(), nullable=True),
    sa.Column('points', sa.Float(), nullable=True),
    sa.Column('xg_diff_per60', sa.Float(), nullable=True),
    sa.Column('game_score', sa.Float(), nullable=True),
    sa.Column('game_score_per_game', sa.Float(), nullable=True),
    sa.Column('save_pct', sa.Float(), nullable=True),
    sa.Column('gsax', sa.Float(), nullable=True),
    sa.Column('gsax_per60', sa.Float(), nullable=True),
    sa.Column('cap_hit', sa.Float(), nullable=True),
    sa.Column('contract_end_season', sa.Integer(), nullable=True),
    sa.Column('expiry_status', sa.String(length=3), nullable=True),
    sa.PrimaryKeyConstraint('player_id')
    )
    op.create_index(op.f('ix_trade_block_players_team'), 'trade_block_players', ['team'], unique=False)
    op.create_table('trade_block_lines',
    sa.Column('team', sa.String(length=3), nullable=False),
    sa.Column('line_type', sa.String(length=10), nullable=False),
    sa.Column('line_rank', sa.Integer(), nullable=False),
    sa.Column('player_ids', sa.Text(), nullable=False),
    sa.Column('player_names', sa.Text(), nullable=False),
    sa.Column('toi_minutes', sa.Float(), nullable=True),
    sa.Column('games_played', sa.Integer(), nullable=True),
    sa.PrimaryKeyConstraint('team', 'line_type', 'line_rank')
    )
    op.create_table('trade_block_caps',
    sa.Column('season', sa.Integer(), nullable=False),
    sa.Column('cap_ceiling', sa.Float(), nullable=False),
    sa.PrimaryKeyConstraint('season')
    )
    op.create_table('trade_block_meta',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('season', sa.Integer(), nullable=True),
    sa.Column('contracts_loaded', sa.Integer(), nullable=False),
    sa.Column('exported_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )


def downgrade() -> None:
    op.drop_table('trade_block_meta')
    op.drop_table('trade_block_caps')
    op.drop_table('trade_block_lines')
    op.drop_index(op.f('ix_trade_block_players_team'), table_name='trade_block_players')
    op.drop_table('trade_block_players')
