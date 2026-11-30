"""Chronological survival and work orders; independent of HTTP and persistence."""
from dataclasses import dataclass, field
from uuid import UUID

from app.commanders.engine import Commander as CommanderState

from app.content import Catalog
from app.economy.engine import FACTOR, Building, State, Trace, advance, ceil_div, ensure_plan, release_plan


@dataclass
class WorkOrder:
    identifier: str
    plot: int
    building: str
    target_level: int
    ring: int
    started_us: int
    remaining_work_us: int
    kind: str = "construction"
    completed_us: int | None = None
    paused_reason: str | None = None
    unit: str | None = None
    count: int = 0
    work_residual: int = 0
    technology: str | None = None


@dataclass
class TimelineTrace:
    economy: Trace = field(default_factory=Trace)
    completed: list[tuple[str, int]] = field(default_factory=list)
    pending_events: bool = False
    commander_progress: dict[UUID, CommanderState] = field(default_factory=dict)


def merge_trace(total: Trace, part: Trace) -> None:
    for attribute in ("produced", "consumed", "ledger"):
        destination = getattr(total, attribute)
        for key, amount in getattr(part, attribute).items():
            destination[key] = destination.get(key, 0) + amount
    total.segments += part.segments
    total.hours += part.hours


def active_orders(orders: list[WorkOrder]) -> list[WorkOrder]:
    return sorted((order for order in orders if order.completed_us is None),
                  key=lambda order: (order.started_us, order.identifier))


def research_speed_bonus(state: State, catalog: Catalog, *, include_support: bool = True) -> int:
    bonus = catalog.research.modifier(state.researched, "research_speed_permille") if catalog.research else 0
    support = state.research_support_permille if include_support else 0
    if not 0 <= support <= 300:
        raise ValueError("Invalid research outpost support")
    if type(state.commander_research_permille) is not int or not 0 <= state.commander_research_permille <= 200:
        raise ValueError("Invalid commander research support")
    return max(-200, min(500, bonus + catalog.faction_profile(state.faction).research_speed_permille
                        + support + state.commander_research_permille))


def research_factor(state: State, catalog: Catalog, plot: int) -> int:
    """The same current progress factor drives worker wake-ups and UI estimates."""
    assert state.plan is not None
    base = state.plan.operating_factors.get(plot, 0)
    bonus = research_speed_bonus(state, catalog)
    return base * (1000 + bonus) // 1000


def assign_work(state: State, catalog: Catalog, orders: list[WorkOrder], trace: Trace) -> list[tuple[WorkOrder, int]]:
    active = active_orders(orders)
    construction_count = sum(order.kind in {"construction", "repair", "rail", "rail_repair"} for order in active)
    training = {order.identifier: catalog.military.units[order.unit].training_workers for order in active
                if order.kind == "recruitment" and catalog.military and order.unit}
    if state.construction_jobs != construction_count or state.training_workers != training:
        release_plan(state, trace)
        state.construction_jobs, state.training_workers = construction_count, training
    plan = ensure_plan(state, catalog, trace)
    available = plan.workers["construction"]
    required = catalog.construction.workers_per_job
    levels = {name: max((b.level for b in state.buildings if b.kind == name), default=0)
              for name in catalog.buildings}
    running = []
    for order in active:
        if order.kind == "research":
            assert catalog.research is not None and order.technology is not None
            technology = catalog.research.technologies[order.technology]
            building = next((b for b in state.buildings if b.number == order.plot
                             and b.kind == catalog.research.facility), None)
            if (building is None or building.level < technology.facility_level
                    or not set(technology.requires) <= set(state.researched)):
                order.paused_reason = "prerequisites"
            elif plan.operating_factors.get(order.plot, 0) == 0:
                order.paused_reason = "facility"
            else:
                order.paused_reason = None
                running.append((order, research_factor(state, catalog, order.plot)))
            continue
        if order.kind == "recruitment":
            assert catalog.military is not None and order.unit is not None
            unit = catalog.military.units[order.unit]
            building = next((b for b in state.buildings if b.number == order.plot and b.kind == unit.facility), None)
            if building is None or any(levels[parent] < level for parent, level in unit.requires.items()):
                order.paused_reason = "prerequisites"
            elif plan.workers.get("training:" + order.identifier, 0) < unit.training_workers:
                order.paused_reason = "workforce"
            elif plan.operating_factors.get(order.plot, 0) == 0:
                order.paused_reason = "facility"
            else:
                order.paused_reason = None
                running.append((order, plan.operating_factors[order.plot]))
            continue
        if order.kind in {'rail', 'rail_repair'}:
            building = next((b for b in state.buildings if b.number == order.plot
                             and b.kind == order.building), None)
            if building is None or building.level < order.target_level:
                order.paused_reason = 'prerequisites'
            elif available < required:
                order.paused_reason = 'workforce'
            elif plan.operating_factors.get(order.plot, 0) == 0:
                order.paused_reason = 'facility'
            else:
                order.paused_reason = None
                available -= required
                running.append((order, plan.operating_factors[order.plot]))
            continue
        definition = catalog.buildings[order.building]
        if order.kind == "construction" and any(levels[parent] < level for parent, level in definition.requires.items()):
            order.paused_reason = "prerequisites"
        elif available < required:
            order.paused_reason = "workforce"
        else:
            order.paused_reason = None
            available -= required
            running.append((order, FACTOR))
    return running


