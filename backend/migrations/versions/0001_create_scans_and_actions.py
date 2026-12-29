"""create scans and actions

Revision ID: 0001
Create Date: 2026-12-29 14:49:15.045937

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '0001'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('scans',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('score', sa.Integer(), nullable=False),
        sa.Column('classification', sa.String(), nullable=False),
        sa.Column('summary', sa.Text(), nullable=False),
        sa.Column('engine_version', sa.String(), nullable=False),
        sa.Column('duration_ms', sa.Integer(), nullable=False),
        sa.Column('findings', postgresql.JSONB(), nullable=False),
        sa.Column('limitations', postgresql.JSONB(), nullable=False),
        sa.CheckConstraint("classification IN ('Low','Medium','High','Critical')", name='valid_band'),
        sa.CheckConstraint('duration_ms >= 0', name='valid_duration'),
        sa.CheckConstraint('score BETWEEN 0 AND 100', name='valid_score'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_scans_band_time', 'scans', ['classification', 'created_at', 'id'], unique=False)
    op.create_index('ix_scans_time', 'scans', ['created_at', 'id'], unique=False)
    op.create_table('actions',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('scan_id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('event', sa.String(), nullable=False),
        sa.Column('request_id', sa.Uuid(), nullable=False),
        sa.CheckConstraint("event IN ('scan_created','report_viewed')", name='valid_event'),
        sa.ForeignKeyConstraint(['scan_id'], ['scans.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_actions_scan_id'), 'actions', ['scan_id'], unique=False)
    op.create_index('ix_actions_time', 'actions', ['created_at', 'id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_actions_time', table_name='actions')
    op.drop_index(op.f('ix_actions_scan_id'), table_name='actions')
    op.drop_table('actions')
    op.drop_index('ix_scans_time', table_name='scans')
    op.drop_index('ix_scans_band_time', table_name='scans')
    op.drop_table('scans')
