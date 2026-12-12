# 历史检查字段与患者关联 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend the existing patient-linked examination records so the database and “历史检查” table expose required device, EEG number, timing, channel/sample-rate, and size fields.

**Architecture:** Keep `examinations` as the record index and retain its `patient_id` foreign key. Add required `device_name` and globally unique `eeg_number`, compute `ended_at` in the backend from `recorded_at + duration_seconds`, and keep the existing authenticated patient-record endpoint. Use a staged migration/backfill command so existing records must receive real metadata before the final non-null/unique constraints are enforced.

**Tech Stack:** Python 3.11+, FastAPI, SQLAlchemy 2, Alembic, SQLite, Pydantic 2, Vue 3, TypeScript, Element Plus, Playwright.

**Spec:** `docs/superpowers/specs/2026-10-16-examination-record-fields-design.md`

## Global Constraints

- `device_name` and `eeg_number` are required; no generated placeholder values may be written.
- `eeg_number` is globally unique, including logically deleted records.
- `ended_at` is derived as `recorded_at + duration_seconds`; it is not stored as a second source of truth.
- Patient-scoped reads must reject missing or logically deleted patients and hide logically deleted examinations.
- `storage_key` remains server-only and must not appear in API responses.
- Existing download, delete, empty-state, and error behavior must remain intact.
- The scope excludes device master data, acquisition control, playback, event review, and reports.

## Review Focus

- Existing databases with examinations but no new metadata must stop safely and preserve data; cover with migration/backfill tests.
- Duplicate EEG numbers, including a number held by a logically deleted record, must be rejected; cover with persistence/API validation tests.
- A record returned for one patient must never be returned or downloaded through another patient; retain and extend cross-patient tests.
- Time arithmetic near day/month/year boundaries must produce the correct `ended_at`; cover with backend response tests.
- Narrow workstation widths must still show all seven columns without breaking existing pane layout; cover with a Playwright geometry/display test.

---

### Task 1: Lock the backend contract with failing tests

**Files:**
- Modify: `backend/tests/test_patients.py`
- Modify: `scripts/e2e_backend.py`
- Create: `backend/tests/test_examination_migration.py`

**Interfaces:**
- Consumes: existing `Examination` fixture and `/api/patients/{patient_id}/records` endpoint.
- Produces: executable assertions for required metadata, derived `ended_at`, uniqueness, and safe migration behavior.

- [ ] **Step 1: Write the failing record-response tests**

  Extend the record fixture with real values such as `device_name="PONY"` and `eeg_number="123"`. Assert the response contains those values, `channel_count`, `sample_rate`, and `ended_at == recorded_at + duration_seconds`, while still omitting `storage_key`.

- [ ] **Step 2: Write the failing constraint tests**

  Add tests that a second examination cannot reuse an EEG number, even when the first record is logically deleted, and that invalid blank/overlong metadata is rejected by the backfill validator and final database constraint.

- [ ] **Step 3: Write the failing migration tests**

  Cover a fresh database upgrading to the final schema, an existing database with an examination missing identity metadata stopping with an actionable error, and a valid mapping backfilling all records before finalization without changing patient IDs or file metadata.

- [ ] **Step 4: Update the isolated browser backend fixture data**

  Add `device_name` and `eeg_number` to the `scripts/e2e_backend.py` examination fixture so browser tests exercise the required schema.

- [ ] **Step 5: Run the focused tests and verify they fail for the missing contract**

  Run: `uv run --project backend pytest backend/tests/test_patients.py backend/tests/test_examination_migration.py -q`

  Expected: FAIL because the model, response schema, and migration/backfill behavior do not yet expose the new fields.

### Task 2: Add the staged schema and safe legacy backfill path

**Files:**
- Modify: `backend/src/eeg_backend/infrastructure/persistence/models.py`
- Modify: `backend/src/eeg_backend/infrastructure/persistence/database.py`
- Modify: `backend/src/eeg_backend/cli.py`
- Create: `backend/src/eeg_backend/infrastructure/persistence/migrations/versions/0004_examination_identity.py`
- Create: `backend/src/eeg_backend/infrastructure/persistence/migrations/versions/0005_examination_identity_constraints.py`
- Create: `backend/src/eeg_backend/application/examination_backfill.py`
- Test: `backend/tests/test_examination_migration.py`

**Interfaces:**
- Consumes: existing `Settings`, `build_engine`, Alembic initialization, and `Examination` rows.
- Produces: `backfill_examination_identity(settings: Settings, mapping_path: Path) -> int` and a CLI command that validates and applies real metadata transactionally.

- [ ] **Step 1: Implement migration 0004 for an explicit staging phase**

  Add `device_name` and `eeg_number` as temporary nullable columns only so an existing database can be inspected and populated without fabricating values. Preserve all existing rows, indexes, patient associations, file paths, and logical-delete timestamps.

- [ ] **Step 2: Implement the mapping validator and transactional backfill**

  In `examination_backfill.py`, accept a JSON mapping keyed by examination ID with `device_name` and `eeg_number`. Validate that every existing examination is covered, values are trimmed/non-empty and within limits, EEG numbers are unique within the mapping and do not conflict with any existing row, then update all rows in one transaction or update none.

