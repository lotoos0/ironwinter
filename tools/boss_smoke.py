"""Reproduce the narrow authored-boss counter smoke test, not release balance."""
import json
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"apps"/"server"))
from app.combat.engine import Environment, Side, Stack, simulate  # noqa: E402
from app.content import catalog_id, load_catalog  # noqa: E402


def main() -> None:
    catalog = load_catalog("expeditions-1")
    assert catalog.military is not None
    outcomes: Counter[str] = Counter()
    phases: Counter[int] = Counter()
    survivors = []
    for terrain in catalog.military.combat.terrains:
        for temperature in (-20,-45,-70):
            for seed in range(10):
                result = simulate(catalog.military,
                    Side((Stack("unit:iron_grenadiers","iron_grenadiers",17),),morale=950),
                    Side((Stack("npc:mammoth","mammoth",3),)),Environment(terrain,temperature),seed)
                outcomes[result.winner] += 1
                phases[len(result.rounds)] += 1
                survivors.append(sum(s.count for s in result.attacker_survivors))
    report = {"catalog_id":catalog_id(catalog),"army":{"iron_grenadiers":17},"boss":{"mammoth":3},
        "attacker_morale":950,"supply_permille":1000,"temperatures":[-20,-45,-70],"seeds":list(range(10)),
        "terrains":list(catalog.military.combat.terrains),"cases":sum(outcomes.values()),"outcomes":dict(outcomes),
        "phase_counts":dict(phases),"attacker_survivors":{"minimum":min(survivors),"maximum":max(survivors)},
        "limitation":"Single counter formation at full supply; not faction, cost, progression, capacity or release balance certification."}
    path = Path(__file__).resolve().parents[1]/"docs"/"balance"/"M4-boss-counter-smoke.json"
    path.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"cases":report["cases"],"outcomes":report["outcomes"],"attacker_survivors":report["attacker_survivors"]}))


if __name__ == "__main__":
    main()
