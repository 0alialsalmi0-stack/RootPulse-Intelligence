#!/usr/bin/env python3
"""Validate RootPulse persistent AI governance contracts (stdlib only)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = (
    "AGENTS.md",
    "AI_INSTRUCTIONS.md",
    "CLAUDE.md",
    "GEMINI.md",
    ".cursor/rules/rootpulse.mdc",
    ".github/copilot-instructions.md",
    "docs/AI_MODEL_START_HERE_AR.md",
    "docs/ROOTPULSE_PROJECT_STATE.json",
    "docs/ROOTPULSE_DECISION_LOG_AR.md",
    "docs/ROOTPULSE_PRODUCT_CONSTITUTION_AR.md",
    "docs/PRODUCT_ROADMAP_FIVE_PHASES_AR.md",
    "docs/ROOTPULSE_EXECUTION_TRACKER_AR.md",
    "docs/ROOTPULSE_FOUR_INNOVATION_ENGINES_AR.md",
    "docs/ROOTPULSE_AI_HANDOFF_MASTER_PLAN_AR.md",
    "docs/FINAL_FIELD_AND_FARMER_ACCEPTANCE_GATE_AR.md",
)
ENGINE_IDS = (
    "AIDE",
    "IRRIGATION_EVENT_INTELLIGENCE",
    "EARLY_CROP_STRESS_DETECTION",
    "WATER_PRODUCTIVITY_SOIL_INTELLIGENCE",
)


def fail(message: str) -> None:
    print("FAIL: " + message)
    raise SystemExit(1)


def read(path: str) -> str:
    try:
        return (ROOT / path).read_text(encoding="utf-8")
    except OSError as exc:
        fail(f"cannot read {path}: {exc}")
        raise AssertionError("unreachable")


def main() -> int:
    missing = [path for path in REQUIRED if not (ROOT / path).is_file()]
    if missing:
        fail("missing governance files: " + ", ".join(missing))

    try:
        state = json.loads(read("docs/ROOTPULSE_PROJECT_STATE.json"))
    except json.JSONDecodeError as exc:
        fail(f"invalid project state JSON: {exc}")

    if state.get("schema_version") != 1:
        fail("unsupported project-state schema")

    roadmap = state.get("canonical_roadmap", {})
    phases = roadmap.get("phases", [])
    if roadmap.get("phase_count") != 5:
        fail("canonical roadmap must contain exactly five phases")
    if [phase.get("number") for phase in phases] != [1, 2, 3, 4, 5]:
        fail("phase numbers are missing, duplicated or out of order")
    if roadmap.get("current_development_phase") not in (1, 2, 3, 4, 5):
        fail("invalid current development phase")

    engines = state.get("innovation_engines", [])
    if tuple(engine.get("id") for engine in engines) != ENGINE_IDS:
        fail("four innovation engines are missing, duplicated or out of order")

    gate = state.get("field_and_farmer_acceptance", {})
    if gate.get("after_phase") != 5:
        fail("field acceptance must be scheduled after Phase 5")
    if gate.get("blocks_technical_phase_transitions") is not False:
        fail("field acceptance must not block technical phase transitions")
    if gate.get("separate_owner_approval_required") is not True:
        fail("field acceptance requires separate owner approval")

    constitution = read("docs/ROOTPULSE_PRODUCT_CONSTITUTION_AR.md")
    for marker in (
        "OBSERVED", "DERIVED_PRODUCT", "ESTIMATED", "FORECAST",
        "الملوحة", "رطوبة منطقة الجذور", "لا يُحظر استخدام",
    ):
        if marker not in constitution:
            fail("constitution missing scientific-policy marker: " + marker)

    engine_doc = read("docs/ROOTPULSE_FOUR_INNOVATION_ENGINES_AR.md")
    for marker in (
        "AIDE",
        "Irrigation Event Intelligence",
        "Early Crop Stress Detection",
        "Water Productivity & Soil Intelligence",
    ):
        if marker not in engine_doc:
            fail("four-engine specification missing: " + marker)

    roadmap_text = read("docs/PRODUCT_ROADMAP_FIVE_PHASES_AR.md")
    if "بوابة التحقق الميداني وقبول المزارعين — بعد المراحل الخمس" not in roadmap_text:
        fail("roadmap missing the separate post-Phase-5 field gate")

    for path in (
        "AI_INSTRUCTIONS.md",
        "CLAUDE.md",
        "GEMINI.md",
        ".cursor/rules/rootpulse.mdc",
        ".github/copilot-instructions.md",
    ):
        instruction = read(path)
        if "AGENTS.md" not in instruction or "AI_MODEL_START_HERE_AR.md" not in instruction:
            fail("AI entry point does not route to canonical instructions: " + path)

    print(
        "PASS: RootPulse project state, five phases, four engines, "
        "scientific estimation policy and post-Phase-5 field gate are consistent."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