- [ ] **Step 3: Expose the backfill command without adding a product UI**

  Add the command `backfill-examination-identity <mapping_path>`; it upgrades only to the staging revision, applies the mapping file, and then runs the final migration. On missing/invalid mappings, print record IDs and a repair message; leave the database at the staging state and do not start the application as if it were fully migrated.

- [ ] **Step 4: Implement migration 0005 final constraints**

  Verify there are no null/blank values and no duplicate EEG numbers, then rebuild the SQLite table if necessary to enforce `NOT NULL` on both fields and create the global unique index. A failed precondition must raise an actionable error before destructive table replacement.

- [ ] **Step 5: Make the SQLAlchemy model match the finalized schema**

  Define `device_name` and `eeg_number` as non-null mapped strings, add the unique/index metadata matching the migration, and retain the existing patient foreign key and logical-delete behavior.

- [ ] **Step 6: Run migration/backfill tests and verify they pass**

  Run: `uv run --project backend pytest backend/tests/test_examination_migration.py -q`

  Expected: PASS for fresh upgrade, safe stop on incomplete old data, transactional valid backfill, duplicate rejection, and final non-null/unique constraints.

### Task 3: Extend the authenticated backend record response

**Files:**
- Modify: `backend/src/eeg_backend/domain/patients.py`
- Modify: `backend/src/eeg_backend/application/patients.py`
- Modify: `backend/src/eeg_backend/api/patients.py` only if response/error wiring requires it
- Test: `backend/tests/test_patients.py`

**Interfaces:**
- Consumes: finalized `Examination` model and existing `list_records(db, patient_id, settings)` flow.
- Produces: `RecordSummary` fields `device_name: str`, `eeg_number: str`, `ended_at: int`, `channel_count`, `sample_rate`, and existing file metadata.

- [ ] **Step 1: Extend `RecordSummary` and write the failing serialization assertions**

  Pin exact response keys and values, including `ended_at`, and assert `storage_key` remains absent.

- [ ] **Step 2: Implement derived end time in the application layer**

  In `list_records`, map each examination to `RecordSummary` and set `ended_at` to `recorded_at + duration_seconds`; keep patient existence, logical-delete filtering, ordering, and file availability checks unchanged.

- [ ] **Step 3: Add validation/duplicate error coverage at the record write boundary**

  Because the repository has no public examination-create endpoint yet, keep database/backfill validation as the write boundary and add a focused validator test; do not invent an acquisition UI or endpoint outside the spec.

- [ ] **Step 4: Run the backend patient suite**

  Run: `uv run --project backend pytest backend/tests/test_patients.py -q`

  Expected: PASS with the new response fields and all existing patient/record security behavior intact.

### Task 4: Render all seven history columns in the Vue client

**Files:**
- Modify: `frontend/src/types/patients.ts`
- Modify: `frontend/src/components/patients/format.ts`
- Modify: `frontend/src/components/patients/PatientRecords.vue`
- Modify: `frontend/src/assets/workstation.css` if column sizing needs adjustment
- Modify: `frontend/tests/patients.spec.ts`

**Interfaces:**
- Consumes: the extended `Examination` response from `patientsApi.records`.
- Produces: table columns in this exact order: device name, EEG number, examination time, end time, duration, channel/sample rate, size.

- [ ] **Step 1: Write the failing browser assertions**

  In the existing record-management test, assert `PONY`, the EEG number, both formatted times, `00:01:30`, `32 / 1000 Hz`, and the formatted size. Add a layout assertion that all seven column labels are present in the history region.

- [ ] **Step 2: Extend the TypeScript record contract and formatting helpers**

  Add `device_name`, `eeg_number`, and `ended_at` to `Examination`; reuse `formatDateTime`, `duration`, and `fileSize` rather than duplicating formatting logic.

- [ ] **Step 3: Update `PatientRecords.vue`**

  Replace the existing generic EEG-file-first columns with the seven confirmed data columns, followed by the existing operation column containing filename availability, download, and delete actions. Preserve the operation column as a separate non-data column.

- [ ] **Step 4: Adjust only the record-table presentation**

  Add focused widths/overflow rules for the new columns, preserve the existing client-pane layout, and ensure long device names or EEG numbers do not overflow the workstation viewport.

- [ ] **Step 5: Run the focused browser test**

  Run: `npm run test:e2e --workspace frontend -- --grep '已有EEG记录可以下载和删除'`

  Expected: PASS with all new values visible and download/delete behavior unchanged.

### Task 5: Full verification and handoff

**Files:**
- Modify: any files required only for test fixture synchronization
- Test: backend and frontend suites

**Interfaces:**
- Consumes: all completed schema, API, and UI changes.
- Produces: verified migration path and regression-safe history table.

- [ ] **Step 1: Run backend tests and lint**

  Run: `npm run test:backend` and `npm run lint:backend`.

  Expected: all backend tests pass and Ruff reports no errors.

- [ ] **Step 2: Run TypeScript/build checks**

  Run: `npm run build --workspace frontend`.

  Expected: `vue-tsc --noEmit` and Vite production build exit 0.

- [ ] **Step 3: Run the complete browser suite**

  Run: `npm run test:e2e --workspace frontend`.

  Expected: all existing login/patient tests pass, including the new seven-column history assertions.

- [ ] **Step 4: Review the final diff and migration safety**

  Confirm no PNG/placeholder metadata was introduced, no `storage_key` is exposed, no unrelated UI behavior changed, and incomplete legacy metadata cannot be silently accepted.

