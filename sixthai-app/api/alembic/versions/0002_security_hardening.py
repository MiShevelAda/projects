"""security hardening: token_version, blind ratings, append-only call creations

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-27 23:00:00
"""
import sqlalchemy as sa

from alembic import op

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('token_version', sa.Integer(), server_default='0',
                                      nullable=False))
    with op.batch_alter_table('feedback', schema=None) as batch_op:
        batch_op.add_column(sa.Column('blind', sa.Boolean(), server_default=sa.true(),
                                      nullable=False))
    op.create_table('call_creations',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('user_id', sa.String(length=32), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('call_creations', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_call_creations_created_at'), ['created_at'],
                              unique=False)
        batch_op.create_index(batch_op.f('ix_call_creations_user_id'), ['user_id'],
                              unique=False)
    # Existing calls count towards today's limit too.
    op.execute("INSERT INTO call_creations (user_id, created_at) "
               "SELECT user_id, created_at FROM calls")


def downgrade() -> None:
    with op.batch_alter_table('call_creations', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_call_creations_user_id'))
        batch_op.drop_index(batch_op.f('ix_call_creations_created_at'))
    op.drop_table('call_creations')
    with op.batch_alter_table('feedback', schema=None) as batch_op:
        batch_op.drop_column('blind')
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('token_version')