def finish_order(state: State, catalog: Catalog, order: WorkOrder) -> None:
    if order.kind in {'rail', 'rail_repair'}:
        # Infrastructure is commissioned by the persistence layer at this exact
        # completion boundary. Work must never upgrade or repair its station.
        order.completed_us, order.paused_reason, order.work_residual = state.time_us, None, 0
        return
    if order.kind == "research":
        assert order.technology is not None
        if order.technology in state.researched:
            raise ValueError("Technology already completed")
        state.researched.append(order.technology)
        state.researched.sort()
        order.completed_us, order.paused_reason, order.work_residual = state.time_us, None, 0
        return
    if order.kind == "recruitment":
        assert catalog.military is not None and order.unit is not None
        state.military_fuel_per_hour += catalog.faction_profile(state.faction).stationed_fuel(
            catalog.military.units[order.unit].fuel_per_hour) * order.count
        order.completed_us, order.paused_reason, order.work_residual = state.time_us, None, 0
        return
    building = next((b for b in state.buildings if b.number == order.plot), None)
    if order.kind == "repair":
        if building is None or building.kind != order.building or building.level != order.target_level:
            raise ValueError("Repair no longer matches its building")
        building.condition, building.condition_accumulator = 1000, 0
        building.combat_residual = 0
    elif building is None:
        if order.target_level != 1:
            raise ValueError("New building must start at level one")
        state.buildings.append(Building(order.plot, order.building, 1, order.ring))
        state.buildings.sort(key=lambda item: item.number)
    else:
        if building.kind != order.building or building.level + 1 != order.target_level:
            raise ValueError("Upgrade no longer matches its building")
        building.level = order.target_level
    order.completed_us, order.paused_reason = state.time_us, None


def advance_timeline(state: State, catalog: Catalog, orders: list[WorkOrder], target_us: int,
                     *, max_segments: int = 128) -> TimelineTrace:
    """Work needs a full crew; oldest eligible jobs receive crews first.

    Integrate at every inventory/hour/work-completion boundary. A bounded call
    leaves the exact reached timestamp in state; callers must never skip its lag.
    Completion effects and new rates apply at the completion instant, including
    a completion simultaneous with hourly physiology.
    """
    if (target_us < state.time_us or max_segments < 1
            or len({order.identifier for order in orders}) != len(orders)
            or len({(order.plot, 'rail' if order.kind in {'rail', 'rail_repair'} else
                     order.kind if order.kind in {"recruitment", "research"} else "construction")
                    for order in active_orders(orders)}) != len(active_orders(orders))
            or sum(order.kind == "research" for order in active_orders(orders)) > 1
            or any(order.building not in catalog.buildings or order.kind not in {"construction", "repair", "recruitment", "research", "rail", "rail_repair"}
                   or not 0 <= order.plot < 12 or not 1 <= order.ring <= 3
                   or not 1 <= order.target_level <= catalog.buildings[order.building].max_level
                   or order.remaining_work_us < 0 or not 0 <= order.work_residual < FACTOR
                   or not 0 <= order.started_us <= state.time_us
                   for order in orders)):
        raise ValueError("Invalid work timeline")
    if any(order.kind in {'rail', 'rail_repair'} and (catalog.rail is None
            or order.building != catalog.rail.facility) for order in orders):
        raise ValueError('Invalid rail work timeline')
    if any(order.kind == "recruitment" and (catalog.military is None or order.unit not in catalog.military.units
            or not 1 <= order.count <= 1000 or catalog.military.units[order.unit].facility != order.building)
           for order in orders):
        raise ValueError("Invalid recruitment timeline")
    if any(order.kind == "research" and (catalog.research is None
            or order.technology not in catalog.research.technologies
            or order.building != catalog.research.facility) for order in orders):
        raise ValueError("Invalid research timeline")
    result = TimelineTrace()
    while True:
        running = assign_work(state, catalog, orders, result.economy)
        completed = [order for order in active_orders(orders) if order.remaining_work_us == 0]
        if completed:
            release_plan(state, result.economy)
            for order in completed:
                finish_order(state, catalog, order)
                result.completed.append((order.identifier, state.time_us))
            continue
        if state.time_us == target_us or result.economy.segments >= max_segments:
            break
        assert state.plan is not None
        boundary = min(target_us, state.plan.end_us,
                       min((state.time_us + ceil_div(order.remaining_work_us * FACTOR - order.work_residual, factor)
                            for order, factor in running), default=target_us))
        before = state.time_us
        # One engine segment may stop earlier at an inventory boundary. Crew
        # allocation belongs to that exact interval, before any hourly replan.
        merge_trace(result.economy, advance(state, catalog, boundary, max_segments=1))
        for order, factor in running:
            progress, order.work_residual = divmod((state.time_us - before) * factor + order.work_residual, FACTOR)
            # Faster-than-real-time work can finish between integer microseconds.
            # Discard sub-tick excess at completion instead of creating negative
            # remaining work or carrying it into another order.
            order.remaining_work_us = max(0, order.remaining_work_us - progress)
    return result
