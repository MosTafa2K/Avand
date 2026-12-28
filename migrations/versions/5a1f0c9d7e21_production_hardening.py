"""refresh tokens, payments, order states, safer foreign keys and missing indexes."""

import sqlalchemy as sa
from alembic import op

revision = "5a1f0c9d7e21"
down_revision = "7c3d0924a663"
branch_labels = None
depends_on = None

TZ = sa.DateTime(timezone=True)


def _replace_fk(table: str, column: str, target: str, ondelete: str) -> None:
    name = f"{table}_{column}_fkey"
    op.drop_constraint(name, table, type_="foreignkey")
    op.create_foreign_key(name, table, target, [column], ["id"], ondelete=ondelete)


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("token_version", sa.Integer(), nullable=False, server_default="0")
    )
    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("expires_at", TZ, nullable=False),
        sa.Column("revoked_at", TZ, nullable=True),
        sa.Column("created_at", TZ, nullable=False),
    )
    for column in ("user_id", "family_id", "expires_at"):
        op.create_index(f"ix_refresh_tokens_{column}", "refresh_tokens", [column])

    # "completed" was the only status counted as a sale; it becomes "paid".
    # Other legacy values never counted and reserved nothing that can be trusted.
    op.execute("UPDATE orders SET status = 'paid' WHERE status = 'completed'")
    op.execute(
        "UPDATE orders SET status = 'cancelled' "
        "WHERE status NOT IN ('paid', 'cancelled', 'refunded')"
    )
    op.add_column("orders", sa.Column("expires_at", TZ, nullable=True))
    op.add_column("orders", sa.Column("idempotency_key", sa.String(100), nullable=True))
    op.add_column("orders", sa.Column("request_hash", sa.String(64), nullable=True))
    op.create_check_constraint(
        "check_order_status",
        "orders",
        "status IN ('pending_payment','paid','cancelled','refunded')",
    )
    op.create_unique_constraint(
        "unique_order_idempotency_key", "orders", ["user_id", "idempotency_key"]
    )
    op.create_index(
        "ix_orders_pending_expiry",
        "orders",
        ["expires_at"],
        postgresql_where=sa.text("status = 'pending_payment'"),
    )
    _replace_fk("orders", "user_id", "users", "RESTRICT")
    _replace_fk("order_items", "product_id", "products", "RESTRICT")

    op.create_table(
        "payments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "order_id", sa.Uuid(), sa.ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("provider", sa.String(30), nullable=False),
        sa.Column("reference", sa.String(128), nullable=False, unique=True),
        sa.Column("payment_url", sa.String(500), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("created_at", TZ, nullable=False),
        sa.Column("updated_at", TZ, nullable=False),
    )
    op.create_index("ix_payments_order_id", "payments", ["order_id"])
    op.create_index("ix_payments_status", "payments", ["status"])

    # Some databases already have a few of these, so create only what is missing.
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    for name, table, columns in (
        ("ix_products_active_price", "products", "is_active, price"),
        ("ix_products_active_created_at", "products", "is_active, created_at"),
        ("ix_products_active_booth_created_at", "products", "is_active, booth_id, created_at"),
        ("ix_orders_user_created_at", "orders", "user_id, created_at"),
        ("ix_order_items_product_order", "order_items", "product_id, order_id"),
    ):
        op.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({columns})")
    for column in ("name", "description"):
        op.execute(
            f"CREATE INDEX IF NOT EXISTS idx_products_{column}_trgm "
            f"ON products USING gin ({column} gin_trgm_ops)"
        )


def downgrade() -> None:
    # The indexes stay: earlier revisions expect them.
    op.drop_table("payments")
    _replace_fk("order_items", "product_id", "products", "CASCADE")
    _replace_fk("orders", "user_id", "users", "CASCADE")
    op.drop_index("ix_orders_pending_expiry", table_name="orders")
    op.drop_constraint("unique_order_idempotency_key", "orders")
    op.drop_constraint("check_order_status", "orders")
    for column in ("request_hash", "idempotency_key", "expires_at"):
        op.drop_column("orders", column)
    op.execute("UPDATE orders SET status = 'completed' WHERE status = 'paid'")
    op.drop_table("refresh_tokens")
    op.drop_column("users", "token_version")
