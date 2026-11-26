"""Reproducible starter/offline balance probe; not a server-capacity or release claim."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "server"))

from app.content import Catalog, catalog_id, load_catalog  # noqa: E402
from app.economy.engine import Building, INVENTORY_DENOMINATOR as Q, State, advance  # noqa: E402
from app.weather.engine import HOUR_US  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=912)
    parser.add_argument("--real-hours", type=int, default=8)
    parser.add_argument("--baseline", action="store_true", help="Replay the initial M2 prototype survival rules")
    args = parser.parse_args()
    catalog = load_catalog("survival-1")
    if args.baseline:
        data = catalog.model_dump(exclude_unset=True)
        data["survival"]["emergency_shelter_centi"] = 6000
        data["survival"].pop("cold_wear_cap", None)
        data["survival"].pop("thermal_refuge_on_cold", None)
        data["survival"].pop("emergency_refuge_target_centi", None)
        catalog = Catalog.model_validate(data)
    cases = []
    for speed in (1, 5, 10):
        for region in range(64):
            state = State(0, {r: amount * catalog.quantity_scale * Q for r, amount in catalog.starting_resources.items()},
                          [Building(0, "generator", 1, 1), Building(1, "command_center", 1, 1)],
                          args.seed, region, speed=speed)
            trace = advance(state, catalog, args.real_hours * speed * HOUR_US)
            cases.append({"speed": speed, "region": region, "population": state.population,
                          "morale": state.morale, "condition": min(b.condition for b in state.buildings),
                          "coal_milli": state.total("coal") // Q, "food_milli": state.total("food") // Q,
                          "segments": trace.segments})
    metrics = ("population", "morale", "condition", "coal_milli", "food_milli")
    by_speed = {}
    for speed in (1, 5, 10):
        subset = [case for case in cases if case["speed"] == speed]
        by_speed[str(speed)] = {key: {"min": min(c[key] for c in subset),
                                     "p50": sorted(c[key] for c in subset)[len(subset) // 2],
                                     "max": max(c[key] for c in subset)} for key in metrics}
    result = {"seed": args.seed, "real_hours": args.real_hours, "baseline": args.baseline,
              "catalog_id": catalog_id(catalog), "cases": len(cases), "by_speed": by_speed,
              "minimums": {key: min(case[key] for case in cases) for key in ("population", "morale", "condition", "coal_milli", "food_milli")},
              "below_starter_targets": sum(case["population"] < 95 or case["morale"] < 700 or case["condition"] < 900 for case in cases),
              "worst_cases": sorted(cases, key=lambda c: (c["population"], c["morale"], c["condition"]))[:5]}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
