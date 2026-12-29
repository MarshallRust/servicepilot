"""appointment_time: a time of day on appointments (HH:MM, or blank for any time that day)

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-29 12:40:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    # server_default fills in the work orders that are already there with no time
    with op.batch_alter_table('work_orders', schema=None) as batch_op:
        batch_op.add_column(sa.Column('appointment_time', sa.String(length=5), nullable=False, server_default=''))


def downgrade():
    with op.batch_alter_table('work_orders', schema=None) as batch_op:
        batch_op.drop_column('appointment_time')
