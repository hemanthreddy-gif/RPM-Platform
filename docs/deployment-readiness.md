# Release readiness — synthetic demo only

The [restricted Railway preview](https://frontend-demo-920ef74c.up.railway.app/demo-access)
serves the demo through the HTTPS frontend. The API, worker, storage, PostgreSQL and Redis
use authenticated or private connections. The browser uses the same-origin API gateway.
The local development Compose configuration binds its ports to localhost.

Before enabling any public synthetic demo, implement and verify all of the following together:

- Restricted synthetic patient and physician accounts; no public administration or privilege
  provisioning; isolated tenant access and no real data. Test direct API access, not only UI.
- A reset that is independently scoped to the demo database and object store, requires an explicit
  demo environment, has concurrency/rate limits and audit evidence, and cannot reset other data.
  Test failure, concurrency, rollback and incorrect-environment paths before scheduling it.
- Disable external messaging and any unsafe administrative actions, enforce fake AI or a
  verified global spend cap, enforce uploads and abuse limits, and verify authorization and audit.
- Supply environment-managed secrets, HTTPS, private service networking, persistent backups,
  recovery and operational controls. Review SeaweedFS configuration and pin an appropriate image.
- Review the exact release commit's browser and security results in CI, including Gitleaks,
  the limited ZAP baseline and dependency audits. Review the [mutation evidence](eval/mutation.md).
- Complete or accurately disclose outstanding Phase 11 usability and external reviewer work;
  retain synthetic demo disclaimers and `requires_clinician_approval`.

The restricted preview has no scheduled reset. An unrestricted release requires the reset,
recovery and operational evidence above, plus an explicit release decision.
