"""One-off check of the restricted demo through its public HTTPS gateway."""

import json
import os
from datetime import UTC, datetime, timedelta
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
from io import BytesIO
from secrets import token_urlsafe
from urllib.parse import urlencode
from uuid import uuid4

import pyotp
from PIL import Image
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.modules.identity.onboarding import authorize_invitation_manager, create_invitation
from app.modules.identity.schemas import PhysicianInvitationRequest

# This credentialed operator check is scoped to the existing synthetic preview.
HOST = "frontend-demo-920ef74c.up.railway.app"


class PreviewCheckError(Exception):
    pass


class Gateway:
    def __init__(self) -> None:
        self.cookie = ""

    def request(self, method, path, expected, *, data=None, raw=None, headers=None):
        connection = HTTPSConnection(HOST, timeout=30)
        request_headers = {"Origin": f"https://{HOST}", "Cookie": self.cookie, **(headers or {})}
        if data is not None:
            raw = json.dumps(data).encode()
            request_headers["Content-Type"] = "application/json"
        try:
            connection.request(method, path, body=raw, headers=request_headers)
            response = connection.getresponse()
            body = response.read()
            if response.status not in expected:
                raise PreviewCheckError(
                    f"{method} {path.split('?')[0]} returned HTTP {response.status}"
                )
            cookie = SimpleCookie()
            cookie.load(response.getheader("Set-Cookie") or "")
            if "__Host-rpm-demo-access" in cookie:
                self.cookie = cookie["__Host-rpm-demo-access"].OutputString(attrs=[])
            if response.status == 204:
                return None
            if response.getheader("Content-Type", "").startswith("application/json"):
                return json.loads(body)
            return body
        finally:
            connection.close()


def verify() -> None:
    settings = get_settings()
    if not settings.hosted_demo or settings.ai_provider != "fake":
        raise PreviewCheckError("This check requires the hosted fake-provider demo")
    with SessionLocal() as db:
        if db.scalar(text("SELECT current_database()")) != "rpm_synthetic_demo":
            raise PreviewCheckError("Unexpected demo database")
    gateway = Gateway()
    gateway.request("GET", "/api/v1/ping", {401})
    gateway.request(
        "POST",
        "/demo-access/login",
        {303},
        raw=urlencode({"password": os.environ["DEMO_ACCESS_PASSWORD"]}).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    gateway.request("GET", "/api/v1/ping", {200})
    gateway.request("GET", "/admin", {403})
    print("Preview login, gateway and hosted admin restriction passed.")
    run_id = uuid4().hex
    password = token_urlsafe(32)
    registration = gateway.request(
        "POST",
        "/api/v1/auth/register",
        {201},
        data={
            "email": f"synthetic-patient-{run_id}@example.com",
            "password": password,
            "display_name": "Synthetic release check",
        },
    )
    patient = {"Authorization": "Bearer " + registration["access_token"]}
    profile = gateway.request("GET", "/api/v1/patients/me", {200}, headers=patient)
    base = "/api/v1/patients/" + profile["id"]
    measured = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    reading = {"type": "glucose", "value": "5", "unit": "mmol/L", "measured_at": measured}
    headers = patient | {"Idempotency-Key": run_id}
    saved = gateway.request("POST", "/api/v1/observations", {201}, data=reading, headers=headers)
    replay = gateway.request(
        "POST", "/api/v1/observations", {201, 200}, data=reading, headers=headers
    )
    if replay["id"] != saved["id"]:
        raise PreviewCheckError("Observation replay changed its ID")
    print("Synthetic registration, profile and observation replay passed.")
    photo = BytesIO()
    Image.new("RGB", (64, 64), "orange").save(photo, format="JPEG")
    meal = gateway.request(
        "POST",
        "/api/v1/meals?" + urlencode({"eaten_at": measured}),
        {201},
        raw=photo.getvalue(),
        headers=patient | {"Content-Type": "image/jpeg"},
    )
    image_path = "/api/v1/meals/" + meal["id"] + "/image"
    stored = gateway.request("GET", image_path, {200}, headers=patient)
    with Image.open(BytesIO(stored)) as image:
        image.load()
        if image.size != (64, 64):
            raise PreviewCheckError("Uploaded image dimensions changed")
    print("Private synthetic photo upload and authenticated read passed.")
    with SessionLocal() as db:
        authorize_invitation_manager(settings.trusted_admin_provisioning_key, None)
        invitation = create_invitation(
            db,
            PhysicianInvitationRequest(
                email=f"synthetic-reviewer-{run_id}@example.com",
                display_name="Synthetic release reviewer",
                registration_no=f"SYN-{run_id}",
            ),
            None,
            None,
        )
    setup = gateway.request(
        "POST",
        "/api/v1/auth/physician-onboarding/start",
        {200},
        data={"invitation_token": invitation.invitation_token, "password": token_urlsafe(32)},
    )
    enrollment = gateway.request(
        "POST",
        "/api/v1/auth/physician-onboarding/complete",
        {201},
        data={
            "enrollment_token": setup["enrollment_token"],
            "code": pyotp.parse_uri(setup["provisioning_uri"]).now(),
        },
    )
    physician = {"Authorization": "Bearer " + enrollment["access_token"]}
    reviewer = gateway.request("GET", "/api/v1/auth/physician-profile", {200}, headers=physician)
    gateway.request("GET", base, {403}, headers=physician)
    connections = "/api/v1/patients/me/connections"
    link = gateway.request(
        "POST",
        connections,
        {201},
        data={"physician_id": reviewer["id"], "consent": True},
        headers=patient,
    )
    try:
        gateway.request("GET", image_path, {200}, headers=physician)
        gateway.request(
            "POST",
            "/api/v1/meals/" + meal["id"] + "/comments",
            {201},
            data={"body": "Synthetic photo received for release verification."},
            headers=physician,
        )
    finally:
        gateway.request("DELETE", connections + "/" + link["id"], {204}, headers=patient)
    gateway.request("GET", image_path, {403, 404}, headers=physician)
    print("Invited physician MFA, consented photo review and revocation passed.")


if __name__ == "__main__":
    try:
        verify()
    except PreviewCheckError as exc:
        raise SystemExit(str(exc)) from None
    except Exception as exc:
        # Provider and database exceptions may include request parameters.
        raise SystemExit(f"Preview check stopped with {type(exc).__name__}") from None
