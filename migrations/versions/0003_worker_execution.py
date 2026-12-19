"""Add task execution configuration, structured result, and attempt counter.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("execution_config", sa.JSON(), nullable=True))
    op.add_column("tasks", sa.Column("result_payload", sa.JSON(), nullable=True))
    op.add_column(
        "tasks",
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_tasks_status_lease", "tasks", ["status", "lease_expires_at"])


def downgrade() -> None:
    op.drop_index("ix_tasks_status_lease", table_name="tasks")
    op.drop_column("tasks", "attempt_count")
    op.drop_column("tasks", "result_payload")
    op.drop_column("tasks", "execution_config")
