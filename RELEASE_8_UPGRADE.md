# FINAL RAKSHA — Workspace release 8

This revision is a targeted frontend redesign of the supplied FINAL_RAKSHA ZIP. All backend code, migrations, ML code, referral business logic, account creation, passwords, and role permissions are unchanged. No new database migration is required. The public interface is now based on the approved clinic-image reference, with honest academic-prototype branding instead of implying government affiliation.

## Run on Windows without losing data

1. Extract `FINAL_RAKSHA_R8.zip` into `D:\SEC_3RD`. Open the actual `FINAL_RAKSHA_R8` directory containing `docker-compose.yml` (if your extractor creates another directory, locate the file with `Get-ChildItem -Recurse -Filter docker-compose.yml`).
2. Preserve the previous database. If the old database is stopped, start it with `docker start raksha_fixed-db-1`. If the container no longer exists, start the database from the previous project directory with `docker compose -p raksha_fixed up -d db`. Once healthy, take a new backup:

   ```powershell
   docker exec raksha_fixed-db-1 pg_dump -U raksha -d raksha -Fc -f /tmp/raksha-before-r8.dump
   docker cp raksha_fixed-db-1:/tmp/raksha-before-r8.dump D:\SEC_3RD\raksha-before-r8.dump
   Get-Item D:\SEC_3RD\raksha-before-r8.dump
   ```

   Verify the dump is present and nonempty before continuing. Never share it publicly. If separately configured, copy your local `.env` and model artifacts from your existing installation; they are not supplied by this revision.
3. From the new directory (verify `Test-Path .\docker-compose.yml` returns True):

   ```powershell
   docker compose -p raksha_fixed down
   docker compose -p raksha_fixed up --build --force-recreate
   ```

   Do not use `down -v`. Reuse the previous project name to preserve the existing volume. The frontend container will install dependencies and compile the new source. Wait for its successful build and `Accepting connections at http://localhost:5173`. The backend must show Uvicorn listening on port 8000.
4. Open `http://localhost:5173/login` in a new private/incognito browser window first. The bottom of the login screen **must** say `RAKSHA · Workspace release 8`. This gives a reliable visual check that the browser is showing the new build. If that marker is missing, run `docker compose -p raksha_fixed exec frontend sh -c "grep -n 'Workspace release 8' src/pages/Login.tsx"` from the new folder and verify the mount. In your normal browser, use Ctrl+F5. The new service worker updates the shell cache; do not clear site data or IndexedDB if unsynced work exists.
5. The normal sign-in screen has email, password, show/hide, sign-in, and a collapsed demo-account list. There is no public activation or reset-local-view button. The old direct `/login?legacy=1` route is retained solely for legacy accounts; no new patient uses it.

## Demonstration

Use synthetic patients only. ASHA: `asha@raksha.demo`, PHC Doctor: `phc.doctor@raksha.demo`, CHC Doctor: `chc.doctor@raksha.demo`, specialist: `specialist@raksha.demo`, admin: `admin@raksha.demo`. Demo password `raksha123` unless changed. The existing full flow and instructions remain in `FINAL_RAKSHA_UPGRADE.md`. Register a consenting patient, privately save issued credentials, sign in as patient and set the new password. Assess and refer to the clearly marked demo PHC, process the referral at the receiving facility, then complete and refer onward to the CHC. Check the patient portal and staffing/admin alerts. All clinical decisions are for a synthetic academic demo, not real care.

## Verification limits

See `TESTING_REPORT.md`. This revision was not certified through a full authenticated Docker/browser end-to-end test. If the Vite build fails locally, keep the previous project and send the exact compile error; do not remove database volumes. This release has no schema changes beyond the supplied baseline, so the previous FINAL_RAKSHA source is a straightforward fallback (preserving database backup).
