# LIVE_RAKSHA — Windows / Docker upgrade

This is a local demonstration prototype, based on RAKSHA_SMOOTH. Keep the old folder and a verified database backup. Do not use real patient information in the demo. The project includes source and dependency manifests, not installed dependencies or externally trained model artifacts.

## Preserve your current data

1. From PowerShell, check `docker ps` and confirm the previous database container and Compose project name. If the previous stack used `-p raksha_fixed`, run the following while its DB is running (adjust the container name if your project differs):

```powershell
docker exec raksha_fixed-db-1 pg_dump -U raksha -d raksha -Fc -f /tmp/raksha-before-live.dump
docker cp raksha_fixed-db-1:/tmp/raksha-before-live.dump D:\SEC_3RD\raksha-before-live.dump
Get-Item D:\SEC_3RD\raksha-before-live.dump
```

Check command success and the backup size; do not proceed if the dump failed. Check the backup archive with `docker exec raksha_fixed-db-1 pg_restore -l /tmp/raksha-before-live.dump`. Do not share this file.

2. Stop the old stack from its project directory: `docker compose -p raksha_fixed down`. Do **not** use `-v`. If the prior project used a different name, use that exact name instead. Avoid stopping unrelated Docker containers. Only one stack can use the default ports at a time.
3. Extract the ZIP into `D:\SEC_3RD`. The root folder is `LIVE_RAKSHA`. Copy your prior local `.env` settings and separately installed ML model artifacts if applicable. Do not overwrite the updated source.
4. From PowerShell:

```powershell
cd D:\SEC_3RD\LIVE_RAKSHA
dir docker-compose.yml
docker compose -p raksha_fixed up --build
```

Using the previous Compose project name preserves the named volume (`raksha_fixed_pgdata`). If a new name is used, it starts a separate database. If the archive is nested, locate the correct folder using `Get-ChildItem -Recurse -Filter docker-compose.yml`. The backend runs migrations through revision 0006 and idempotent demo seeding at startup. The frontend installs dependencies and compiles. Internet access or a complete local package cache is required.

5. Open http://localhost:5173 and press Ctrl+F5 once. Swagger: http://localhost:8000/docs. In a second PowerShell window run `docker compose -p raksha_fixed ps` to confirm the three services. If a build fails, keep the database and inspect `docker compose -p raksha_fixed logs --tail 100 backend frontend`.

## Demo walkthrough

- Sign in with `asha@raksha.demo` (demo password `raksha123`). Register a synthetic patient, choose the PHC and grant consent if appropriate. Online registration returns the patient ID and actual login email and temporary password once. The email can be a synthetic `@raksha.demo` identifier; it is not a mailbox. Privately provide credentials to the demo patient; do not print/share them publicly. The patient signs in on the common login screen and changes the temporary password before opening the portal. Settings allow changing email/password/contact details. Existing portal accounts remain usable. For offline registration, sync first, reopen the patient record and choose Create patient login; temporary secrets are not kept in the offline queue. If a registration response is lost after the account was created, request admin password recovery instead of re-registering.
- Check PHC patient visibility with `phc.staff@raksha.demo`. Return to ASHA and perform the existing risk assessment and urgent referral workflow. Choose a destination and view recorded staffing and resource warnings. Unavailable staffing is advisory, never a real-time guarantee or a reason to delay emergency care.
- `ranjani.cover@raksha.demo` is a new seeded PHC doctor, `ranjani.staff@raksha.demo` is its staff account; `demapur.cover@raksha.demo` is off-duty; `shirur.cover@raksha.demo` and `pune.cover@raksha.demo` provide other demo cover. New synthetic accounts use `raksha123` if newly seeded; existing accounts are not overwritten. Indapur is deliberately unstaffed unless you have assigned a clinician there. Check the selected facility ID and use the corresponding doctor. Verify Acknowledge > Accept > Arrival > Consultation > Complete with outcome without manual reload.
- Sign in with `admin@raksha.demo`. Check facility coverage, staffing/resource alerts and user management. Assign or transfer staff and set recorded duty status. While the district admin workspace is open and online, it scans staffing and delayed acknowledgments periodically. A read notification is not proof the underlying issue is resolved. Staffing counts represent recorded demo duty data only; there is no background workforce monitoring service.
- District admin may add/edit/archive/restore patients and manage user accounts. Archive preserves clinical history and disables linked patient login. To re-enable a restored patient’s account, restore the patient first, then re-enable the user from user management. Permanent IDs are not changed. Existing users retain the original authorized access rules.

## Rollback

If a regression appears, stop LIVE_RAKSHA, keep its current volume and logs, and restore the pre-upgrade backup into a separate test database/volume before switching the old code back. Do not blindly boot the older code against a migrated database or delete the volume. The old project folder and pre-upgrade backup are your recovery path.

This is not a production medical system. Real identity verification, verified staffing feeds, transport and clinical integrations, security hardening, clinical validation and deployment testing are outside this release. See TESTING_REPORT.md.
