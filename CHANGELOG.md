# FINAL RAKSHA

- Rebuilt landing-page layout around the approved green-and-white concept; cropped the generated clinic illustration from the approved reference and labeled it illustrative, rather than claiming a real facility or government affiliation.
- Simplified normal sign-in; isolated legacy activation behind a direct compatibility URL. Preserved existing patient credential provisioning and password settings.
- Changed field referral origin to the worker’s actual facility, separating referral origin from patient PHC assignment. Added explicit destination selection, standard demo route, location, clinician roster and recorded duty status. Clinical recommendation comparison and alerts remain available.
- Rebuilt doctor referral worklist with searchable patient/facility/referral fields and status filtering. Added linked onward referrals, a new migration, transactional dispatch/completion and retry protection. Existing completed outcomes remain historical.
- Updated patient and field referral tracking to group linked episodes and fetch expanded event history.
- Updated shared navigation, dashboard headers and layout styling; retained existing role-specific page components and backend features.
- Updated the offline shell cache version and documentation.

See FINAL_RAKSHA_UPGRADE.md and TESTING_REPORT.md for operation and actual verification.

---

# LIVE_RAKSHA release notes

Baseline: RAKSHA_SMOOTH. Existing referral transitions, risk calculation, ML research code, synchronization and existing accounts are retained.

- Shared clinical UI: restrained teal/slate palette, denser typography and layouts, role-aware headers, revised navigation, login and landing pages, account forms and operational staffing controls. Existing role pages and data flows are retained rather than independently rewritten.
- Online consented registration provisions a linked patient account, with generated email fallback and a one-time displayed temporary password; credentials are hashed and excluded from persistent client cache. Existing account and activation endpoints remain compatible. Patients must rotate the temporary password before portal access. No external verification provider.
- Patient settings: current-password-verified email/password changes and contact/address updates. Permanent patient ID and clinical records remain protected. Previous sessions revoked after account changes.
- Admin: patient registration, administrative edits, archive/restore; user enable/disable, reassignment and duty status. No destructive deletion of medical history. Migration 0006 adds archive/duty/password flags.
- Referral destinations: recorded on-duty appropriate-role clinician counts, ranked alternatives, oxygen/emergency resource warnings and district in-app notifications. Does not block urgent referral dispatch. District admin workspace scans for staffing gaps and delayed acknowledgments while open. Notification read status is separate from staffing coverage; no dedicated incident resolution state machine.
- Additional synthetic clinician/staff seed accounts without overwriting previous users. No real-world availability is asserted.
- Existing offline sync remains supported; portal credentials are provisioned explicitly after a queued registration is synced, not stored in the sync ledger.

See LIVE_RAKSHA_UPGRADE.md for installation, migration, backup and demo checks. See TESTING_REPORT.md for limits.

## Workspace release 8
- Reference-based full-width clinic hero, green navigation, four functional module links, preserved workflow and assessment examples.
- New login composition: email/password, show/hide password, sign in, collapsed demo shortcuts, visible release marker. No public activation or local-reset control. Old activation path remains direct-only.
- Removed misleading administrator demo-reset control (previously only cleared local replica); improved service health check feedback.
- Shared dashboard header, workspace style and passive statistics presentation improved; role routes and actions retained.
- Versioned offline shell cache, fresh online navigation, and no external font requirement.
- No backend, migrations, AI/ML, patient account, referral or Docker Compose changes.
