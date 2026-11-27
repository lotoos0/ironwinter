"""Export measured M4 progression cases from a successfully completed pytest log."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "server"))
from app.content import catalog_id, load_catalog  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    text = args.log.read_text(encoding="utf-8-sig")
    cases = [json.loads(line.split("M4_PROGRESS_CASE ", 1)[1]) for line in text.splitlines()
             if "M4_PROGRESS_CASE {" in line]
    expected = {(f, speed) for f in ("black_oil", "iron_rail", "eternal_flame", "foundry")
                for speed in (1, 5, 10)}
    if (len(cases) != 12 or {(c["faction"], c["speed"]) for c in cases} != expected
            or "12 passed" not in text or "FAILED" in text):
        raise ValueError("A complete successful twelve-case measurement is required")
    cases.sort(key=lambda c: (c["speed"], c["faction"]))
    measures = ("elapsed_real_seconds", "simulation_us", "population", "morale",
                "minimum_condition", "coal_milli", "food_milli")
    by_speed = {}
    for speed in (1, 5, 10):
        group = [c for c in cases if c["speed"] == speed]
        by_speed[str(speed)] = {
            key: {"min": min(c[key] for c in group), "p50": sorted(c[key] for c in group)[len(group)//2],
                  "max": max(c[key] for c in group)} for key in measures}
    result = {
        "catalog_id": catalog_id(load_catalog("outposts-1")), "cases": cases,
        "by_speed": by_speed, "case_count": len(cases),
        "policy": {"civilian_reserve_real_hours": 1, "automatic_emergency": True,
                   "priorities": ["heating", "food", "industry", "civic", "construction", "extraction"],
                   "carriers_by_speed": {"1": 1, "5": 2, "10": 4}, "riflemen": 3},
        "gates": {"minimum_population": 95, "minimum_morale": 700, "minimum_condition": 900,
                  "real_own_post_level": 2, "actual_npc_victory_and_replay": True,
                  "no_artificial_resource_grants": True},
        "reproduction": [
            "docker compose run --rm test sh -c '.venv/bin/pytest tests/test_m4_progression.py -q -s -x -k common_unit'",
            "Capture stdout to a log, then run tools/m4_progression_report.py LOG OUTPUT."],
        "limitations": [
            "Finite common-unit functional progression; not faction-modifier, unique-unit, economy-optimum or full-release balance certification.",
            "Uses normal owner-selected one-real-hour reserves and sector priorities, not the default reserve policy.",
            "Simulation elapsed time is a prescribed audited-advance test schedule, not measured fastest progression or required player attendance.",
            "Seeded new-world geography/camps are reproducible; fresh UUIDs affect battle variance. Stored battle IDs/replay retain the exact measured fights.",
            "No civilization AI, public season, 500-player load or complete new-feature offline-survival claim. Those have their own gates."],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"case_count": 12, "by_speed": by_speed}))


if __name__ == "__main__":
    main()
