# FINAL RAKSHA — Workspace release 8

This presentation-focused revision retains the FINAL_RAKSHA backend and database schema at revision 0007. See `RELEASE_8_UPGRADE.md` and `TESTING_REPORT.md`.

# FINAL RAKSHA

**Local prototype upgrade:** read [FINAL_RAKSHA_UPGRADE.md](FINAL_RAKSHA_UPGRADE.md) before starting against an existing database. See [CHANGELOG.md](CHANGELOG.md) and [TESTING_REPORT.md](TESTING_REPORT.md) for this release’s changes and verification limits. Older documentation describes earlier versions.

**Responsive AI-enabled Knowledge & Smart Healthcare Assistance**

> *Connecting Rural Healthcare. Closing the Referral Loop.*

An integrated digital healthcare platform connecting patients, ASHA/ANM
frontline workers, PHCs, CHCs, specialists and district administrators
through one continuous, longitudinal health record.

```
Patient → ASHA / ANM → PHC → CHC → Specialist → District Hospital
   ↑                                                      │
   └──────────── outcome & follow-up flow back ───────────┘
```

## Core differentiators

1. **Offline-first healthcare** — field workflows continue without
   connectivity; an idempotent sync ledger (IndexedDB ↔ `POST /sync/batch`)
   merges append-only observations without data loss.
2. **Closed-loop referrals** — a referral is not done when created; it is
   done when the patient arrives, is treated, and the outcome reaches the
   originator. Every transition is authorized, validated and audited.
3. **AI as decision support** — the assessment screen can request a native
   five-level Lampang ESI research estimate from structured intake observations.
   Cases outside the model’s scope or below the confidence cutoff go to clinician review.
   A separate transparent
   rule engine governs workflow risk and referral actions. Clinicians decide.
   See [the accuracy-improvement report](docs/ACCURACY_IMPROVEMENT_REPORT.md)
   for measured results, validation limits and changes.
   The [dataset search report](docs/DATASET_SEARCH_REPORT.md) covers external
   sources, the separate ESI importer and hospital/missingness experiments.
   See the [neural activation and optimizer results](docs/NEURAL_ACTIVATION_OPTIMIZER_REPORT.md)
   for the Yale dataset experiments and trained research candidates.

## Repository layout

```
├── src/                  # React + TypeScript + Tailwind frontend (demo-store driven)
├── backend/              # FastAPI + SQLAlchemy + Alembic (see backend/README.md)
│   ├── app/              # config, models, schemas, security, services, routers
│   ├── migrations/       # Alembic revisions (0001 = initial schema)
│   ├── tests/            # pytest suite (auth, RBAC, patients, referrals, triage)
│   └── seed.py           # deterministic demo data
├── docker-compose.yml    # PostgreSQL 16 + backend + frontend
├── requirements.txt      # Python dependencies
└── .env.example          # frontend env (VITE_API_BASE_URL)
```

## Run it

On the Windows development machine with the local Lampang environment installed,
start the model and Docker app together:

```powershell
.\scripts\start-raksha-lampang.ps1
```

See the [Lampang workflow guide](docs/LAMPANG_SELECTIVE_REVIEW.md) for the
intake fields, review behavior and model files.

To start the Docker app on its own:

```bash
docker compose up --build
# frontend   http://localhost:5173
# backend    http://localhost:8000   (Swagger: /docs)
```

Backend-only development, migrations, seeding and tests are documented in
[`backend/README.md`](backend/README.md).

## SIH demo walkthrough (end-to-end)

Follow [FINAL_RAKSHA_UPGRADE.md](FINAL_RAKSHA_UPGRADE.md) for the recommended
ASHA → Demapur PHC → Shirur CHC → Pune District Hospital demonstration.
The facility picker highlights staffed standard demo destinations without
claiming they are clinical recommendations. New patients use their generated
email/password. Each onward transfer creates a distinct linked referral.

## Status: implemented vs mocked vs integration-ready

| | |
|---|---|
| **Implemented & tested** | auth/JWT, RBAC, patients, longitudinal records, referral lifecycle + history, triage decision support, appointments, facility resources, analytics, bottlenecks, audit logs, sync ledger, notifications (in-app) |
| **Demo data** | facility availability, workloads, map coordinates, seeded patients/referrals |
| **Integration-ready** | ABDM/ABHA, FHIR R4 mapping, eSanjeevani, HMIS, real SMS/EMAIL/FCM providers, WebRTC signaling — isolated adapters, no fake claims |
| **Prototype** | emergency SMS command with one-time token + replay protection |

The frontend connects to the FastAPI backend and uses a local replica for supported offline work.
