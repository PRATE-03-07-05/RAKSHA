# Workspace release 8 — verification

## Tests executed for this release

- 40 targeted backend tests passed on SQLite, covering auth, patient visibility, urgent ASHA referrals, linked onward referrals, patient credentials, privacy, staffing/admin and sync access. Result: `40 passed, 72 warnings in 29.19s`. The first test invocation failed during import due to missing PostgreSQL driver; setting the test database URL to SQLite and using the available test dependencies allowed the suite to run. This is not a PostgreSQL runtime test.
- All 28 TypeScript/TSX source files transpiled with zero syntax errors. This is not semantic type checking.
- `node scripts/check-public-ui.cjs` passed: source-based isolated component checks with mocked providers for absence of activation/reset instructions on normal login, password toggle, credential submit callback, ASHA demo shortcut, legacy-only activation view, hero image and anchor destinations. The test does not use a real API or actual React DOM.
- Isolated source-rendered landing and login markup inspected in headless Chromium with generated CSS and placeholder icons/providers. No horizontal document overflow at 1440 and 390 px. Clinic image loaded. No activation form in the normal login render. This is a visual layout check, not the full production browser application.
- Service worker syntax checked with Node.
- Archive integrity and baseline backend byte-for-byte comparison verified at packaging.

## Scope and limitations

The complete public landing and login markup were reworked, shared application shell/header and statistics UI refined, and misleading public/admin reset controls removed. Existing role-specific business workflows and page implementations are retained; not every authenticated screen was rewritten or tested interactively. The clinic artwork is illustrative, not a real government facility photograph. Government affiliation text and fake impact metrics were not added. Old activation is available only via the direct compatibility URL. Changes to caching are intended to favor fresh online navigation and keep the existing offline shell; real offline browser service-worker behavior was not exercised here. The exact cause of the user's earlier stale-looking screenshot was not independently established.

Full npm dependency installation failed in this environment; the full TypeScript semantic check, Vite production build, real authentication and complete Docker/PostgreSQL/browser end-to-end tests were not run here. Run the included local upgrade checklist. Existing dependency warnings, production secrets and privacy/security hardening requirements remain. No claims of zero bugs, verified real-world medical availability, or clinical readiness. No AI/ML model or backend source changes; separately installed weights/configuration must be carried forward if applicable.
