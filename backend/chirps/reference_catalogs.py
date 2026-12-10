"""Versioned reference catalogue access for soil and irrigation data."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path


ASSET_ROOT = (
    Path(__file__).resolve().parents[2]
    / "android"
    / "rootpulse"
    / "src"
    / "main"
    / "assets"
)


class ReferenceCatalogueError(ValueError):
    """Raised when a bundled reference catalogue is missing or malformed."""


@lru_cache(maxsize=4)
def _load_catalog(filename: str) -> dict:
    if filename not in {
        "soil_reference_catalog.json",
        "irrigation_reference_catalog.json",
    }:
        raise ReferenceCatalogueError("Unsupported reference catalogue.")
    path = ASSET_ROOT / filename
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReferenceCatalogueError(f"Unable to load {filename}.") from exc
    if not isinstance(data, dict) or not data.get("catalog_id"):
        raise ReferenceCatalogueError(f"{filename} is missing a catalogue identifier.")
    if data.get("operational_use_allowed") is not False:
        raise ReferenceCatalogueError(
            f"{filename} must remain reference-only until local validation."
        )
    return data


def get_soil_reference_catalog() -> dict:
    return _load_catalog("soil_reference_catalog.json")


def get_irrigation_reference_catalog() -> dict:
    return _load_catalog("irrigation_reference_catalog.json")
