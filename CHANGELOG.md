# Changelog

This file records significant changes in Limon versions.
Version numbers follow [SemVer](https://semver.org/lang/tr/) guidelines.

## [Unreleased]

### Changed

- All remaining daemon, risk and tool texts are in English and live in `limon/constant.py`.
- The daemon now asks the model to write diagnoses in English.
- Shared daemon views and unit matching moved to `daemon/views.py` and `daemon/matching.py`.

## [0.3.0]

### Added

- Clean installation and uninstallation scripts for Linux/macOS and Windows.
- Stable version checking and updates via GitHub Releases.
- Workflow for tag verification, testing, packaging, and publishing GitHub Releases.

### Changed

- Installation scripts moved to the `docs/` directory.
- Temporary source directory is cleaned up after installation.

## [0.2.0]

- Previous version of Limon.
