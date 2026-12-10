"""Remove duplicated task quota and add client call idempotency.

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("tasks", "max_tool_calls")
    op.add_column("audit_events", sa.Column("client_call_id", sa.String(length=64), nullable=True))
    op.create_unique_constraint(
        "uq_audit_task_client_call", "audit_events", ["task_id", "client_call_id"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_audit_task_client_call", "audit_events", type_="unique")
    op.drop_column("audit_events", "client_call_id")
    op.add_column(
        "tasks",
        sa.Column("max_tool_calls", sa.Integer(), nullable=False, server_default="8"),
    )
