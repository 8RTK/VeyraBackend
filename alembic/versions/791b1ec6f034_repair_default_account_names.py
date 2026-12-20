"""Repair generated account names from the multiple-account migration."""
from alembic import op

revision = "791b1ec6f034"
down_revision = "9c4758cb9831"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE accounts SET name = 'G\u0142\u00f3wny ' || currency "
        "WHERE is_default AND name = 'G\u0139\u201a\u0102\u0142wny ' || currency"
    )


def downgrade() -> None:
    # Corrected display names remain valid in the preceding schema.
    pass
