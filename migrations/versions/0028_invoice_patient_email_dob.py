"""Keep the patient's email and date of birth as billed on each invoice.

Revision ID: 0028_invoice_patient_email_dob
Revises: 0027_invoice_referrer_snapshot
Create Date: 2026-12-01
"""

import sqlalchemy as sa
from alembic import op

revision = "0028_invoice_patient_email_dob"
down_revision = "0027_invoice_referrer_snapshot"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("patient_email", sa.String(200), nullable=False, server_default=""))
    op.add_column("invoices", sa.Column("patient_date_of_birth", sa.Date(), nullable=True))
    op.execute("""
        UPDATE invoices i SET
            patient_email = p.email,
            patient_date_of_birth = p.date_of_birth
        FROM patients p
        WHERE p.id = i.patient_id AND p.tenant_id = i.tenant_id
    """)
    op.alter_column("invoices", "patient_email", server_default=None)


def downgrade() -> None:
    op.drop_column("invoices", "patient_date_of_birth")
    op.drop_column("invoices", "patient_email")
