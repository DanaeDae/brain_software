# 采集盒实时连接状态 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Align acquisition-box status with the lower-device document by using `/all.board_connected`, reporting `/tcp.connected`, and preserving live diagnostic responses.

**Architecture:** Keep the existing direct HTTP device adapter and diagnostic identity checks. Extend the backend status response with board and TCP state, then carry those fields through the frontend connection store so the green indicator represents board availability while the label exposes data-channel readiness.

**Tech Stack:** FastAPI/Pydantic, Python device adapter, Vue 3/TypeScript, pytest, Playwright.

**Spec:** `docs/superpowers/specs/2026-11-19-acquisition-box-live-status-design.md`

## Global Constraints

- Follow `docs/interface/下位机对接接口文档.html`: `/all` is current device state, `board_connected` is acquisition-front-end state, and `/tcp` is the data-channel state.
- Keep diagnostic reads live and do not introduce response caching.
- Preserve existing `online:false` for explicit offline/identity failures and `online:null` for transient probe failures.
- Do not change the EEG acquisition session lifecycle.

## Review Focus

- HTTP control plane reachable while board is disconnected: status must be false, diagnostics must still return the live `board_connected:false` payload.
- Board online while TCP idle: green status must remain valid; TCP false must not be treated as device offline.
- TCP connected: status must expose the live connected state.
- `/all` or `/tcp` transient failure: preserve controlled null/error semantics without stale previous values.
- Existing frontend pairing/reconnect and diagnostic flows: no regression in button behavior or live console payloads.

### Task 1: Backend live status contract

**Files:**
- Modify: `backend/src/eeg_backend/domain/acquisition_box.py`
- Modify: `backend/src/eeg_backend/application/acquisition_box.py`
- Test: `backend/tests/test_local_settings.py`

**Interfaces:**
- Produces `DeviceStatus.board_connected` and `DeviceStatus.tcp_connected` nullable booleans.

- [x] Add failing API tests covering board false/TCP zero, board true/TCP zero, and board true/TCP one.
- [x] Run the focused tests and verify they fail because status only probes `/description.xml` today.
- [x] Implement live `/all` and `/tcp` reads in `device_status`; map `online` to `board_connected`, preserve transient null handling, and keep battery optional.
- [x] Run the focused backend tests and verify they pass.

### Task 2: Frontend status state and indicator

**Files:**
- Modify: `frontend/src/types/settings.ts`
- Modify: `frontend/src/stores/acquisitionBoxConnection.ts`
- Modify: `frontend/src/components/busi/workstation/parts/WorkstationStatus.vue`
- Test: `frontend/tests/acquisition-box-menu.spec.ts`

**Interfaces:**
- Consumes `board_connected` and `tcp_connected` from the status API.
- Produces status labels that distinguish board online from data-channel readiness.

- [x] Add failing browser assertions for board online/TCP idle and TCP connected labels.
- [x] Run the focused browser test and verify it fails because the response fields are ignored.
- [x] Carry fields through the store, use board state for the green badge, and expose TCP readiness in accessible status text.
- [x] Run the focused browser test and verify it passes.

### Task 3: Live diagnostics regression and documentation

**Files:**
- Modify: `backend/tests/test_local_settings.py`
- Modify: `frontend/tests/acquisition-box-menu.spec.ts`
- Modify: `docs/develop/interface/python-backend.md`

- [x] Add a regression assertion that an overview diagnostic returns the device's current `board_connected:false` payload without being replaced by cached status.
- [x] Run backend and frontend focused tests.
- [x] Update the interface documentation with the three status fields and the distinction between control, board, and TCP states.
- [x] Run the relevant lint/build checks.
