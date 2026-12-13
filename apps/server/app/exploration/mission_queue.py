"""Atomic tile arrivals; the city timeline must stop at these boundaries."""
from uuid import UUID
from typing import cast

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.combat.snapshot import fingerprint
from app.content import Catalog, canonical
from app.diplomacy.escort_travel import EscortPlan
from app.economy.engine import Trace, change_stock, INVENTORY_DENOMINATOR as Q
from app.economy.persistence import load_state, save_state
from app.exploration.geography import circle
from app.exploration.missions import Mission
from app.exploration.service import observe
from app.exploration.travel import TravelPlan
from app.exploration.provisions import Provisions, consume_carried
from app.exploration.mission_stock import abandon_all, attrition, current_vision, save_stock, stock_state
from app.military.models import Army, UnitStack
from app.simulation.models import Outbox
from app.worlds.models import World, WorldClock

plan_adapter: TypeAdapter[TravelPlan] = TypeAdapter(TravelPlan)
escort_adapter: TypeAdapter[EscortPlan] = TypeAdapter(EscortPlan)


def dispatch_plan(mission: Mission) -> TravelPlan:
    if fingerprint(mission.plan) != mission.plan_hash:
        raise RuntimeError("Mission plan integrity failure")
    plan: TravelPlan
    if mission.kind == 'escort':
        plan = escort_adapter.validate_json(canonical(mission.plan), strict=True)
    else:
        plan = plan_adapter.validate_json(canonical(mission.plan), strict=True)
    if plan.algorithm == 'rail-travel-1':
        from app.logistics.routing import verify
        verify(mission)
    return plan


def decode(mission: Mission) -> TravelPlan:
    plan = dispatch_plan(mission)
    payload = mission.return_plan or mission.plan
    expected = mission.return_plan_hash if mission.return_plan else mission.plan_hash
    if fingerprint(payload) != expected:
        raise RuntimeError("Mission plan integrity failure")
    if mission.return_plan:
        plan = plan_adapter.validate_json(canonical(payload), strict=True)
    if (plan.algorithm not in {"travel-1", "rail-travel-1"} or len(plan.points) != len(plan.durations_us) + 1
            or not (plan.turn_index == 0 if mission.return_plan else 0 < plan.turn_index < len(plan.points) - 1)
            or not 0 <= mission.step < len(plan.points) or any(d <= 0 for d in plan.durations_us)):
        raise RuntimeError("Invalid mission plan")
    if plan.algorithm == 'rail-travel-1':
        from app.logistics.rail import validate_path
        outward = plan.points if mission.return_plan else plan.points[:plan.turn_index + 1]
        if mission.return_plan and len(outward) == 1:
            if outward != (dispatch_plan(mission).points[0],):
                raise RuntimeError('Zero-leg train return must be at its home tile')
        else:
            validate_path(outward, outward[0], outward[-1])
        if not mission.return_plan and not isinstance(plan, EscortPlan) and plan.points != (*outward, *reversed(outward[:-1])):
            raise RuntimeError('Invalid physical train return route')
    return plan


def next_mission(db: Session, world_id: UUID, city_id: UUID) -> Mission | None:
    return db.scalar(select(Mission).where(Mission.world_id == world_id, Mission.city_id == city_id,
        Mission.status != "completed").order_by(Mission.due_us, Mission.id).limit(1))


def destroy(db: Session, world: World, city: City, catalog: Catalog, army: Army,
            mission: Mission, stock: Provisions) -> None:
    from app.economy.kernel import replan_city
    from app.logistics.disruption import clear as clear_wait
    if mission.kind == 'city_attack':
        from app.diplomacy.attack_arrival import close as close_attack
        close_attack(db, world, mission, 'lost')
    if mission.kind == 'intercept':
        from app.diplomacy.patrols import close as close_patrol
        close_patrol(db, world, catalog, mission, 'lost')
    if mission.kind == 'reinforce':
        from app.diplomacy.reinforcements import close as close_reinforcement
        close_reinforcement(db, world, catalog, mission, 'lost')
    from app.logistics.supply_arrival import close as close_supply
    close_supply(db, world, mission, 'lost')
    clear_wait(mission)
    from app.market.shipments import undelivered
    undelivered(db, world, city, mission)
    if mission.personnel:
        city.population -= mission.personnel
        mission.lost_personnel += mission.personnel
        mission.personnel = 0
    abandon_all(mission, stock)
    mission.outcome = 'destroyed'
    mission.status, army.status = 'completed', 'stationed'
    db.flush()
    replan_city(db, world, city, catalog)


