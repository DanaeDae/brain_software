# Global Token access and integration help implementation plan

> **For agentic workers:** Use test-driven-development and verification-before-completion. Backend and frontend implement separate files in parallel; root validates real HTTP and updates docs/runtime.

**Goal:** Remove per-account grants, make any valid Token read all completed checks, add in-app help/call examples, verify real switch/query/export/download.
**Architecture:** Preserve isolated listener and per-application job namespace, use each examination's real acquisition owner only internally when calling existing ExportManager. Remove account binding from authentication/query/UI/admin API. Retain old nullable owner column for nondestructive compatibility, no active use. Independent temporary DB for real HTTP evidence.
**Tech Stack:** Existing FastAPI/SQLite/Vue/Element Plus.
**Spec:** Latest user instruction supersedes account-scoped clauses in 2026-11-05-third-party-integration-design.md: interface enabled + valid Token -> global completed-record access. No per-account restrictions. Remove specified warning text entirely. Add help button next to“三方接口”title, uses AppIcon(help)+AppDialog and existing tokens, shows actual API contract and examples with placeholders only.

## Global Constraints
- Keep default off, independent /integration/v1 listener, fixed8765, no network settings.
- Keep expiry/disable/rotate checks, generation-based task isolation, global resource limits, acquisition priority. No changes to desktop authorization/sampling/record writer.
- Existing tokens/config/audit/clinical IDs/files survive migration0014; no forced token rotation.
- Work in current dirty checkout, no commits or pushes; preserve other ongoing playback edits.

## Review Focus
- Inactive/deleted former token owner must no longer gate Token access.
- Cross-account records export successfully without bypassing desktop owner authorization.
- App A still cannot read App B's jobs; rotate/disable/off terminates access.
- Legacy clients created on0013 remain usable and no secret is regenerated.
- Help examples match field names, IDs, polling states and SHA; never reveal actual token.

### Task1 Backend global scope
Files api/integration.py, application/integration.py, models.py, migration0014, backend/tests/test_integration.py and migration coverage.
- [x] Write/run RED tests: create without owner, global list including two owners, inactive old owner access, cross-owner EDF/BDF download, app isolation preserved.
- [x] Implement owner-free ClientInput/view/Principal/auth/query. Namespace is client+generation; use acquisition session owner solely for ExportManager create and job.owner for get/cancel/download. Relax legacy owner column nullable without dropping data.
- [x] Run backend integration/export/migration suites and own-file Ruff; preserve existing desktop access tests.

### Task2 UI simplification/help
Files api/integration.ts, views/IntegrationManagementView.vue, optional business HelpDialog component (if extracted, add component-lab example), frontend/tests/integration.spec.ts.
- [x] Write/run RED: no owner requests/column/form, specified warning absent, help button accessible and dialog has endpoints/auth/calls/status/errors/close/narrow.
- [x] Remove owner loading/state/validation/types/column/field and warning, adjust wording. Existing AppDialog and help icon show info, no new common controls/tokens.
- [x] Help uses placeholders, read-only address, GET list/detail, POST export+UUID Idempotency-Key, polling, download and size/SHA checks; cover interface-off/401/404/409/429/expiry.
- [x] Verify related browsers/build/UI and real screenshots.

### Task3 Real HTTP/compatibility/delivery
- [x] Update public docs and original spec explicitly superseding account scope, preserve API sample accuracy.
- [x] Isolated real server: off closed port, on running, no/wrong/disabled/expired Token rejects, global check list from two owners, EDF and BDF generation/idempotency, successful streamed downloads SHA/independent EDF readback, rotate invalidation, off/reopen.
- [x] Fresh feature review and full backend/browser/build/desktop validation; report any unrelated failures honestly.
- [x] Inspect live dev runtime for active acquisition; if idle back up DB and restart current dev service so UI/API/migration match; no production test tokens or switch changes.

## Verification ledger
- Backend fresh full suite339 passed; focused cross-owner idempotency/manager/desktop regression23 passed; global integration/migration/export48 passed before final idempotency fix.
- Root actual TCP HTTP acceptance passed12.26s: real admin+public sockets, two local owners inclinactiveaccount, global list6checks, EDF+BDF generated/downloaded, Content-Length+SHA256 checked, pyEDFlib read8channels/250Hz/22500samples, per-app task isolation, idempotency conflict across owners, rotate/disable/enable/off/reopen.
- Exact Python script displayed in real browser help executed via stdin with only testToken substituted; query/detail/export/poll/download/hash passed. No actualcredential was written into help or committed files.
- Frontend30 tests passed (integration10/account11/component-lab9), build/UI156tokens passed, desktop16 passed, changed-fileRuff+diffcheck clean.
- Reviewer found P2 namespace idempotency was stillsplitbyclinicalowner; regression reproducedRED, fixed to match integrationnamespace+key while preserving desktopowner checks; targeted23 + freshbackend339 passed.
- Live localdev: no active acquisition/connectedfiletransfer; SQLitebackup saved beforeupgrade,0014 applied, existingcredentialhash/generation/state and switch compared unchanged, integrity_checkok/foreign_key_check0; GET publicwithouttoken401. Userdata not used for request/export tests.
- Windows physical hardware not tested. Sampling/record writer unchanged. Independent artificialdataset testproves HTTP integration, not clinical acquisition accuracy.
