"""Draft combat counter probe, not faction parity or server-capacity certification."""
import argparse
import json
import sys
from itertools import combinations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "server"))

from app.combat.engine import Environment, Side, Stack, simulate  # noqa: E402
from app.content import catalog_id, load_catalog  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=912)
    parser.add_argument("--steel-budget", type=int, default=3000)
    args = parser.parse_args()
    catalog = load_catalog("military-1")
    assert catalog.military is not None
    content = catalog.military
    if args.steel_budget < max(unit.cost["steel"] for unit in content.units.values()):
        parser.error("Budget must buy at least one of every unit")
    counts = {name: args.steel_budget // unit.cost["steel"] for name, unit in content.units.items()}
    records = {name: {"count": counts[name], "manpower": counts[name] * unit.manpower,
                      "wins": 0, "losses": 0, "draws": 0, "survivors": 0, "initial_units": 0}
               for name, unit in content.units.items()}
    reasons: dict[str, int] = {}
    pairs = 0
    contexts = (("frozen_plains", -20), ("black_forest", -45), ("iron_mountains", -70))
    for first, second in combinations(content.units, 2):
        for terrain, temperature in contexts:
            for repetition in range(3):
                result = simulate(content, Side((Stack("first", first, counts[first]),)),
                                  Side((Stack("second", second, counts[second]),)),
                                  Environment(terrain, temperature), args.seed + repetition)
                pairs += 1
                reasons[result.reason] = reasons.get(result.reason, 0) + 1
                for name, side, survivors in ((first, "attacker", result.attacker_survivors),
                                               (second, "defender", result.defender_survivors)):
                    key = "draws" if result.winner == "draw" else "wins" if result.winner == side else "losses"
                    records[name][key] += 1
                    records[name]["survivors"] += sum(stack.count for stack in survivors)
                    records[name]["initial_units"] += counts[name]
    print(json.dumps({"catalog_id": catalog_id(catalog), "seed": args.seed, "steel_budget": args.steel_budget,
                      "contexts": contexts, "battles": pairs, "reasons": reasons, "units": records,
                      "limits": "Equal steel only; unequal fuel/components/manpower; utility roles evaluated without convoys. Not full balance."}, indent=2))


if __name__ == "__main__":
    main()
