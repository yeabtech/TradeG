"""Merge the Exness account and execution bridge status revisions."""

revision = "0010_merge_heads"
down_revision = ("0009_exness_accounts", "0009_execution_bridge_status")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
