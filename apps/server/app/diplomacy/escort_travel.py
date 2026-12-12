"""Server-side approach and fallback return for a predicted convoy stop."""
from app.combat.engine import Stack
from app.combat.rules import MilitaryCatalog
from app.exploration.geography import Point
from app.exploration.rules import ExplorationRules
from app.exploration.travel import (
    TravelModifiers, TravelPlan, initial_supplies, plan_rendezvous, plan_travel,
)


def plan_approach(seed: int, rules: ExplorationRules, military: MilitaryCatalog,
                  stacks: tuple[Stack, ...], home: Point, meeting: Point,
                  started_us: int, occupied_us: int, departure_us: int, *,
                  maximum_wait_us: int, modifiers: TravelModifiers | None = None,
                  rail_path: tuple[Point, ...] | None = None) -> TravelPlan:
    """Use only the provider's movement rights. Recheck occupancy on arrival."""
    if (any(type(t) is not int or t < 0 for t in
            (started_us, occupied_us, departure_us, maximum_wait_us))
            or occupied_us >= departure_us):
        raise ValueError('invalid_convoy_window')
    plan = plan_travel(seed, rules, military, stacks, home, meeting, started_us,
                       modifiers=modifiers, rail_path=rail_path)
    arrival = started_us + sum(plan.durations_us[:plan.turn_index])
    if arrival >= departure_us:
        raise ValueError('rendezvous_unreachable')
    if arrival < occupied_us:
        plan = plan_rendezvous(seed, rules, military, stacks, home, meeting,
                               started_us, occupied_us, maximum_wait_us=maximum_wait_us,
                               modifiers=modifiers, rail_path=rail_path)
    initial_supplies(plan)
    return plan