OUTPOST_OPERATIONS = ('outpost_found', 'outpost_supply', 'outpost_collect', 'outpost_upgrade')


def outpost_arrival(db: Session, world: World, city: City, catalog: Catalog,
                    mission: Mission, stock: Provisions) -> None:
    if mission.kind == 'outpost_found':
        from app.outposts.founding import arrive
        arrive(db, world, city, catalog, mission, stock)
    else:
        from app.outposts.transfers import arrive as transfer_arrival
        transfer_arrival(db, world, city, catalog, mission, stock)


def apply_step(db: Session, world: World, city: City, catalog: Catalog, mission: Mission) -> None:
    from app.economy.kernel import replan_city
    if mission.world_id != world.id or mission.city_id != city.id or mission.catalog_id != world.catalog_id:
        raise RuntimeError("Cross-world mission settlement")
    if mission.kind == 'reinforce':
        from app.diplomacy.reinforcements import owned as owned_reinforcement
        owned_reinforcement(db, world, catalog, mission)
    plan = decode(mission)
    if mission.kind == 'intercept':
        from app.diplomacy.patrols import owned
        owned(db, world, catalog, mission)
    if plan.algorithm == 'rail-travel-1' and catalog.rail is None:
        raise RuntimeError('Train mission requires its immutable rail world rules')
    if mission.kind == 'field_supply' and catalog.field_supply is None:
        raise RuntimeError('Field courier requires its immutable supply world rules')
    if mission.kind == 'city_attack' and catalog.city_combat is None:
        raise RuntimeError('City attack requires its immutable combat policy')
    army = db.get(Army, mission.army_id)
    if army is None or army.status != "deployed" or army.account_id != city.account_id:
        raise RuntimeError("Mission army state changed")
    state = load_state(db, world, city, catalog)
    if state.time_us != mission.due_us or mission.status == "completed":
        raise RuntimeError("Mission not at its exact timeline boundary")
    due = mission.due_us
    if mission.kind == 'reinforce':
        from app.diplomacy.reinforcements import settle_wait as settle_reinforcement_wait, waiting as reinforcement_waiting
        if reinforcement_waiting(mission, plan):
            settle_reinforcement_wait(db, world, city, catalog, mission, due)
            return
    if mission.kind == 'intercept':
        from app.diplomacy.patrols import settle_wait, waiting as patrol_waiting
        if patrol_waiting(mission, plan):
            settle_wait(db, world, city, catalog, mission, due)
            return
    stock=stock_state(mission,plan)
    mission.supplies = consume_carried(stock,mission.supplies,due-mission.settled_us)
    mission.settled_us = due
    from app.logistics.disruption import clear as clear_wait, usable, waiting_since
    rail = plan.algorithm == 'rail-travel-1'
    waiting = rail and waiting_since(mission) is not None
    can_move = not rail or usable(db, world, catalog, mission, plan)
    if not waiting and can_move and len(plan.points) > 1:
        mission.step += 1
    population_before=city.population
    survivors=attrition(db,world,city,catalog,mission,stock)
    if city.population!=population_before:
        replan_city(db,world,city,catalog)
    recalling = survivors and mission.recall_requested_us is not None and mission.recalled_us is None
    if survivors and not recalling and mission.kind == 'escort' and not mission.return_plan:
        from app.diplomacy.escort_planning import on_step as escort_step
        plan = escort_step(db, world, city, mission, plan, due)
        if mission.return_plan:
            clear_wait(mission)
            waiting, can_move = False, True
    if (rail and survivors and (waiting or not can_move) and not recalling
            and mission.kind == 'reinforce' and not mission.return_plan):
        # A blocked edge cannot postpone recipient dismissal/current consent
        # indefinitely. This callback is at the actually occupied tile; turn
        # from there, retaining separate provider ownership and recall facts.
        from app.diplomacy.reinforcements import on_step as blocked_support_step
        blocked_support_step(db, world, city, catalog, mission, plan, stock)
        if mission.return_plan:
            plan = decode(mission)
            clear_wait(mission)
            waiting, can_move = False, True
    if rail and survivors and (waiting or not can_move) and not recalling:
        assert catalog.rail is not None
        if can_move:
            clear_wait(mission)
            # A repaired edge starts a new physical leg now; no instant arrival
            # at the retry timestamp, even if an old arrival was overdue.
            mission.due_us = due + plan.durations_us[mission.step] * (2 if stock.slow else 1)
            kind = 'rail_resumed'
        else:
            since = waiting_since(mission)
            mission.operation = {**mission.operation, 'rail_wait_since_us': due if since is None else since}
            mission.due_us = due + catalog.rail.blocked_retry_seconds * 1000000
            kind = 'rail_waiting'
        save_stock(mission, stock)
        clock = db.get(WorldClock, world.id)
        assert clock is not None
        clock.revision += 1
        db.add(Outbox(world_id=world.id, account_id=city.account_id, revision=clock.revision,
            kind=kind, payload={'entity_id': str(mission.id)}, published=False))
        db.flush()
        return
    if catalog.interception is not None and survivors and mission.step < len(plan.points)-1:
        # A newly occupied tile is a fresh half-open physical interval before
        # destination cargo/escrow effects. Resolve physical interception before
        # allowing a convoy to deliver, and never move twice after a retreat.
        mission.due_us = due + plan.durations_us[mission.step]*(2 if stock.slow else 1)
        from app.diplomacy.patrols import moving_target
        moving_target(db, world, catalog, mission, due, stock)
        if cast(str, mission.status) == 'completed':
            return
        plan = decode(mission)
        survivors = sum(s.count for s in db.scalars(select(UnitStack).where(
            UnitStack.world_id == world.id, UnitStack.army_id == mission.army_id)))
        recalling = survivors and mission.recall_requested_us is not None and mission.recalled_us is None
    patrolling = False
    reinforcing = False
    if (survivors and not recalling and mission.kind == 'intercept' and not mission.return_plan
            and mission.step == plan.turn_index):
        from app.diplomacy.patrols import arrive as patrol_arrival
        patrolling = patrol_arrival(db, world, city, catalog, mission, plan, stock)
        if mission.battle_id is not None:
            return
        plan = decode(mission)
    if (survivors and not recalling and mission.kind == 'reinforce' and not mission.return_plan):
        from app.diplomacy.reinforcements import on_step
        reinforcing = on_step(db, world, city, catalog, mission, plan, stock)
        plan = decode(mission)
    if survivors and not recalling and not mission.return_plan and mission.kind=="expedition" and mission.step==plan.turn_index:
        from app.npc.encounters import encounter
        survivors=encounter(db,world,city,catalog,army,mission,stock)
    if survivors and not recalling and not mission.return_plan and mission.kind=="boss_claim" and mission.step==plan.turn_index:
        from app.npc.boss_rewards import collect
        collect(db,world,city,catalog,mission,stock)
    if (survivors and not recalling and not mission.return_plan and mission.kind in OUTPOST_OPERATIONS
            and mission.step == plan.turn_index and catalog.escort is None):
        outpost_arrival(db, world, city, catalog, mission, stock)
    if (survivors and not recalling and not mission.return_plan and mission.kind == 'market_delivery'
            and mission.step == plan.turn_index and catalog.escort is None):
        from app.market.shipments import arrive as trade_arrival
        trade_arrival(db, world, city, catalog, mission)
    if (survivors and not recalling and not mission.return_plan and mission.kind == 'field_supply'
            and mission.step == plan.turn_index and catalog.escort is None):
        from app.logistics.supply_arrival import arrive as supply_arrival
        supply_arrival(db, world, catalog, mission)
    if survivors and not recalling and not mission.return_plan and mission.kind == 'city_attack' and mission.step == plan.turn_index:
        from app.diplomacy.attack_arrival import arrive as attack_arrival
        survivors = attack_arrival(db, world, city, catalog, army, mission, stock)
    if survivors:
        observe(db, world, city.account_id, circle(plan.points[mission.step], current_vision(db, world, catalog, mission)), due)
    if recalling:
        if mission.kind == 'reinforce':
            from app.diplomacy.reinforcements import close as close_reinforcement
            close_reinforcement(db, world, catalog, mission, 'recalled')
        if mission.kind == 'intercept':
            from app.diplomacy.patrols import close as close_patrol
            close_patrol(db, world, catalog, mission, 'recalled')
        if mission.kind == 'city_attack':
            from app.diplomacy.attack_arrival import close as close_attack
            close_attack(db, world, mission, 'recalled')
        from app.logistics.supply_arrival import close as close_supply
        close_supply(db, world, mission, 'recalled')
        from app.market.shipments import undelivered
        undelivered(db, world, city, mission)
        from app.exploration.recall import turn_home
        plan = turn_home(db, world, catalog, mission, plan, due)
        clear_wait(mission)
    if not survivors:
        destroy(db, world, city, catalog, army, mission, stock)
        kind="mission_completed"
    elif mission.step == len(plan.points) - 1:
        from app.logistics.supply_arrival import close as close_supply
        close_supply(db, world, mission, 'missed')
        clear_wait(mission)
        from app.market.shipments import undelivered
        undelivered(db, world, city, mission)
        state=load_state(db,world,city,catalog)
        assert state.plan is not None
        trace, returned = Trace(), {}
        for resource, amount in mission.supplies.items():
            room = max(0, state.plan.capacities[resource] - state.total(resource))
            credited = min(amount, room)
            change_stock(state, resource, credited, "mission_supply_return", trace)
            returned[resource] = credited
            if amount>credited:
                stock.abandoned[resource]=stock.abandoned.get(resource,0)+amount-credited
        mission.returned = returned
        delivered={}
        for resource,amount in mission.loot.items():
            # Supply refunds above changed the same in-memory state.
            credited=min(amount*Q,max(0,state.plan.capacities[resource]-state.total(resource)))
            change_stock(state,resource,credited,mission.cargo_reason,trace)
            delivered[resource]=credited
            if amount*Q>credited:
                stock.abandoned[resource]=stock.abandoned.get(resource,0)+amount*Q-credited
        save_state(db,world,city,catalog,state,trace,mission.id)
        from app.commanders.loot_persistence import deliver as deliver_equipment
        deliver_equipment(db, world, city, catalog, mission)
        mission.delivered=delivered
        mission.loot={}
        if not mission.outcome:
            mission.outcome="returned"
        mission.status, army.status = "completed", "stationed"
        mission.personnel = 0
        mission.supplies = {"food": 0, "fuel": 0}
        db.flush()
        replan_city(db, world, city, catalog)
        kind = "mission_completed"
    elif patrolling:
        kind = 'interception_patrol_started'
    elif reinforcing:
        kind = 'reinforcement_arrived'
    else:
        mission.status = "returning" if mission.step >= plan.turn_index else "outbound"
        mission.due_us = due + plan.durations_us[mission.step]*(2 if stock.slow else 1)
        kind = "scout_arrived" if mission.step == plan.turn_index else "scout_observed"
        if mission.kind == 'escort':
            if isinstance(plan, EscortPlan) and mission.step < plan.follow_end:
                mission.status = 'outbound'
            kind = 'escort_step'
    save_stock(mission,stock)
    clock = db.get(WorldClock, world.id)
    assert clock is not None
    clock.revision += 1
    db.add(Outbox(world_id=world.id, account_id=city.account_id, revision=clock.revision,
        kind=kind, payload={"entity_id": str(mission.id)}, published=False))
    if mission.kind == 'city_attack':
        from app.diplomacy.attack_arrival import finalize
        finalize(db, world, catalog, mission, clock.revision)
    db.flush()
