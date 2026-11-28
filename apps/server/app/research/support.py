"""Pure synchronized city/research-post advancement; no remote future writes."""
from app.content import Catalog
from app.economy.engine import FACTOR, State
from app.economy.timeline import TimelineTrace, WorkOrder, advance_timeline, merge_trace
from app.outposts.engine import State as RemoteState, advance as advance_remote, plan


def enabled(catalog: Catalog) -> bool:
    return bool(catalog.outposts and catalog.outposts.definitions["research"].research_speed_permille)


def post_bonus(state: RemoteState, catalog: Catalog) -> int:
    assert catalog.outposts is not None and catalog.survival is not None
    definition = catalog.outposts.definitions[state.kind]
    if not definition.research_speed_permille:
        return 0
    budget = state.plan or plan(state, definition, catalog.survival.food_per_person_hour)
    return min(300, definition.research_speed_permille * state.level * budget.factor // FACTOR)


def current_bonus(state: State, remotes: list[RemoteState], catalog: Catalog) -> int:
    if any(remote.time_us != state.time_us or remote.kind != "research" for remote in remotes):
        raise ValueError("Research city and remote checkpoints must be aligned")
    return min(300, sum(post_bonus(remote, catalog) for remote in remotes))


def advance_supported(state: State, catalog: Catalog, orders: list[WorkOrder], remotes: list[RemoteState],
                      target_us: int, *, max_segments: int = 128) -> TimelineTrace:
    if not enabled(catalog) or target_us < state.time_us or max_segments < 1:
        raise ValueError("Invalid supported research timeline")
    assert catalog.outposts is not None and catalog.survival is not None
    if not remotes:
        state.research_support_permille = 0
        return advance_timeline(state, catalog, orders, target_us, max_segments=max_segments)
    total = TimelineTrace()
    while True:
        state.research_support_permille = current_bonus(state, remotes, catalog)
        boundary = min(target_us, *(remote.plan.end_us if remote.plan else
            plan(remote, catalog.outposts.definitions[remote.kind], catalog.survival.food_per_person_hour).end_us
            for remote in remotes))
        part = advance_timeline(state, catalog, orders, boundary,
                                max_segments=max(1, max_segments - total.economy.segments))
        merge_trace(total.economy, part.economy)
        total.completed.extend(part.completed)
        for remote in remotes:
            pending = advance_remote(remote, catalog.outposts.definitions[remote.kind],
                catalog.survival.food_per_person_hour, state.time_us, max_segments=1)
            if pending:
                raise RuntimeError("Joint research advancement crossed a remote budget")
        state.research_support_permille = current_bonus(state, remotes, catalog)
        if state.time_us == target_us or total.economy.segments >= max_segments:
            return total
