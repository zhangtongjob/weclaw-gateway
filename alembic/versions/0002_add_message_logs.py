"""add message_logs table

Revision ID: 0002_add_message_logs
Revises: 0001_initial_schema
Create Date: 2026-12-26 09:40:00
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_add_message_logs"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "message_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("message_id", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("ilink_user_id", sa.String(length=128), nullable=False),
        sa.Column("command", sa.String(length=64), nullable=True),
        sa.Column("handler_name", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("inbound_text", sa.Text(), nullable=False),
        sa.Column("inbound_meta", sa.JSON(), nullable=True),
        sa.Column("api_endpoint", sa.String(length=512), nullable=True),
        sa.Column("api_status_code", sa.Integer(), nullable=True),
        sa.Column("api_request", sa.JSON(), nullable=True),
        sa.Column("api_response", sa.JSON(), nullable=True),
        sa.Column("delivery_response", sa.JSON(), nullable=True),
        sa.Column("reply_text", sa.Text(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("charged_credits", sa.BigInteger(), nullable=False),
        sa.Column("elapsed_ms", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_message_logs_message_id", "message_logs", ["message_id"], unique=False)
    op.create_index("ix_message_logs_user_id", "message_logs", ["user_id"], unique=False)
    op.create_index("ix_message_logs_command", "message_logs", ["command"], unique=False)
    op.create_index("ix_message_logs_status", "message_logs", ["status"], unique=False)
    op.create_index("ix_message_logs_created_at", "message_logs", ["created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_message_logs_created_at", table_name="message_logs")
    op.drop_index("ix_message_logs_status", table_name="message_logs")
    op.drop_index("ix_message_logs_command", table_name="message_logs")
    op.drop_index("ix_message_logs_user_id", table_name="message_logs")
    op.drop_index("ix_message_logs_message_id", table_name="message_logs")
    op.drop_table("message_logs")
