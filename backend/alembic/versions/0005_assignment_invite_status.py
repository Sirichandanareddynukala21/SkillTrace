"""assignment invite status

Whether the invitation email for an assignment was sent. Existing assignments predate email: "none".

Revision ID: 0005
Revises: 0004
"""
from alembic import op
import sqlalchemy as sa


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('assignments', sa.Column('invite_status', sa.String(length=16), server_default='none', nullable=False))


def downgrade() -> None:
    op.drop_column('assignments', 'invite_status')
