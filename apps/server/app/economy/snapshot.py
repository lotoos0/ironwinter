"""Versioned typed checkpoint codec; all quantities stay integers through JSONB."""
import json
from typing import Any

from pydantic import TypeAdapter

from app.content import Catalog, catalog_id
from app.economy.engine import State

_adapter: TypeAdapter[State] = TypeAdapter(State)


def export_snapshot(state: State, catalog: Catalog) -> dict[str, Any]:
    if catalog.survival is None:
        raise ValueError("Survival checkpoint requires a survival catalog")
    return {"snapshot_version": 1, "algorithm": catalog.survival.algorithm,
            "catalog_id": catalog_id(catalog), "state": _adapter.dump_python(state, mode="json")}


def restore_snapshot(snapshot: dict[str, Any], catalog: Catalog) -> State:
    if (snapshot.get("snapshot_version") != 1 or catalog.survival is None
            or snapshot.get("algorithm") != catalog.survival.algorithm
            or snapshot.get("catalog_id") != catalog_id(catalog)):
        raise ValueError("Incompatible survival checkpoint/catalog")
    return _adapter.validate_json(json.dumps(snapshot["state"]), strict=True)
