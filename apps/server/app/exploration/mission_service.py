from datetime import UTC, datetime
from uuid import UUID, uuid5

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import Balance, City, Ledger
from app.cities.service import notify, own_city, world_clock
from app.combat.engine import Stack
from app.combat.snapshot import fingerprint
from app.content import Catalog
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.kernel import project_timeline, replan_city
from app.exploration.mission_queue import decode, dispatch_plan, plan_adapter
from app.exploration.mission_schemas import DispatchBossClaim, DispatchExpedition, DispatchScout, MissionQuote, MissionView
from app.exploration.missions import Mission
from app.exploration.models import CityPosition, Observation
from app.exploration.schemas import Position
from app.exploration.travel import TravelModifiers, TravelPlan, initial_supplies, plan_patrol, plan_rendezvous, plan_travel
from app.exploration.provisions import consume_carried
from app.exploration.mission_stock import stock_state
from app.npc.models import Camp
from app.npc.boss_models import BossReward
from app.military.models import Army, UnitStack
from app.military.service import own_army, prepare
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import CommandResult
from app.worlds.service import clock_view, member, world_catalog


def quoted_plan(db: Session, world: World, city: City, catalog: Catalog, body: DispatchScout, now_us: int,
                *, meeting_us: int | None = None, maximum_wait_us: int = 0,
                escort_window: tuple[int, int] | None = None,
                escort_stops: tuple[tuple[tuple[int, int], int, int], ...] = (),
                patrol_seconds: int | None = None, station_seconds: int | None = None) -> TravelPlan:
    if catalog.exploration is None or catalog.military is None:
        raise HTTPException(409, "exploration_not_active")
    if station_seconds is not None:
        if catalog.reinforcement is None:
            raise HTTPException(409, 'reinforcement_not_active')
        if type(station_seconds) is not int or not 0 <= station_seconds <= catalog.reinforcement.maximum_station_seconds:
            raise HTTPException(422, 'reinforcement_station_bounds')
        if patrol_seconds is not None or meeting_us is not None:
            raise ValueError('Reinforcement station cannot be combined with another meeting')
    if patrol_seconds is not None:
        if catalog.interception is None:
            raise HTTPException(409, 'interception_not_active')
        if type(patrol_seconds) is not int or not 0 <= patrol_seconds <= catalog.interception.maximum_patrol_seconds:
            raise HTTPException(422, 'interception_patrol_bounds')
        if meeting_us is not None:
            raise ValueError('Interception patrol and friendly approach wait cannot be combined')
    army = own_army(db, city, body.army_id)
    if army.kind != "field":
        raise HTTPException(409, "mission_field_army_required")
    position = db.get(CityPosition, (world.id, city.id))
    if position is None:
        raise RuntimeError("Exploration city has no position")
    if (body.x, body.y) == (position.x, position.y):
        raise HTTPException(422, "mission_same_tile")
    stacks = tuple(Stack(s.unit, s.unit, s.count, s.wound_milli) for s in db.scalars(select(UnitStack).where(
        UnitStack.world_id == world.id, UnitStack.army_id == army.id, UnitStack.count > 0).order_by(UnitStack.unit)))
    if not stacks:
        raise HTTPException(409, "army_empty")
    rail = catalog.rail is not None and any(catalog.military.units[s.unit].movement == 'rail' for s in stacks)
    if rail and any(catalog.military.units[s.unit].movement != 'rail' for s in stacks):
        raise HTTPException(409, 'rail_only_army_required')
    try:
        modifiers = TravelModifiers()
        if catalog.research is not None:
            state, _, _ = project_timeline(db, world, city, catalog, now_us)
            rules = catalog.research
            faction = catalog.faction_profile(state.faction)
            modifiers = TravelModifiers(
                cargo_permille=min(500, rules.modifier(state.researched, "mission_cargo_permille") + faction.mission_cargo_permille),
                fuel_reduction_permille=min(300, rules.modifier(state.researched, "mission_fuel_reduction_permille") + faction.mission_fuel_reduction_permille),
                speed_permille=max(-200, min(300, rules.modifier(state.researched, "mission_speed_permille")
                    + (0 if rail else faction.mission_speed_permille))),
                vision_tiles=rules.modifier(state.researched, "mission_vision_tiles"),
                frost_resistance=min(20, rules.modifier(state.researched, "mission_frost_resistance") + faction.frost_resistance))
        from app.commanders.missions import modifiers as commander_modifiers
        modifiers = commander_modifiers(db, world, city, catalog, army.id, now_us, modifiers)
        rail_path = None
        if rail:
            from app.logistics.routing import path
            rail_path = path(db, world, city, catalog, (position.x, position.y), (body.x, body.y), now_us)
        if station_seconds is not None:
            assert catalog.reinforcement is not None
            plan = plan_patrol(world.seed, catalog.exploration, catalog.military, stacks,
                (position.x, position.y), (body.x, body.y), now_us, station_seconds,
                maximum_patrol_seconds=catalog.reinforcement.maximum_station_seconds,
                modifiers=modifiers, rail_path=rail_path)
        elif patrol_seconds is not None:
            assert catalog.interception is not None
            plan = plan_patrol(world.seed, catalog.exploration, catalog.military, stacks,
                (position.x, position.y), (body.x, body.y), now_us, patrol_seconds,
                maximum_patrol_seconds=catalog.interception.maximum_patrol_seconds,
                modifiers=modifiers, rail_path=rail_path)
        elif escort_window is not None:
            from app.diplomacy.escort_travel import follow, plan_approach
            plan = plan_approach(world.seed, catalog.exploration, catalog.military, stacks,
                (position.x, position.y), (body.x, body.y), now_us, *escort_window,
                maximum_wait_us=maximum_wait_us, modifiers=modifiers, rail_path=rail_path)
            edges = None
            if rail and catalog.rail is not None:
                from app.logistics import permissions
                edges = {((r.a_x, r.a_y), (r.b_x, r.b_y))
                         for r in permissions.network(db, world, city, catalog)
                         if r.condition >= catalog.rail.minimum_condition}
            plan = follow(world.seed, catalog.exploration, catalog.military, stacks,
                          plan, now_us, escort_stops, rail_edges=edges)
        elif meeting_us is None:
            plan = plan_travel(world.seed, catalog.exploration, catalog.military, stacks,
                (position.x, position.y), (body.x, body.y), now_us, modifiers=modifiers, rail_path=rail_path)
        else:
            plan = plan_rendezvous(world.seed, catalog.exploration, catalog.military, stacks,
                (position.x, position.y), (body.x, body.y), now_us, meeting_us,
                maximum_wait_us=maximum_wait_us, modifiers=modifiers, rail_path=rail_path)
        initial_supplies(plan)
    except ValueError as error:
        if str(error) in {"rail_requires_tracks", "mission_cargo_capacity"}:
            raise HTTPException(409, str(error)) from error
        raise
    return plan


