# GitHub Copilot instructions — RootPulse

Before making a suggestion or edit, read AGENTS.md and docs/AI_MODEL_START_HERE_AR.md, followed by PROJECT_STATE, the owner decision log, product constitution, five-phase roadmap, execution tracker, four-engine specification, AI handoff guide and current phase specification.

Verify the current branch, SHA, open PRs and CI before editing. The persistent repository files are the project memory; do not rely on chat history.

The product has exactly five phases and four innovation engines in the recorded order: AIDE, Irrigation Event Intelligence, Early Crop Stress Detection, and Water Productivity & Soil Intelligence. The engines are cross-phase workstreams, not additional product phases.

Remote-sensing retrievals, physical/statistical/AI models and multi-source fusion may produce estimates of root-zone moisture, salinity and related variables. Distinguish OBSERVED, DERIVED_PRODUCT, ESTIMATED and FORECAST; record model maturity, provenance, validity range and available uncertainty. Never label a proxy as a direct measurement.

Real-field, real-device and farmer-usability testing belongs to the separate gate after all five phases. It does not block technical phase transitions. Software tests, scientific desk reviews, benchmarks, security and licensing reviews continue during development.

After meaningful work, update the tracker and project-state snapshot with verified SHA, tests and limitations. The state file is a dated snapshot; GitHub is authoritative for current branch/PR/CI state. Do not merge, deploy, mutate live databases, run live farm refresh or change secrets without separate explicit owner authorization.
