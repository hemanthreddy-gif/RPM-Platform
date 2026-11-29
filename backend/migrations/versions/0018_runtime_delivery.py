"""Permit scoped device receipt updates and medication operations under existing RLS."""

from alembic import op

revision = "0018_runtime_delivery"
down_revision = "0017_patient_registration"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        GRANT SELECT, INSERT ON medication_concern_flags TO rpm_runtime;
        GRANT SELECT, INSERT, UPDATE ON medication_reminder_deliveries TO rpm_runtime;
        CREATE POLICY devices_receipt_read ON devices FOR SELECT TO rpm_runtime
          USING (current_rpm_role() = 'worker' AND
                 id = nullif(current_setting('app.device_id', true), '')::uuid);
        CREATE POLICY devices_receipt_update ON devices FOR UPDATE TO rpm_runtime
          USING (current_rpm_role() = 'worker' AND
                 id = nullif(current_setting('app.device_id', true), '')::uuid)
          WITH CHECK (current_rpm_role() = 'worker' AND
                 id = nullif(current_setting('app.device_id', true), '')::uuid);
    """)


def downgrade() -> None:
    op.execute("""
        DROP POLICY devices_receipt_update ON devices;
        DROP POLICY devices_receipt_read ON devices;
        REVOKE SELECT, INSERT ON medication_concern_flags FROM rpm_runtime;
        REVOKE SELECT, INSERT, UPDATE ON medication_reminder_deliveries FROM rpm_runtime;
    """)
