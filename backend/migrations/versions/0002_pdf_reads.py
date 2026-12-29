"""pdf_reads: every PDF the reader reads, and the right answer once the work order is saved

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-29 12:09:17.743494
"""
from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('pdf_reads',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('org_id', sa.Integer(), nullable=False),
    sa.Column('token', sa.String(length=32), nullable=False),
    sa.Column('uploaded_by', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('filename', sa.String(length=120), nullable=False),
    sa.Column('outcome', sa.String(length=20), nullable=False),
    sa.Column('method', sa.String(length=20), nullable=False),
    sa.Column('source', sa.String(length=10), nullable=False),
    sa.Column('model', sa.String(length=60), nullable=False),
    sa.Column('page_text', sa.Text(), nullable=True),
    sa.Column('read_fields', sa.Text(), nullable=False),
    sa.Column('model_answer', sa.Text(), nullable=True),
    sa.Column('split', sa.String(length=5), nullable=False),
    sa.Column('work_order_id', sa.Integer(), nullable=True),
    sa.Column('final_fields', sa.Text(), nullable=True),
    sa.Column('changed', sa.String(length=120), nullable=False),
    sa.Column('confirmed_by', sa.Integer(), nullable=True),
    sa.Column('confirmed_at', sa.DateTime(), nullable=True),
    sa.Column('edited_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['confirmed_by'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['org_id'], ['organizations.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['uploaded_by'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['work_order_id'], ['work_orders.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('token')
    )
    with op.batch_alter_table('pdf_reads', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_pdf_reads_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_pdf_reads_work_order_id'), ['work_order_id'], unique=False)



def downgrade():
    with op.batch_alter_table('pdf_reads', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_pdf_reads_work_order_id'))
        batch_op.drop_index(batch_op.f('ix_pdf_reads_org_id'))

    op.drop_table('pdf_reads')
