"""Keep the referrer's name, qualification and phone as billed on each invoice.

Revision ID: 0027_invoice_referrer_snapshot
Revises: 0026_drop_restore_clear
Create Date: 2026-12-01
"""

import sqlalchemy as sa
from alembic import op

revision = "0027_invoice_referrer_snapshot"
down_revision = "0026_drop_restore_clear"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("referring_doctor_qualification", sa.String(200), nullable=False, server_default=""))
    op.add_column("invoices", sa.Column("referring_doctor_phone", sa.String(20), nullable=False, server_default=""))
    op.execute("""
        UPDATE invoices i SET
            referring_doctor_qualification = d.qualification,
            referring_doctor_phone = d.phone
        FROM referring_doctors d
        WHERE d.id = i.referring_doctor_id AND d.tenant_id = i.tenant_id
    """)
    op.alter_column("invoices", "referring_doctor_qualification", server_default=None)
    op.alter_column("invoices", "referring_doctor_phone", server_default=None)


def downgrade() -> None:
    op.drop_column("invoices", "referring_doctor_phone")
    op.drop_column("invoices", "referring_doctor_qualification")
