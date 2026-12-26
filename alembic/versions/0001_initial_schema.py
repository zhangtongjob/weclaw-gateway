"""initial schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-26 00:00:00
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("plan_type", sa.String(length=16), nullable=False),
        sa.Column("balance", sa.BigInteger(), nullable=False),
        sa.Column("frozen_balance", sa.BigInteger(), nullable=False),
        sa.Column("expire_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rate_limit_rpm", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("balance >= 0", name="ck_users_balance_non_negative"),
        sa.CheckConstraint("frozen_balance >= 0", name="ck_users_frozen_non_negative"),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "wechat_bindings",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("ilink_user_id", sa.String(length=128), nullable=False),
        sa.Column("ilink_bot_id", sa.String(length=128), nullable=False),
        sa.Column("bot_token_enc", sa.Text(), nullable=False),
        sa.Column("base_url", sa.String(length=255), nullable=False),
        sa.Column("typing_ticket", sa.Text(), nullable=True),
        sa.Column("updates_buf", sa.Text(), nullable=False),
        sa.Column("poll_status", sa.String(length=24), nullable=False),
        sa.Column("cooldown_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("err14_streak", sa.Integer(), nullable=False),
        sa.Column("last_inbound_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )
    op.create_index("ix_wechat_bindings_ilink_user_id", "wechat_bindings", ["ilink_user_id"], unique=True)
    op.create_index("ix_wechat_bindings_poll_status", "wechat_bindings", ["poll_status"], unique=False)

    op.create_table(
        "inbound_dedup",
        sa.Column("message_id", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("message_id"),
    )
    op.create_index("ix_inbound_dedup_user_id", "inbound_dedup", ["user_id"], unique=False)
    op.create_index("ix_inbound_dedup_created_at", "inbound_dedup", ["created_at"], unique=False)

    op.create_table(
        "cdk_codes",
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("reward_type", sa.String(length=16), nullable=False),
        sa.Column("reward_value", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("batch_id", sa.String(length=64), nullable=False),
        sa.Column("used_by", sa.Integer(), nullable=True),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["used_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("code"),
    )
    op.create_index("ix_cdk_codes_status", "cdk_codes", ["status"], unique=False)
    op.create_index("ix_cdk_codes_batch_id", "cdk_codes", ["batch_id"], unique=False)

    op.create_table(
        "billing_holds",
        sa.Column("hold_id", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("frozen_amount", sa.BigInteger(), nullable=False),
        sa.Column("actual_amount", sa.BigInteger(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("handler_name", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("hold_id"),
    )
    op.create_index("ix_billing_holds_user_id", "billing_holds", ["user_id"], unique=False)
    op.create_index("ix_billing_holds_status", "billing_holds", ["status"], unique=False)
    op.create_index("ix_billing_holds_expires_at", "billing_holds", ["expires_at"], unique=False)

    op.create_table(
        "billing_ledger",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("change_type", sa.String(length=24), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("balance_after", sa.BigInteger(), nullable=False),
        sa.Column("handler_name", sa.String(length=64), nullable=True),
        sa.Column("meta_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key"),
    )
    op.create_index("ix_billing_ledger_user_id", "billing_ledger", ["user_id"], unique=False)
    op.create_index("ix_billing_ledger_created_at", "billing_ledger", ["created_at"], unique=False)

    op.create_table(
        "dynamic_routes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("command", sa.String(length=64), nullable=False),
        sa.Column("route_type", sa.String(length=16), nullable=False),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("command"),
    )


def downgrade() -> None:
    op.drop_table("dynamic_routes")
    op.drop_table("billing_ledger")
    op.drop_table("billing_holds")
    op.drop_table("cdk_codes")
    op.drop_table("inbound_dedup")
    op.drop_table("wechat_bindings")
    op.drop_table("users")
