"""remove unique constraint from booth table."""
from alembic import op

revision = '204a62c8503d'
down_revision = 'f1a2b3c4d5e6'
branch_labels = None
depends_on = None

def upgrade() -> None:
    # Only the one-booth-per-vendor constraint is removed. An earlier version also
    # dropped the listing indexes, and failed on a fresh database.
    op.drop_constraint(op.f('booths_vendor_id_key'), 'booths', type_='unique')


def downgrade() -> None:
    op.create_unique_constraint(op.f('booths_vendor_id_key'), 'booths', ['vendor_id'])
