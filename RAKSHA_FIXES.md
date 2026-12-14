# RAKSHA — ASHA registration and urgent referral fixes

Based on the supplied RAKSHA_FULL.zip (archive commit 4925de2b73d65ab00ce27e35bcb2226345c706cc). All original project files are included; only the targeted source and documentation changes below plus a migration and regression tests were added.

## Run with Docker (Windows / VS Code)

For a fresh demo, extract the archive, open the folder containing `docker-compose.yml` in VS Code, start Docker Desktop, and run `docker compose up --build`. Open http://localhost:5173 (backend API documentation http://localhost:8000/docs). The original model startup script and configuration remain unchanged; the supplied archive does not include separately installed model artifacts, so the existing rule fallback is available.

**Keep existing patient records:** stop the existing app with `docker compose down` in the original project folder. Back up its database and source before upgrading. Copy the changed files listed below (including the new migration) into that same original project folder and run `docker compose up --build` there, preserving its Compose project name, database volume, model files and local configuration. Do not use `docker compose down -v`. A different directory/project name may start a fresh database instead of using the existing one. The migration runs automatically at backend startup.

## Changes

- `backend/app/services/patients.py`: validate explicit active PHC assignment, and resolve a unique village/district PHC for legacy field registrations. Ambiguous matches require a selection. Existing facility-based access and consent checks remain in place.
- `src/pages/FieldWorker.tsx`: assigned PHC selector for ASHA/ANM (suggests a unique village match), immediate referral button for HIGH/CRITICAL assessments, and referral summary records preliminary/confirmed status. LOW/MEDIUM assessments retain their existing confirmation gate. Receiving clinicians still review and decide care. Offline referrals remain queued until synchronization.
- `src/store/backend.ts`, `src/lib/types.ts`: carry PHC selection through API payloads and offline registration; expose facility district for filtering.
- `backend/migrations/versions/0004_repair_subcentre_phc.py`: repairs existing records mapped to their assigned ASHA/ANM sub-centre when exactly one active PHC matches patient village and district. Keeps patient IDs, observations, assessments and referral history. Ambiguous records are deliberately not reassigned and require an authorized, individually verified correction. Downgrade does not undo corrected data; use the backup if necessary.
- `backend/tests/test_asha_registration_referral.py`: regression tests for visibility, critical referral prior to confirmation, offline registration and ambiguous mapping.
- `README.md`, `PRODUCT.md`: updated workflow description.

## Verify using synthetic demo data

1. ASHA (`asha@raksha.demo`, demo password `raksha123`): register a test patient with consent, select Demapur Primary Health Centre (`F-PHC-01`) for a Demapur test patient, then save. If offline, sync first.
2. PHC staff (`phc.staff@raksha.demo`) and PHC doctor (`phc.doctor@raksha.demo`): search by the exact new patient ID or name. Both should see the record.
3. ASHA: open the test patient's risk assessment, run a synthetic HIGH or CRITICAL assessment (for example, simulated SpO2 86%); click Create Referral immediately. Choose destination and enter reason, review priority, and submit. The preliminary assessment stays unconfirmed; the referral can be SENT independently.
4. CHC doctor (`chc.doctor@raksha.demo`): open the incoming referral and follow the original lifecycle. A clinician can still confirm the assessment independently.
5. Offline: use cached facility list to choose PHC, queue the registration/assessment/referral and sync before expecting receiving staff to see them. If no facility list has been cached, reconnect to choose the PHC.

## Verification performed

- 25 existing and other targeted API tests passed in the first run; the new critical-referral test initially omitted the required `age` field. After correcting the test request, all 3 new regression tests passed (26 distinct tests passed across these runs).
- Verified migration from revision 0003 to 0004 on seeded SQLite: repaired a sub-centre-mapped synthetic patient and incremented version while retaining the original ID.
- TypeScript syntax transpilation checks passed for all three edited TS/TSX files. Full frontend typecheck/build and Docker/PostgreSQL browser integration were not executed: Docker and frontend dependencies are not available in the isolated environment. Run `npm ci && npm run build` or the normal Docker startup on your machine to complete verification.
- This is a research/workflow prototype, not a clinically validated emergency decision system. No inference models or triage rules were changed.
