
# Changelog

All notable changes to RootPulse Intelligence will be documented here.

The project follows a staged development process. Changes must be recorded with their implementation status and verification results.

## [Unreleased]

### Step 01 — Project Baseline

Date: 2026-12-04

Status: Completed. Documentation files committed to the repository.
### Step 02 — Build Foundation

Status: Implementation pending CI verification.

#### Planned changes

- Add Gradle Wrapper scripts for Unix and Windows.
- Add the official Gradle 8.9 Wrapper JAR.
- Pin Gradle 8.9 distribution checksum.
- Add the missing consumer-rules.pro file.
- Update GitHub Actions to use Gradle Wrapper.
- Add build foundation documentation.

#### Scientific changes

None.

#### Application logic changes

None.

#### Verification

Pending GitHub Actions execution.
#### Inspected

- Existing Android library module.
- Existing Java scientific calculation classes.
- Existing crop, soil, irrigation, and provenance models.
- Existing unit test classes.
- Existing GitHub Actions workflow.
- Existing Gradle configuration.

#### Verified

- Latest inspected GitHub Actions run completed successfully.
- Unit test task completed successfully.
- Android library build completed successfully.

#### Identified gaps

- Missing Gradle Wrapper scripts and JAR in the inspected repository tree.
- Missing standalone Android application module.
- Missing backend service.
- Missing dedicated Jinoh integration module.
- Consumer ProGuard rules file requires verification.
- Field validation evidence package requires development.

#### Files added

- `docs/STEP_01_BASELINE.md`
- `CHANGELOG.md`

#### Files updated

- `README.md`

#### Scientific changes

None.

#### Application code changes

None.

#### Verification

The existing CI run is the baseline verification. No new build was executed as part of this documentation-only step.

---

## Change recording policy

Every future development stage must record:

- Date.
- Stage number.
- Files added.
- Files modified.
- Files deleted, if any.
- Technical changes.
- Scientific changes.
- Tests executed.
- Test results.
- Known limitations.

Never record a feature as completed unless it has been implemented and verified.
