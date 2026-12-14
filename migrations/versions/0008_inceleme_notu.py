"""inceleme_notu: `yil-tamamla` komutunun panelde incelenmek üzere bıraktığı çelişki notu

Revision ID: 0008_inceleme_notu
Revises: 0007_webhook_davet
"""
from alembic import op
import sqlalchemy as sa


revision = '0008_inceleme_notu'
down_revision = '0007_webhook_davet'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('sehitler') as batch_op:
        batch_op.add_column(sa.Column('inceleme_notu', sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('sehitler') as batch_op:
        batch_op.drop_column('inceleme_notu')