def quote(db: Session, world: World, account_id: UUID, body: DispatchScout) -> MissionQuote:
    member(db, world.id, account_id)
    city, catalog = own_city(db, world.id, account_id), world_catalog(db, world)
    plan = quoted_plan(db, world, city, catalog, body, game_time(world_clock(db, world), datetime.now(UTC)))
    return MissionQuote(army_id=body.army_id, target=Position(x=body.x, y=body.y), duration_us=plan.duration_us,
        outward_us=sum(plan.durations_us[:plan.turn_index]), cost=plan.costs,
        cargo_milli=plan.cargo_milli, vision=plan.vision, speed=plan.speed, modifiers=plan.modifiers)


def known_camp(db: Session, world: World, account_id: UUID, camp_id: UUID) -> Camp:
    member(db,world.id,account_id)
    camp=db.get(Camp,camp_id)
    if camp is None or camp.world_id!=world.id:
        raise HTTPException(404,"npc_not_found")
    observation=db.get(Observation,(world.id,account_id,camp.x,camp.y))
    if observation is None or (observation.payload.get("camp") or {}).get("id")!=str(camp.id):
        raise HTTPException(404,"npc_not_found")
    if camp.phase!="active":
        raise HTTPException(409,"npc_inactive")
    return camp


def expedition_quote(db: Session, world: World, account_id: UUID, army_id: UUID, camp_id: UUID) -> MissionQuote:
    camp=known_camp(db,world,account_id,camp_id)
    return quote(db,world,account_id,DispatchScout(army_id=army_id,x=camp.x,y=camp.y))


