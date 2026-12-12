# Product Specifications Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans and superpowers:test-driven-development to implement each task.

**Goal:** Ship six registered profiles and the full edition from a single workstation codebase.

**Architecture:** The product catalog is a packaged backend resource shared by Python, the Vite build, and the packager. `release.json` selects the installed profile, and the development launcher passes a validated profile to both processes.

**Tech Stack:** Vue, Element Plus, FastAPI, Electron, and NSIS.

**Spec:** [Product specifications](../specs/2026-11-27-product-specifications-design.md).

## Global constraints

- Continue to validate release metadata with `release:sync` and `release:check`; keep installed application identity and data directories shared.
- Restrict new capture and montage management to the selected profile. Read historical records and their channel metadata as recorded.
- Preserve standard cutoff precision, custom bounds and low-before-high validation. Use the existing recording and preview filter code.

## Review focus

- A legacy release manifest without a profile resolves to full mode.
- Packaged software keeps its build profile when a development override is present in the environment.
- A 32-channel record replays with all channels after changing to an 8-channel profile.
- A same-version cross-profile install uses the existing identity and retains application data.
- The artifact name is a basename and an existing output file is preserved.

## Tasks

- [x] Add `resources/product-specs.json`, expose its selected profile to frontend and backend configuration, and reject unsupported models, channels and filters in the relevant new-write paths. Run release and acquisition regression tests.
- [x] Reuse the capture form and montage panel with the selected catalog entry. Replace saved presets with standard and custom controls, preserve disabled filtering and per-mode drafts, and keep history descriptor-based. Run browser tests for full and fixed profiles.
- [x] Extend the desktop packager and builder with product selection and validated artifact names. Confirm the version, notes and profile are embedded in each build and test install identity and output collisions.
- [x] Run browser and backend regressions, Electron smoke coverage, and macOS same-version and cross-version replacement in an isolated installation. Record Windows x64 and physical AB-32 tests as pending.
