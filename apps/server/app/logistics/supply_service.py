"""Validated physical field couriers on the existing authenticated world transaction."""
from datetime import UTC, datetime
from uuid import UUID, uuid5

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.cities.models import City
from app.cities.service import notify, own_city, world_clock
from app.combat.snapshot import fingerprint
from app.content import Catalog
from app.diplomacy import supply_permissions
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.kernel import replan_city
from app.exploration.mission_queue import decode, plan_adapter
from app.exploration.mission_schemas import DispatchScout, FieldSupplyView
from app.exploration.mission_service import quoted_plan
from app.exploration.mission_stock import stock_state
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.provisions import consume_carried
from app.exploration.schemas import Position
from app.exploration.travel import TravelPlan, initial_supplies
from app.logistics.disruption import waiting_since
from app.logistics.routing import stamp
from app.logistics.supply import Arrival, Rendezvous, rendezvous, validate_goods
from app.logistics.supply_models import SupplyDelivery
from app.logistics.supply_schemas import DispatchSupply, SupplyQuote
from app.logistics.patrol_supply import active_window, next_wake
from app.logistics import reinforcement_supply
from app.market.persistence import debit
from app.military.service import own_army, prepare
from app.simulation.clock import game_time
from app.worlds.models import World
from app.worlds.schemas import CommandResult
from app.worlds.service import clock_view, member, world_catalog


def view(row: SupplyDelivery) -> FieldSupplyView:
    return FieldSupplyView(recipient_id=row.recipient_id, recipient_step=row.recipient_step,
        recipient_phase='reinforcement' if row.recipient_phase == 'reinforcement' else
            'patrol' if row.recipient_phase == 'patrol' else 'moving', patrol_expires_us=row.patrol_expires_us,
        reinforcement_expires_us=row.reinforcement_expires_us,
        target=Position(x=row.x, y=row.y), meeting_us=row.meeting_us, goods_milli=row.goods,
        accepted_milli=row.accepted, outcome=row.outcome, settled_us=row.settled_us)


def recipient(db: Session, world: World, city: City, identifier: UUID) -> Mission:
    target = db.get(Mission, identifier)
    if target is None or target.world_id != world.id:
        raise HTTPException(404, 'mission_not_found')
    if (target.city_id, target.account_id) != (city.id, city.account_id) and not supply_permissions.allowed(
            db, world, target, city):
        raise HTTPException(404, 'mission_not_found')
    if target.status == 'completed' or target.kind == 'field_supply' or target.recall_requested_us is not None:
        raise HTTPException(409, 'field_supply_recipient_unavailable')
    if target.kind == 'reinforce':
        from app.diplomacy.reinforcements import owned
        owned(db, world, world_catalog(db, world), target)
    return target


def arrivals(target: Mission, catalog: Catalog) -> list[Arrival]:
    assert catalog.field_supply is not None
    plan = decode(target)
    if plan.algorithm == 'rail-travel-1' and waiting_since(target) is not None:
        assert catalog.rail is not None
        return [Arrival(target.step, plan.points[target.step], target.due_us+i*catalog.rail.blocked_retry_seconds*1000000)
            for i in range(catalog.field_supply.maximum_rendezvous_steps)]
    stock, carried = stock_state(target, plan), dict(target.supplies)
    at_us, previous = target.due_us, target.settled_us
    result = []
    end = plan.turn_index+1 if target.kind == 'intercept' and not target.return_plan else len(plan.points)-1
    if target.kind == 'reinforce' and not target.return_plan:
        # Arrival starts a stationary window, not the serialized nominal return
        # leg. Stationary handovers require their own frozen-window binding.
        end = plan.turn_index
    for step in range(target.step+1, min(end, target.step+1+catalog.field_supply.maximum_rendezvous_steps)):
        carried = consume_carried(stock, carried, at_us-previous)
        result.append(Arrival(step, plan.points[step], at_us))
        previous, at_us = at_us, at_us+plan.durations_us[step]*(2 if stock.slow else 1)
    return result


def planned(db: Session, world: World, city: City, catalog: Catalog, body: DispatchSupply,
            now_us: int) -> tuple[Mission, Rendezvous]:
    if catalog.field_supply is None:
        raise HTTPException(409, 'field_supply_not_active')
    target = recipient(db, world, city, body.recipient_id)
    if target.due_us <= now_us:
        raise HTTPException(409, 'catchup_pending')
    try:
        goods: dict[str, int] = {r: v for r, v in body.goods.items()}
        validate_goods(goods, catalog.field_supply.maximum_goods_milli)
    except ValueError as error:
        raise HTTPException(422, 'invalid_field_supply_goods') from error
    home = db.get(CityPosition, (world.id, city.id))
    if home is None:
        raise RuntimeError('Supply city has no physical position')
    candidates = [a for a in arrivals(target, catalog) if a.point != (home.x, home.y)]
    patrol = active_window(db, world, catalog, target)
    station = reinforcement_supply.active_window(db, world, catalog, target)
    stationary = patrol if patrol is not None else station
    if stationary is not None:
        from app.logistics.supply import Arrival
        point = decode(target).points[target.step]
        if point == (home.x, home.y):
            raise HTTPException(409, 'field_supply_no_rendezvous')
        natural = quoted_plan(db, world, city, catalog, DispatchScout(army_id=body.army_id, x=point[0], y=point[1]), now_us)
        meeting_us = now_us+sum(natural.durations_us[:natural.turn_index])
        candidates = [Arrival(target.step, point, meeting_us)] if (
            stationary.expires_us is not None and meeting_us < stationary.expires_us) else []

    def planner(point: tuple[int, int], at_us: int, maximum_wait_us: int) -> TravelPlan:
        try:
            return quoted_plan(db, world, city, catalog, DispatchScout(army_id=body.army_id, x=point[0], y=point[1]),
                now_us, meeting_us=at_us, maximum_wait_us=maximum_wait_us)
        except HTTPException as error:
            if error.detail in {'mission_cargo_capacity', 'rail_requires_tracks'}:
                raise ValueError('rendezvous_unreachable') from error
            raise

    try:
        return target, rendezvous(catalog.field_supply, candidates, now_us, goods, planner)
    except ValueError as error:
        if str(error) == 'field_supply_no_rendezvous':
            raise HTTPException(409, str(error)) from error
        raise


