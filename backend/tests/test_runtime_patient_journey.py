"""Exercise HTTP requests as the non-owner database role, in a rolled-back transaction."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_session
from app.main import app


@pytest.fixture
def runtime_client(integration_connection: Connection) -> Iterator[TestClient]:
    integration_connection.execute(text("SET LOCAL ROLE rpm_runtime"))

    def session_for_request() -> Iterator[Session]:
        with Session(bind=integration_connection, join_transaction_mode="create_savepoint") as db:
            for key in ("app.user_id", "app.patient_id", "app.role"):
                db.execute(text("SELECT set_config(:key, '', true)"), {"key": key})
            yield db

    app.dependency_overrides[get_session] = session_for_request
    try:
        with TestClient(app, client=(f"synthetic-{uuid4()}", 4000)) as client:
            yield client
    finally:
        del app.dependency_overrides[get_session]


def test_registration_record_correction_and_consented_review(runtime_client: TestClient) -> None:
    client = runtime_client
    auth = "/api/v1/auth"
    suffix = uuid4().hex
    password = "Synthetic-test-password"
    patient = client.post(
        f"{auth}/register",
        json={
            "email": f"patient-{suffix}@example.com",
            "password": password,
            "display_name": "Synthetic Journey Patient",
        },
    )
    assert patient.status_code == 201
    actor = {"Authorization": "Bearer " + patient.json()["access_token"]}
    profile = client.get("/api/v1/patients/me", headers=actor)
    assert profile.status_code == 200
    patient_id = profile.json()["id"]
    base = f"/api/v1/patients/{patient_id}"

    invite = client.post(
        f"{auth}/physician-invitations",
        headers={
            "X-Provisioning-Key": get_settings().trusted_admin_provisioning_key,
        },
        json={
            "email": f"physician-{suffix}@example.com",
            "display_name": "Synthetic Reviewer",
            "registration_no": f"SYN-{suffix}",
        },
    )
    assert invite.status_code == 201
    setup = client.post(
        f"{auth}/physician-onboarding/start",
        json={
            "invitation_token": invite.json()["invitation_token"],
            "password": password,
        },
    )
    assert setup.status_code == 200
    enrolled = client.post(
        f"{auth}/physician-onboarding/complete",
        json={
            "enrollment_token": setup.json()["enrollment_token"],
            "code": pyotp.parse_uri(setup.json()["provisioning_uri"]).now(),
        },
    )
    assert enrolled.status_code == 201
    reviewer = {"Authorization": "Bearer " + enrolled.json()["access_token"]}
    assert client.get(base, headers=reviewer).status_code == 403
    physician = client.get(f"{auth}/physician-profile", headers=reviewer)
    assert physician.status_code == 200
    connection = client.post(
        "/api/v1/patients/me/connections",
        headers=actor,
        json={
            "physician_id": physician.json()["id"],
            "consent": True,
        },
    )
    assert connection.status_code == 201
    reading = {
        "type": "glucose",
        "value": "5",
        "unit": "mmol/L",
        "measured_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
    }
    headers = actor | {"Idempotency-Key": suffix}
    saved = client.post("/api/v1/observations", headers=headers, json=reading)
    assert saved.status_code == 201
    original = saved.json()["id"]
    assert (
        client.post("/api/v1/observations", headers=headers, json=reading).json()["id"] == original
    )
    assert (
        client.post(
            "/api/v1/observations", headers=headers, json=reading | {"value": "6"}
        ).status_code
        == 409
    )
    corrected = client.post(
        f"/api/v1/observations/{original}/correct", headers=actor, json=reading | {"value": "6"}
    )
    assert corrected.status_code == 201 and corrected.json()["supersedes_id"] == original
    history = client.get(f"{base}/observations", headers=reviewer)
    assert [item["id"] for item in history.json()] == [corrected.json()["id"]]
    daily = client.get(f"{base}/observations/daily?type=glucose", headers=reviewer)
    assert daily.status_code == 200 and daily.json()[0]["count"] == 1
    assert (
        client.get(f"{base}/observations/in-range?type=glucose", headers=actor).status_code == 409
    )

    draft = client.post(f"{base}/summaries", headers=reviewer, json={"days": 7})
    assert draft.status_code == 201
    assert corrected.json()["id"] in str(draft.json()["input_refs"])
    assert original not in str(draft.json()["input_refs"])
    thread = client.post(
        "/api/v1/message-threads",
        headers=actor,
        json={"patient_id": patient_id, "physician_id": physician.json()["id"]},
    )
    assert thread.status_code == 201
    messages = f"/api/v1/message-threads/{thread.json()['id']}/messages"
    assert (
        client.post(
            messages,
            headers=actor,
            json={"body": "Synthetic appointment request", "kind": "appointment_request"},
        ).status_code
        == 201
    )
    assert client.get(messages, headers=reviewer).json()[0]["kind"] == "appointment_request"
    assert (
        client.delete(
            "/api/v1/patients/me/connections/" + connection.json()["id"], headers=actor
        ).status_code
        == 204
    )
    assert client.get(f"{base}/observations", headers=reviewer).status_code == 403
    assert client.get(f"{base}/insights", headers=reviewer).status_code == 403
    assert client.get(messages, headers=reviewer).status_code in (403, 404)
