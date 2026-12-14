"""olaylar: panel ve sitedeki işlemlerin kaydı (panelde "Loglar" sekmesi)

Revision ID: 0009_olaylar
Revises: 0008_inceleme_notu
"""
from alembic import op
import sqlalchemy as sa


revision = '0009_olaylar'
down_revision = '0008_inceleme_notu'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'olaylar',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('zaman', sa.DateTime(timezone=True), nullable=False),
        sa.Column('kaynak', sa.String(length=20), nullable=False),
        sa.Column('kullanici', sa.String(length=100), nullable=True),
        sa.Column('tur', sa.String(length=50), nullable=False),
        sa.Column('baslik', sa.String(length=300), nullable=False),
        sa.Column('ayrinti', sa.Text(), nullable=True),
        sa.Column('hedef', sa.String(length=300), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_olaylar_zaman', 'olaylar', ['zaman'])
    op.create_index('ix_olaylar_tur', 'olaylar', ['tur'])


def downgrade() -> None:
    op.drop_index('ix_olaylar_tur', table_name='olaylar')
    op.drop_index('ix_olaylar_zaman', table_name='olaylar')
    op.drop_table('olaylar')
