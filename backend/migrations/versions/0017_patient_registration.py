"""Allow a freshly registered patient to insert their own profile under the runtime role."""

from alembic import op

revision = "0017_patient_registration"
down_revision = "0016_conversation_participants"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE POLICY patients_register_own ON patients FOR INSERT TO rpm_runtime
        WITH CHECK (
            current_rpm_role() = 'patient' AND user_id = current_rpm_user_id()
            AND id = nullif(current_setting('app.patient_id', true), '')::uuid
            AND EXISTS (SELECT 1 FROM users u WHERE u.id = user_id AND u.role = 'patient')
        )
    """)


def downgrade() -> None:
    op.execute("DROP POLICY patients_register_own ON patients")