def quote(db: Session, world: World, owner: UUID, body: DispatchSupply) -> SupplyQuote:
    member(db, world.id, owner)
    city, catalog = own_city(db, world.id, owner), world_catalog(db, world)
    target, meeting = planned(db, world, city, catalog, body, game_time(world_clock(db, world), datetime.now(UTC)))
    plan, arrival = meeting.courier, meeting.recipient
    patrol = active_window(db, world, catalog, target)
    station = reinforcement_supply.active_window(db, world, catalog, target)
    return SupplyQuote(army_id=body.army_id, recipient_id=target.id, recipient_step=arrival.step,
        recipient_phase='reinforcement' if station is not None else 'patrol' if patrol is not None else 'moving',
        reinforcement_expires_us=station.expires_us if station is not None else None,
        patrol_expires_us=patrol.expires_us if patrol is not None else None,
        meeting_us=arrival.at_us, goods_milli={str(r): v for r, v in body.goods.items()}, target=Position(x=arrival.point[0], y=arrival.point[1]),
        duration_us=plan.duration_us, outward_us=sum(plan.durations_us[:plan.turn_index]), cost=plan.costs,
        cargo_milli=plan.cargo_milli, vision=plan.vision, speed=plan.speed, modifiers=plan.modifiers)


def dispatch(db: Session, world: World, owner: UUID, key: UUID, body: DispatchSupply) -> CommandResult:
    city, catalog, now = prepare(db, world, owner, body)
    clock = world_clock(db, world)
    started = game_time(clock, now)
    target, meeting = planned(db, world, city, catalog, body, started)
    plan, arrival = meeting.courier, meeting.recipient
    army = own_army(db, city, body.army_id)
    army.status = 'deployed'
    db.flush()
    state = replan_city(db, world, city, catalog)
    assert state.plan is not None
    protected = max(0, state.plan.food_need*state.reserve_hours*state.speed*Q-state.plan.buffers['food'].remaining)
    if state.stocks['food']-protected < (plan.costs['food']+body.goods.get('food', 0))*Q:
        raise HTTPException(409, 'mission_insufficient_supplies')
    identifier = uuid5(world.id, 'field-supply:'+str(owner)+':'+str(key))
    for resource in ('food', 'fuel'):
        amount = body.goods.get(resource, 0)+plan.costs[resource]
        if amount:
            debit(db, world, city, catalog, resource, amount, identifier, started, 'field_supply_reservation')
    payload = plan_adapter.dump_python(plan, mode='json')
    mission = Mission(id=identifier, world_id=world.id, city_id=city.id, account_id=owner,
        army_id=army.id, catalog_id=world.catalog_id, kind='field_supply', status='outbound',
        started_us=started, settled_us=started, due_us=started+plan.durations_us[0], step=0,
        plan=payload, plan_hash=fingerprint(payload), supplies=initial_supplies(plan), returned={},
        loot=dict(body.goods), cargo_reason='field_supply_return')
    mission.operation = stamp(db, world, city, catalog, plan, mission.plan_hash, started)
    db.add(mission)
    db.flush()
    station = reinforcement_supply.active_window(db, world, catalog, target)
    patrol = active_window(db, world, catalog, target)
    db.add(SupplyDelivery(mission_id=identifier, world_id=world.id, catalog_id=world.catalog_id,
        city_id=city.id, account_id=owner, recipient_id=target.id, recipient_city_id=target.city_id,
        permission_id=(permit.id if (permit := supply_permissions.grant(db, world, target, city)) else None),
        recipient_account_id=target.account_id, recipient_kind=target.kind, recipient_step=arrival.step,
        recipient_phase='reinforcement' if station is not None else
            'patrol' if patrol is not None else 'moving',
        reinforcement_arrived_us=station.arrived_us if station else None,
        reinforcement_expires_us=station.expires_us if station else None,
        patrol_arrived_us=patrol.arrived_us if patrol else None, patrol_expires_us=patrol.expires_us if patrol else None,
        recipient_plan_hash=target.return_plan_hash or target.plan_hash, x=arrival.point[0], y=arrival.point[1],
        meeting_us=arrival.at_us, goods=dict(body.goods), accepted={}, outcome='pending'))
    db.flush()
    if station is not None:
        target.due_us = reinforcement_supply.next_wake(db, world, target, station)
    elif patrol is not None:
        target.due_us = next_wake(db, world, target, patrol)
    replan_city(db, world, city, catalog)
    clock.revision += 1
    notify(db, city, clock, 'field_supply_dispatched', identifier)
    return CommandResult(world_id=world.id, clock=clock_view(clock, now), result={'mission_id': str(identifier)})
