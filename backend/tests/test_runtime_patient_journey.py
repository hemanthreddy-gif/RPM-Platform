"""Exercise HTTP requests as the non-owner database role, in a rolled-back transaction."""

from collections.abc import Iterator
from dataclasses import dataclass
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


@dataclass
class CareTeam:
    patient: dict[str, str]
    physician: dict[str, str]
    patient_id: str
    physician_id: str
    connection_id: str


@pytest.fixture
def care_team(runtime_client: TestClient) -> CareTeam:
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
    return CareTeam(actor, reviewer, patient_id, physician.json()["id"], connection.json()["id"])


def test_registration_record_correction_and_consented_review(
    runtime_client: TestClient, care_team: CareTeam
) -> None:
    client = runtime_client
    suffix = uuid4().hex
    actor, reviewer = care_team.patient, care_team.physician
    patient_id = care_team.patient_id
    base = f"/api/v1/patients/{patient_id}"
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
        json={"patient_id": patient_id, "physician_id": care_team.physician_id},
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
            "/api/v1/patients/me/connections/" + care_team.connection_id, headers=actor
        ).status_code
        == 204
    )
    assert client.get(f"{base}/observations", headers=reviewer).status_code == 403
    assert client.get(f"{base}/insights", headers=reviewer).status_code == 403
    assert client.get(messages, headers=reviewer).status_code in (403, 404)


def test_prescriber_versions_and_missing_self_reports(
    runtime_client: TestClient, care_team: CareTeam
) -> None:
    client = runtime_client
    base = f"/api/v1/patients/{care_team.patient_id}"
    patient, physician = care_team.patient, care_team.physician
    medication = {
        "name": "Synthetic record A",
        "frequency": "Synthetic schedule",
        "schedule_times": ["08:00"],
        "start_date": datetime.now(UTC).date().isoformat(),
    }
    assert client.post(f"{base}/medications", headers=patient, json=medication).status_code == 403
    created = client.post(f"{base}/medications", headers=physician, json=medication)
    assert created.status_code == 201
    path = "/api/v1/medications/" + created.json()["id"]
    changed = client.put(path, headers=physician, json=medication | {"schedule_times": ["09:00"]})
    assert changed.status_code == 200 and changed.json()["version"] == 2
    current = client.get(f"{base}/medications", headers=patient)
    assert current.json()[0]["authored_by"] == created.json()["authored_by"]
    assert current.json()[0]["version"] == 2
    adherence = client.get(f"{base}/adherence", headers=patient)
    assert adherence.json()["self_reported"] and adherence.json()["percentage"] is None
    assert client.get(f"{base}/medication-concerns", headers=physician).json() == []
    assert client.get(f"{base}/medication-concerns", headers=patient).status_code == 403


def test_device_retry_target_and_versioned_summary(
    runtime_client: TestClient, care_team: CareTeam
) -> None:
    client = runtime_client
    patient, physician = care_team.patient, care_team.physician
    base = f"/api/v1/patients/{care_team.patient_id}"
    device = client.post(
        "/api/v1/devices",
        headers=patient,
        json={"kind": "glucose_meter", "vendor": "Synthetic simulator"},
    )
    assert device.status_code == 201
    path = f"/api/v1/devices/{device.json()['id']}/readings"
    headers = {"X-Device-Token": device.json()["pairing_token"], "Idempotency-Key": uuid4().hex}
    data = {
        "type": "glucose",
        "value": "101",
        "unit": "mg/dL",
        "measured_at": (datetime.now(UTC) - timedelta(minutes=2)).isoformat(),
    }
    reading = client.post(path, headers=headers, json=data)
    assert reading.status_code == 201
    assert client.post(path, headers=headers, json=data).json()["id"] == reading.json()["id"]
    assert client.get(f"{base}/devices", headers=patient).json()[0]["last_sync_at"]
    assert client.get(f"{base}/observations", headers=physician).json()[0]["source"] == "device"
    target = {"type": "glucose", "low": "100", "high": "102"}
    assert client.put(f"{base}/targets", headers=patient, json=target).status_code == 403
    assert client.put(f"{base}/targets", headers=physician, json=target).status_code == 201
    assert (
        client.get(f"{base}/observations/in-range?type=glucose", headers=patient).json()[
            "sample_size"
        ]
        == 1
    )
    initial = client.post(f"{base}/summaries", headers=physician, json={"days": 7})
    assert initial.status_code == 201
    artifact = f"/api/v1/ai-artifacts/{initial.json()['id']}"
    assert (
        client.post(
            f"{artifact}/review", headers=patient, json={"decision": "rejected"}
        ).status_code
        == 403
    )
    rejected = client.post(f"{artifact}/review", headers=physician, json={"decision": "rejected"})
    assert rejected.status_code == 200 and rejected.json()["status"] == "rejected"
    revision = client.post(f"{artifact}/revisions", headers=physician, json={"days": 14})
    assert revision.status_code == 201 and revision.json()["supersedes_id"] == initial.json()["id"]
    assert revision.json()["artifact_version"] == 2
