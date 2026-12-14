# RAKSHA — Smooth workflow update

Built from the previously working `RAKSHA_FIXED.zip`, not a fresh rewrite. The earlier PHC assignment fix, urgent ASHA referrals, AI/rule engine, Docker configuration, seed accounts, role enforcement, offline sync and database history remain in place. No dependency upgrades or model changes were made.

## Upgrade your existing Windows Docker installation (preserve data)

1. Save any unfinished forms and synchronize pending offline operations in the current app. Back up the existing `RAKSHA_FIXED` source folder and any local `.env` or model files.
2. With the old database running, execute in PowerShell from the old project folder:
   ```powershell
   docker exec raksha_fixed-db-1 pg_dump -U raksha -d raksha -Fc -f /tmp/raksha-before-smooth.dump
   docker cp raksha_fixed-db-1:/tmp/raksha-before-smooth.dump .\raksha-before-smooth.dump
   docker compose -p raksha_fixed down
   ```
   Check the backup file exists and has nonzero size before stopping the old stack. Never use `down -v`.
3. Extract this archive to `D:\SEC_3RD` so that `D:\SEC_3RD\RAKSHA_SMOOTH\docker-compose.yml` exists. Copy any custom local `.env` and external model artifacts from the previous version if applicable; these aren't included in the baseline source archive.
4. Run the following from PowerShell:
   ```powershell
   cd D:\SEC_3RD\RAKSHA_SMOOTH
   docker compose -p raksha_fixed up -d --build --force-recreate
   docker compose -p raksha_fixed logs -f backend frontend
   ```
   `-p raksha_fixed` deliberately reuses `raksha_fixed_pgdata`, the database volume from your working fixed version. Migration 0005 adds two nullable columns, leaving existing users and patient records unchanged. Keep the same browser URL, http://localhost:5173, and hard refresh once to load the new frontend. Existing passwords and referrals remain valid. Press Ctrl+C to leave the log viewer; the detached stack keeps running.
5. Verify `docker compose -p raksha_fixed ps` and open the app. Do not remove the old source folder or backup until the smoke tests pass. For a separate disposable demo, run `docker compose up --build` without `-p`, after stopping any other stack using ports 5432/8000/5173; this starts a new volume instead of the previous database.

## What changed

- Referral lists and detail views apply the authoritative transition response immediately; synchronous click locks block duplicate submissions. Revalidation on mutations, focus and a 15-second visible/online interval keeps scoped lists, dashboard data and notification counts current. No manual page reload between transitions. The server's existing transition rules remain authoritative. Cross-device updates use polling, not WebSockets.
- Referral completion asks the clinician to enter the actual outcome and optional notes required by the existing server; the detail view displays the saved outcome and offers follow-up scheduling. No outcome is auto-invented.
- Registration still works independently of portal activation. The success screen and patient record now offer assisted portal access to the assigned ASHA/ANM, own-PHC staff, or administrator. The patient must consent and the worker must verify identity before generating a private, random code. The patient can use their RAKSHA ID and code on the sign-in page's Activate patient account form, then sign in with their ID and own password. The code expires after 24 hours, is stored only as a hash on the server, is replaced by reissue, and is consumed on activation. Existing linked accounts are not overwritten. No SMS is sent; activation requires internet/backend access. For offline registrations, sync first and issue the code from the patient record. Admin account recovery remains available.

## Smoke test (synthetic/demo data only)

1. ASHA: register a new patient with assigned PHC, verify PHC staff/doctor can find them, perform a HIGH/CRITICAL assessment and dispatch a referral without prior confirmation. Select a facility that has a receiving clinician account. ASHA's prior workflow is unchanged.
2. Receiving doctor: incoming referral -> Acknowledge -> Accept -> Mark arrival -> Start consultation -> Start treatment -> Complete referral. Buttons should advance immediately, and a rapid double click should not send duplicate transitions. Record an actual synthetic outcome and check the timeline. Schedule follow-up as needed. Confirm ASHA's dashboard and notifications update after the next refresh interval.
3. Patient portal: as ASHA, open the new patient record, confirm the consent/identity checkbox, generate a code and privately copy the ID and code. Log out. Select Activate patient account, enter ID/code, choose and confirm a password, then log in with the ID and password. Verify only that patient's record/referrals appear. Reusing a code should fail. Existing demo email/password logins should still work.
4. Offline: register while offline, confirm portal activation isn't offered until synchronization, sync, open the synced record and issue a code.

## Verification in this environment

- 20 targeted API tests passed in two completed runs (6 activation/registration/urgent-referral and 14 auth/referral tests) using SQLite with installed bcrypt 4.2.0; standard dependency pins in the supplied Docker configuration remain unchanged. A longer regression run was interrupted before a summary and is not counted.
- Fresh migration to 0005 and upgrade from 0004 succeeded on SQLite. Existing IDs/assignments, 13 patient records, 8 users, 5 referrals and 27 referral events were preserved in the upgrade fixture.
- 11 changed TypeScript/TSX files passed syntax transpilation; Python files compiled. Full TypeScript typechecking, npm production build and live Docker/PostgreSQL/browser end-to-end testing were not possible here: frontend dependency installation could not complete and Docker is unavailable. Run the smoke test after upgrade. Existing npm dependency vulnerability warnings and demo-only security configuration are not addressed by this targeted update. Do not deploy for real patient care without appropriate security, clinical validation, and privacy review.
