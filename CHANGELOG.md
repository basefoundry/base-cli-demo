# Changelog

All notable changes to base-cli-demo will be documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and versions are tracked in the repo-root `VERSION` file.

## [Unreleased]

### Fixed

- Generate checksum entries with asset basenames so downloaded release assets
  verify together without recreating the build directory.

## [0.2.0] - 2026-10-10

### Changed

- Align the reference consumer, compatibility matrix, release evidence, and
  documentation with the released Base-CLI 0.5.x API line; the lockfile now
  resolves the published Base-CLI 0.5.1 patch release.

## [0.1.0] - 2026-09-02

### Added

- Initialized the repository with the Base-managed repo baseline.
- Added the Northstar reference consumer with nested status and release commands.
- Added a five-minute scenario-driven learning path with CI-checked command examples.
- Added lifecycle safety examples for dry-run, structured output and errors,
  redacted diagnostics, temporary paths, and cleanup.
- Added released-package compatibility CI and installed-wheel README command checks.
- Added optional Typer, Rich, and telemetry learning scenarios with minimal-path fallbacks.
- Added reproducible wheel/source-distribution validation and release artifacts.
