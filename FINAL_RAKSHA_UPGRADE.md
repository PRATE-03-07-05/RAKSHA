# FINAL RAKSHA — run, upgrade and demonstration guide

This version is derived directly from LIVE_RAKSHA. It is a local academic healthcare prototype. Use synthetic patient data for the demonstration. Do not use it for real clinical decisions or deploy it publicly with the demo credentials.

## Preserve your existing records (Windows PowerShell)

The previous application was started with Compose project name `raksha_fixed`. Reuse that project name so the existing PostgreSQL volume is retained. Do not use `down -v` or delete a database volume. Keep the previous project directory and a backup before upgrading.

1. If the previous database is stopped, start it: `docker start raksha_fixed-db-1`. If the container has already been removed, start the database service from your **previous** project directory using `docker compose -p raksha_fixed up -d db`. Wait until `docker ps` shows the database healthy.
2. Back up the database (choose a new filename for this upgrade):
   ```powershell
   docker exec raksha_fixed-db-1 pg_dump -U raksha -d raksha -Fc -f /tmp/raksha-before-final.dump
   docker cp raksha_fixed-db-1:/tmp/raksha-before-final.dump D:\SEC_3RD\raksha-before-final.dump
   Get-Item D:\SEC_3RD\raksha-before-final.dump
   ```
   Stop if the backup fails. Verify the backup is not empty. Never share a database dump containing personal health information.
3. Extract the archive. Open the folder that actually contains `docker-compose.yml`. If there is an extra nested directory, run `Get-ChildItem -Recurse -Filter docker-compose.yml` to locate it. Copy any separately installed ML weights and local `.env`/Lampang configuration from your existing installation; the supplied archive retains the baseline source, not separately installed artifacts.
4. From the new project directory, run:
   ```powershell
   docker compose -p raksha_fixed down
   docker compose -p raksha_fixed up --build
   ```
5. Verify the logs: PostgreSQL reachable; migrations complete (0007 for the linked referral column); Uvicorn running on port 8000; TypeScript/Vite build succeeds; frontend accepts connections at port 5173. Open http://localhost:5173 and use Ctrl+F5 once to load the new assets. Keep the terminal running. `docker compose -p raksha_fixed ps` in another terminal shows container status.

For a separate **fresh demo database** instead, stop any previous instance occupying ports 5173, 8000 and 5432 and run `docker compose -p final_raksha up --build`. That command does not use the old patient records.

## Professor demo: no manual doctor creation

The sign-in page has a collapsed Demo workspace access section. Seeded demo passwords are `raksha123`, unless they were changed earlier. A demo email is shown by the referral picker only for an active, matching seeded account. Recorded staffing is not actual medical coverage.

1. ASHA: `asha@raksha.demo`. Register a synthetic patient, select the appropriate PHC (Demapur for the demo), and use the existing consent/portal account option. Save the displayed patient ID, login email and temporary password privately. Existing credential creation is unchanged.
2. ASHA: open Risk Assessment; use synthetic observations that produce HIGH or CRITICAL. Choose Create Referral. Select the clearly marked standard demo destination (Demapur PHC, Dr. Anil Sharma, if the standard doctor is recorded on duty). Fill in the reason and dispatch. Online creation opens the referral immediately. Offline creation is queued and is not delivered until sync.
3. PHC doctor: `phc.doctor@raksha.demo`. Open Referrals → Incoming and the new referral. Acknowledge, Accept, Mark Arrival, Start Consultation, Start Treatment. Review preliminary assessment from the patient record as before. Use appropriate clinical decisions, not a demo label, for actual care.
4. From Treatment, use **Complete & refer onward**. Choose the standard Shirur CHC demo route, enter the reason and submit. The server atomically creates a new linked SENT referral and completes the existing episode with the REFERRED_ONWARD outcome. The new record opens immediately.
5. CHC doctor: `chc.doctor@raksha.demo`. Open Incoming, complete the same lifecycle, and use Complete & refer onward to Pune District Hospital if needed. Specialist: `specialist@raksha.demo`. Complete with the actual synthetic outcome and schedule follow-up if needed.
6. If an episode was already completed, its receiving clinician can choose **Refer onward**. This creates a linked referral but preserves the historical completion outcome. If a transfer is created earlier than Treatment, the original remains active until its outcome is recorded. One onward child per episode prevents accidental duplicate transfers; a repeated request to the same destination returns the same child. Ordinary independent referrals remain available as before.
7. Patient: sign in using the generated email and temporary password, change password when prompted and open Referrals. Linked episodes display together with their respective statuses; expand a record to see its event history. ASHA can see referrals for her assigned, consenting patients and open authorized referral details.
8. District admin: `admin@raksha.demo`. Check recorded staffing, alerts, patient archive/restore and user management. Other destinations (including Ranjani and Indapur) remain available. Unstaffed/resource-gap warnings and in-app admin alerts remain active. They do not prevent dispatch for urgent care.

## Legacy accounts

New patients use normal email/password login. No activation code or OTP is required. The old activation interface is not visible from the normal sign-in page. Older accounts with an outstanding activation code can use the direct compatibility URL `http://localhost:5173/login?legacy=1`. Previously activated ID-based accounts can still sign in. For lost credentials, contact the administrator using existing recovery controls.

## Upgrade / fallback notes

The only new migration is 0007, adding a nullable, uniquely linked parent referral ID. No earlier referral records are inferred or rewritten. Older referrals without an explicit link remain independent. Existing account creation, password settings, authorization, staffing, AI/ML files and offline synchronization are retained. Atomic onward transfers require an online connection. If testing fails, preserve the current database and the pre-upgrade backup; do not downgrade an active database blindly. Restore to a separate test volume or obtain help before rolling back. Refer to TESTING_REPORT.md for actual verification and limitations.
