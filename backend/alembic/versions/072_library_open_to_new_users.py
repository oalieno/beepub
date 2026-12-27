"""A library can be kept from new accounts: libraries.open_to_new_users

Who sees a library is set user by user (user_library_exclusions), and a
new account sees them all: a library closed to everybody there was, was
open to the next to join. With the switch off a new account starts out
excluded from the library. Every library there is stays open, as it was.

Revision ID: 072
Revises: 071
"""

import sqlalchemy as sa

from alembic import op

revision = "072"
down_revision = "071"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "libraries",
        sa.Column(
            "open_to_new_users", sa.Boolean(), nullable=False, server_default="true"
        ),
    )


def downgrade() -> None:
    op.drop_column("libraries", "open_to_new_users")