def own_reward(db: Session, world: World, account_id: UUID, reward_id: UUID, at: int) -> tuple[BossReward,Camp]:
    member(db,world.id,account_id)
    reward = db.get(BossReward,reward_id)
    if reward is None or reward.world_id!=world.id or reward.account_id!=account_id:
        raise HTTPException(404,"boss_reward_not_found")
    camp = db.get(Camp,reward.camp_id)
    if (camp is None or camp.world_id!=world.id or camp.phase!="ruins" or camp.generation!=reward.generation
            or reward.expires_us<=at):
        raise HTTPException(409,"boss_reward_expired")
    if not any(reward.remaining.values()):
        raise HTTPException(409,"boss_reward_empty")
    return reward,camp


def boss_claim_quote(db: Session, world: World, account_id: UUID, army_id: UUID, reward_id: UUID) -> MissionQuote:
    reward,camp = own_reward(db,world,account_id,reward_id,game_time(world_clock(db,world),datetime.now(UTC)))
    result = quote(db,world,account_id,DispatchScout(army_id=army_id,x=camp.x,y=camp.y))
    if game_time(world_clock(db,world),datetime.now(UTC))+result.outward_us>=reward.expires_us:
        raise HTTPException(409,"boss_claim_too_late")
    return result


def launch(db: Session, world: World, city: City, catalog: Catalog, account_id: UUID,
           army: Army, key: UUID, plan: TravelPlan, started: int, *, kind: str,
           camp_id: UUID | None = None, boss_reward_id: UUID | None = None) -> Mission:
    """Reserve a validated physical trip inside the caller's world transaction."""
    from app.diplomacy.escort_travel import EscortPlan
    from app.exploration.mission_queue import escort_adapter
    if (kind not in {'scout', 'expedition', 'boss_claim', 'city_attack', 'intercept', 'reinforce', 'escort'}
            or (kind == 'escort') != isinstance(plan, EscortPlan)
            or (kind == 'escort' and catalog.escort is None)
            or (army.world_id, army.city_id, army.account_id) != (world.id, city.id, account_id)
            or army.status != 'stationed' or army.kind != 'field'
            or (kind == 'city_attack' and catalog.city_combat is None)
            or (kind == 'intercept' and catalog.interception is None)
            or (kind == 'reinforce' and catalog.reinforcement is None)):
        raise ValueError('Invalid owned physical mission launch')
    # Release unused city military buffers before reserving the carried stock;
    # civilian emergency allocations remain unavailable to this command.
    army.status = "deployed"
    db.flush()
    state = replan_city(db, world, city, catalog)
    assert state.plan is not None
    civilian_target = state.plan.food_need * state.reserve_hours * state.speed * Q
    protected_food = max(0, civilian_target - state.plan.buffers["food"].remaining)
    balances = {r: db.get(Balance, (world.id, city.id, r)) for r in plan.costs}
    if (state.stocks["food"] - protected_food < plan.costs["food"] * Q
            or any(b is None or b.amount < plan.costs[r] for r, b in balances.items())):
        raise HTTPException(409, "mission_insufficient_supplies")
    mission_id = uuid5(world.id, kind+":" + str(account_id) + ":" + str(key))
    for resource, cost in plan.costs.items():
        balance = balances[resource]
        assert balance is not None
        balance.amount -= cost
        if cost:
            db.add(Ledger(world_id=world.id, city_id=city.id, resource=resource, delta=-cost,
                reason="mission_supply_reservation", correlation_id=mission_id, game_us=started))
    payload = (escort_adapter.dump_python(plan, mode="json") if isinstance(plan, EscortPlan)
               else plan_adapter.dump_python(plan, mode="json"))
    mission = Mission(id=mission_id, world_id=world.id, city_id=city.id, account_id=account_id, army_id=army.id,
        catalog_id=world.catalog_id, kind=kind, status="outbound", started_us=started, settled_us=started,camp_id=camp_id,
        due_us=started + plan.durations_us[0], step=0, plan=payload, plan_hash=fingerprint(payload),
        supplies=initial_supplies(plan), returned={},boss_reward_id=boss_reward_id)
    from app.logistics.routing import stamp
    mission.operation = stamp(db, world, city, catalog, plan, mission.plan_hash, started)
    db.add(mission)
    db.flush()
    replan_city(db, world, city, catalog)
    return mission


