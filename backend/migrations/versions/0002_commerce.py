"""Track cart revisions and preserve order pricing."""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("carts", sa.Column("version", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("orders", sa.Column("subtotal", sa.Numeric(12, 2), nullable=False, server_default="0"))
    op.add_column("orders", sa.Column("delivery_fee", sa.Numeric(12, 2), nullable=False, server_default="0"))
    op.add_column("orders", sa.Column("eta_minutes", sa.Integer(), nullable=False, server_default="0"))
    op.execute("UPDATE orders SET subtotal = total, status = upper(status)")


def downgrade():
    op.drop_column("orders", "eta_minutes")
    op.drop_column("orders", "delivery_fee")
    op.drop_column("orders", "subtotal")
    op.drop_column("carts", "version")
