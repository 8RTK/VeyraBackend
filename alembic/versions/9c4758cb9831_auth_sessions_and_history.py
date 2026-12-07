"""Add refresh sessions and history indexes."""

from alembic import op
import sqlalchemy as sa

revision = "9c4758cb9831"
down_revision = "e11c6c515ee7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "auth_sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("device_id", sa.Uuid(), sa.ForeignKey("device_bindings.id")),
        sa.Column("device_version", sa.Integer()),
        sa.Column("refresh_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_auth_sessions_device_id", "auth_sessions", ["device_id"])
    op.create_index("ix_account_transfers_history", "account_transfers", ["user_id", "created_at", "id"])
    op.create_index("ix_exchanges_history", "exchanges", ["user_id", "created_at", "id"])


def downgrade() -> None:
    op.drop_index("ix_exchanges_history", table_name="exchanges")
    op.drop_index("ix_account_transfers_history", table_name="account_transfers")
    op.drop_table("auth_sessions")