def dispatch(db: Session, world: World, account_id: UUID, key: UUID, body: DispatchScout | DispatchExpedition | DispatchBossClaim) -> CommandResult:
    city, catalog, now = prepare(db, world, account_id, body)
    camp=None
    reward=None
    if isinstance(body,DispatchBossClaim):
        reward,camp = own_reward(db,world,account_id,body.reward_id,game_time(world_clock(db,world),now))
        body=DispatchScout(army_id=body.army_id,x=camp.x,y=camp.y,expected_revision=body.expected_revision)
    if isinstance(body,DispatchExpedition):
        if catalog.npc is None:
            raise HTTPException(409,"npc_not_active")
        camp=known_camp(db,world,account_id,body.camp_id)
        body=DispatchScout(army_id=body.army_id,x=camp.x,y=camp.y,expected_revision=body.expected_revision)
    started = game_time(world_clock(db, world), now)
    plan = quoted_plan(db, world, city, catalog, body, started)
    if reward is not None and started+sum(plan.durations_us[:plan.turn_index])>=reward.expires_us:
        raise HTTPException(409,"boss_claim_too_late")
    army = own_army(db, city, body.army_id)
    kind = "boss_claim" if reward else "expedition" if camp else "scout"
    mission = launch(db, world, city, catalog, account_id, army, key, plan, started, kind=kind,
        camp_id=camp.id if camp else None, boss_reward_id=reward.id if reward else None)
    clock = world_clock(db, world)
    clock.revision += 1
    notify(db, city, clock, "mission_dispatched", mission.id)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now), result={"mission_id": str(mission.id)})


def mission_view(mission: Mission, army: Army, now_us: int) -> MissionView:
    from app.commanders.loot_persistence import read as equipment_cargo
    plan = decode(mission)
    original = dispatch_plan(mission) if mission.return_plan else plan
    at = plan.points[mission.step]
    target = original.points[original.turn_index]
    until = max(mission.settled_us, min(now_us, mission.due_us))
    stock=stock_state(mission,plan)
    supplies = mission.supplies if mission.status == "completed" else consume_carried(stock,mission.supplies,until-mission.settled_us)
    eta=mission.due_us+sum(plan.durations_us[mission.step+1:])*(2 if stock.slow else 1)
    if mission.status=="completed":
        eta=mission.settled_us
    from app.diplomacy.patrols import waiting as patrol_waiting
    patrol = mission.status != 'completed' and patrol_waiting(mission, plan)
    from app.diplomacy.reinforcements import waiting as reinforcement_waiting
    stationed = mission.status != 'completed' and reinforcement_waiting(mission, plan)
    from app.logistics.disruption import waiting_since
    rail_wait = waiting_since(mission) if plan.algorithm == 'rail-travel-1' and mission.status != 'completed' else None
    return MissionView(id=mission.id, army_id=army.id, army_name=army.name, kind=mission.kind, status=mission.status,
        escort_phase=(None if mission.kind != 'escort' else
            'completed' if mission.status == 'completed' else
            'returning' if mission.status == 'returning' else
            'approach' if mission.step < original.turn_index else 'following'),
        target=Position(x=target[0], y=target[1]), position=Position(x=at[0], y=at[1]), started_us=mission.started_us,
        next_due_us=mission.due_us, return_us=None if rail_wait is not None or patrol or stationed else eta, observed_us=until,
        patrolling=patrol,
        step=mission.step, total_steps=len(plan.durations_us), catching_up=mission.status != "completed" and mission.due_us <= now_us,
        supplies_milli={r: amount // Q for r, amount in supplies.items()}, reserved_milli=original.costs,
        returned_milli={r: amount // Q for r, amount in mission.returned.items()},battle_id=mission.battle_id,outcome=mission.outcome,
        carried_loot_milli=mission.loot,delivered_loot_milli={r:a//Q for r,a in mission.delivered.items()},
        abandoned_milli={r:a//Q for r,a in stock.abandoned.items()},
        recall_requested_us=mission.recall_requested_us, recalled_us=mission.recalled_us,
        outpost_id=mission.outpost_id, personnel=mission.personnel,
        lost_personnel=mission.lost_personnel,cargo_reason=mission.cargo_reason, modifiers=original.modifiers,
        equipment_cargo=equipment_cargo(mission),
        rail_blocked=rail_wait is not None, rail_wait_since_us=rail_wait,
        supply_shortage=stock.slow or stock.hungry_us>0 or bool(stock.food_rate and supplies["food"]==0))
