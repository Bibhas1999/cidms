"""Let the scheduled cleanup prune activity entries older than 30 days."""

from alembic import op

revision = "0029_activity_log_retention"
down_revision = "0028_invoice_patient_email_dob"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Activity logs remain append-only to application code. This narrowly scoped database function is the
    # only deletion path and always applies the same fixed 30-day retention window.
    op.execute("""
        CREATE FUNCTION prune_old_activity_logs() RETURNS bigint
        LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = public, pg_temp
        AS $$
        DECLARE removed bigint;
        BEGIN
            DELETE FROM activity_log WHERE created_at < now() - interval '30 days';
            GET DIAGNOSTICS removed = ROW_COUNT;
            RETURN removed;
        END;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION prune_old_activity_logs() FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION prune_old_activity_logs() TO supreme_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION prune_old_activity_logs()")
