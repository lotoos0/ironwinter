"""Real stationary deliveries; explicit content/initial force/geometry/shortage boundaries."""
from uuid import UUID, uuid4, uuid5

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.cities.models import City, Ledger
from app.database import sessions
from app.diplomacy.interception_dispatch import dispatch
from app.diplomacy.interception_models import InterceptionOrder
from app.diplomacy.interception_battles import InterceptionBattle
from app.combat.models import Battle
from app.diplomacy.patrol_models import InterceptionPatrol
from app.economy.engine import FACTOR, INVENTORY_DENOMINATOR as Q
from app.economy.kernel import replan_city
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import save_stock, stock_state
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.geography import region
from app.logistics.supply_models import SupplyDelivery
from app.military.models import Army, UnitLedger, UnitStack
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from app.exploration.mission_service import quoted_plan
from app.exploration.mission_schemas import DispatchScout
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_city_attack_progression import owned_army
from tests.test_field_supply_api import params
from tests.test_interception_dispatch import setup
from tests.test_interception_runtime import complete


def waiting_patrol(operator, owner, enemy, *, couriers=1, vehicle=False, encounter=False, late_id=False):
    wid, cid, _, actor, body = setup(operator, owner, enemy)
    armies = [UUID(owned_army(owner, wid, body.army_id, 1, 'Patrol courier '+str(i))) for i in range(couriers)]
    with sessions.begin() as db:
        world = db.get(World, wid)
        if vehicle:
            db.add(UnitStack(world_id=wid, army_id=body.army_id, unit='snowcrawler', count=1, wound_milli=0))
            db.flush()
            db.add(UnitLedger(world_id=wid, army_id=body.army_id, unit='snowcrawler', delta=1,
                reason='patrol_vehicle_fixture', correlation_id=uuid4(), game_us=0))
            replan_city(db, world, db.get(City, cid), world_catalog(db, world))
        target = db.get(Mission, body.target_mission_id)
        route = decode(target).points
        home = db.get(CityPosition, (wid, cid))
        point = next((x, y) for x in range(home.x-1, home.x+2) for y in range(home.y-1, home.y+2)
            if 0 <= x < 256 and 0 <= y < 256 and (x, y) != (home.x, home.y) and (x, y) not in route)
        if encounter:
            point = route[2]
            home.x, home.y = point[0], point[1]+1
            db.get(City, cid).region = region((home.x, home.y))
        key = uuid4()
        while late_id and uuid5(wid, 'intercept:'+str(actor)+':'+str(key)).int < 2**127:
            key = uuid4()
        sent = dispatch(db, world, actor, key, body.model_copy(update={
            'x': point[0], 'y': point[1], 'patrol_seconds': 3600}))
        mid = UUID(sent.result['mission_id'])
        plan = decode(db.get(Mission, mid))
        arrival = sum(plan.durations_us[:plan.turn_index])
    at(wid, arrival)
    return wid, cid, mid, armies


def empty(wid, mid, resources=('food',)):
    with sessions.begin() as db:
        mission = db.get(Mission, mid)
        stock = stock_state(mission, decode(mission))
        carried = dict(mission.supplies)
        for resource in resources:
            stock.abandoned[resource] = stock.abandoned.get(resource, 0)+carried[resource]
            carried[resource] = 0
        mission.supplies = carried
        save_stock(mission, stock)


def quote(owner, wid, target, courier, goods=None):
    response = owner.get(f'/api/v1/worlds/{wid}/missions/supply-quote', params=params(target, courier, goods))
    assert response.status_code == 200, response.text
    return response.json()


def send(owner, wid, target, courier, goods=None, key=None):
    response = command(owner, f'/{wid}/missions/supply', {'recipient_id': str(target), 'army_id': str(courier),
        'goods': goods or {'food': 1000}}, key)
    assert response.status_code == 200, response.text
    return UUID(response.json()['result']['mission_id'])


@pytest.mark.parametrize('vehicle', [False, True])
def test_actual_stationary_handover_pays_once_keeps_tile_and_deadline_and_restores_fuel_without_extending_wait(vehicle):
    with player(admin=True) as operator, player() as owner, player() as enemy:
        wid, cid, target, armies = waiting_patrol(operator, owner, enemy, vehicle=vehicle)
        goods = {'food': 1000, 'fuel': 1000} if vehicle else {'food': 1000}
        empty(wid, target, tuple(goods))
        with sessions() as db:
            mission, patrol = db.get(Mission, target), db.get(InterceptionPatrol, (wid, target))
            original = (mission.step, patrol.arrived_us, patrol.expires_us, mission.plan_hash)
            counters = (mission.due_us, db.get(WorldClock, wid).revision,
                db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid)))
        q = quote(owner, wid, target, armies[0], goods)
        assert q['recipient_phase'] == 'patrol' and q['patrol_expires_us'] == original[2]
        projected = next(m for m in owner.get(f'/api/v1/worlds/{wid}/missions').json() if m['id'] == str(target))
        assert projected['patrolling'] and projected['return_us'] is None
        assert q['recipient_step'] == original[0] and original[1] < q['meeting_us'] < original[2]
        assert enemy.get(f'/api/v1/worlds/{wid}/missions/supply-quote', params=params(target, armies[0], goods)).status_code == 404
        with sessions() as db:
            assert (db.get(Mission, target).due_us, db.get(WorldClock, wid).revision,
                db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid))) == counters
        key = uuid4()
        courier = send(owner, wid, target, armies[0], goods, key)
        projected = next(m for m in owner.get(f'/api/v1/worlds/{wid}/missions').json() if m['id'] == str(courier))
        assert not projected['patrolling']
        assert projected['field_supply']['recipient_phase'] == 'patrol'
        assert projected['field_supply']['patrol_expires_us'] == original[2]
        assert send(owner, wid, target, armies[0], goods, key) == courier
        with sessions() as db:
            row = db.get(SupplyDelivery, courier)
            assert row.recipient_phase == 'patrol'
            assert (row.patrol_arrived_us, row.patrol_expires_us) == original[1:3]
            assert db.get(Mission, target).due_us == q['meeting_us']
        at(wid, q['meeting_us'])
        with sessions() as db:
            mission, row = db.get(Mission, target), db.get(SupplyDelivery, courier)
            patrol = db.get(InterceptionPatrol, (wid, target))
            assert row.outcome == 'delivered' and row.accepted == goods
            assert mission.step == original[0] and mission.status == 'outbound' and not mission.return_plan
            assert mission.settled_us == q['meeting_us'] and mission.due_us == original[2]
            assert (patrol.arrived_us, patrol.expires_us, mission.plan_hash) == original[1:]
            assert mission.supplies['food'] == 1000*Q
            if vehicle:
                assert mission.supplies['fuel'] == 1000*Q and not stock_state(mission, decode(mission)).slow
            assert not db.get(Mission, courier).loot
            conserved = dict(mission.supplies)
        at(wid, q['meeting_us'])
        with sessions() as db:
            assert db.get(Mission, target).supplies == conserved
        complete(wid, target)
        complete(wid, courier)


@pytest.mark.parametrize('staggered', [False, True])
def test_multiple_stationary_meetings_wake_the_same_tile_without_losing_or_duplicating_delivery(staggered):
    with player(admin=True) as operator, player() as owner, player() as enemy:
        wid, _, target, armies = waiting_patrol(operator, owner, enemy, couriers=2)
        empty(wid, target)
        first_q = quote(owner, wid, target, armies[0])
        first = send(owner, wid, target, armies[0])
        with sessions() as db:
            now = db.get(WorldClock, wid).game_us
        if staggered:
            at(wid, now+1000000)
        second_q = quote(owner, wid, target, armies[1])
        second = send(owner, wid, target, armies[1])
        assert second_q['meeting_us']-first_q['meeting_us'] == (1000000 if staggered else 0)
        at(wid, first_q['meeting_us'])
        with sessions() as db:
            mission = db.get(Mission, target)
            first_food = mission.supplies['food']
            rate = stock_state(mission, decode(mission)).food_rate
            assert mission.due_us == (second_q['meeting_us'] if staggered else
                db.get(InterceptionPatrol, (wid, target)).expires_us)
            assert db.get(SupplyDelivery, first).outcome == 'delivered'
            assert db.get(SupplyDelivery, second).outcome == ('pending' if staggered else 'delivered')
        at(wid, second_q['meeting_us'])
        with sessions() as db:
            mission = db.get(Mission, target)
            elapsed = second_q['meeting_us']-first_q['meeting_us']
            assert mission.supplies['food'] == (first_food-rate*elapsed*FACTOR+1000*Q if staggered else 2000*Q)
            assert db.get(SupplyDelivery, second).accepted == {'food': 1000}
            assert mission.due_us == db.get(InterceptionPatrol, (wid, target)).expires_us
        for mid in (target, first, second):
            complete(wid, mid)


def test_courier_cannot_meet_at_or_after_patrol_expiry_and_quote_cannot_reserve_or_extend_window():
    with player(admin=True) as operator, player() as owner, player() as enemy:
        wid, _, target, armies = waiting_patrol(operator, owner, enemy)
        with sessions() as db:
            expiry = db.get(InterceptionPatrol, (wid, target)).expires_us
        at(wid, expiry-1)
        response = owner.get(f'/api/v1/worlds/{wid}/missions/supply-quote', params=params(target, armies[0]))
        assert response.status_code == 409 and response.json()['detail'] == 'field_supply_no_rendezvous'
        denied = command(owner, f'/{wid}/missions/supply', {'army_id': str(armies[0]),
            'recipient_id': str(target), 'goods': {'food': 1000}})
        assert denied.status_code == 409
        with sessions() as db:
            assert db.get(Army, armies[0]).status == 'stationed'
            assert db.get(Mission, target).due_us == expiry
            assert db.scalar(select(func.count()).select_from(SupplyDelivery).where(SupplyDelivery.world_id == wid)) == 0
        complete(wid, target)


def test_recalled_stationary_recipient_cannot_receive_ghost_supplies_and_courier_returns_goods():
    with player(admin=True) as operator, player() as owner, player() as enemy:
        wid, _, target, armies = waiting_patrol(operator, owner, enemy)
        q = quote(owner, wid, target, armies[0])
        courier = send(owner, wid, target, armies[0])
        recalled = command(owner, f'/{wid}/missions/{target}/recall', {})
        assert recalled.status_code == 200, recalled.text
        at(wid, q['meeting_us'])
        with sessions() as db:
            assert db.get(SupplyDelivery, courier).outcome == 'missed'
            assert db.get(Mission, courier).loot == {'food': 1000}
        complete(wid, target)
        complete(wid, courier)
        with sessions() as db:
            assert db.get(Mission, courier).delivered == {'food': 1000*Q}


def test_native_courier_phase_and_paid_window_are_immutable():
    with player(admin=True) as operator, player() as owner, player() as enemy:
        wid, _, target, armies = waiting_patrol(operator, owner, enemy)
        courier = send(owner, wid, target, armies[0])
        for values in ["recipient_phase='moving'", 'patrol_expires_us=patrol_expires_us+1', 'patrol_arrived_us=NULL']:
            with sessions() as db:
                with pytest.raises(DBAPIError, match='phase/window is immutable'):
                    db.execute(text('UPDATE supply_deliveries SET '+values+' WHERE mission_id=:m'), {'m': courier})
                db.rollback()
        complete(wid, target)
        complete(wid, courier)
        with sessions() as db:
            assert db.get(SupplyDelivery, courier).outcome == 'full'
            assert db.get(SupplyDelivery, courier).accepted == {}
            mission = db.get(Mission, courier)
            assert mission.delivered.get('food', 0)+stock_state(mission, decode(mission)).abandoned.get('food', 0) == 1000*Q


def test_actual_field_battle_before_handover_invalidates_stationary_phase_without_losing_courier_goods():
    with player(admin=True) as operator, player() as owner, player() as enemy:
        wid, _, target, armies = waiting_patrol(operator, owner, enemy, encounter=True)
        q = quote(owner, wid, target, armies[0])
        courier = send(owner, wid, target, armies[0])
        with sessions() as db:
            order = db.get(InterceptionOrder, (wid, target))
            moving = db.get(Mission, order.target_mission_id)
            enemy_arrival = moving.started_us+sum(decode(moving).durations_us[:2])
            assert db.get(WorldClock, wid).game_us < enemy_arrival <= q['meeting_us']
        at(wid, q['meeting_us'])
        with sessions() as db:
            assert db.get(InterceptionPatrol, (wid, target)).outcome == 'battle'
            assert db.get(SupplyDelivery, courier).outcome == 'missed'
            assert db.get(SupplyDelivery, courier).accepted == {}
            assert db.get(Mission, courier).loot == {'food': 1000}
        complete(wid, target)
        complete(wid, courier)


def test_same_time_hostile_arrival_cannot_miss_a_patrol_just_because_its_supply_wake_has_a_later_uuid():
    with player(admin=True) as operator, player() as owner, player() as enemy:
        wid, _, target, armies = waiting_patrol(operator, owner, enemy, late_id=True)
        empty(wid, target)
        q = quote(owner, wid, target, armies[0])
        courier = send(owner, wid, target, armies[0])
        with sessions() as db:
            tracked = db.get(InterceptionOrder, (wid, target))
            enemy_city = db.get(City, tracked.target_city_id)
            enemy_actor, enemy_id = enemy_city.account_id, enemy_city.id
            gid = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == enemy_id, Army.kind == 'garrison'))
        hostile_army = UUID(owned_army(enemy, wid, gid, 1, 'Same-time hostile approach'))
        with sessions() as db:
            world = db.get(World, wid)
            recipient = db.get(Mission, target)
            plan = decode(recipient)
            point = plan.points[recipient.step]
            now = db.get(WorldClock, wid).game_us
            natural = quoted_plan(db, world, db.get(City, enemy_id), world_catalog(db, world),
                DispatchScout(army_id=hostile_army, x=point[0], y=point[1]), now, patrol_seconds=0)
            departure = q['meeting_us']-sum(natural.durations_us[:natural.turn_index])
            assert departure >= now
        at(wid, departure)
        key = uuid4()
        while uuid5(wid, 'intercept:'+str(enemy_actor)+':'+str(key)).int >= target.int:
            key = uuid4()
        with sessions.begin() as db:
            from app.diplomacy.interception_dispatch import InterceptionCommand
            hostile = dispatch(db, db.get(World, wid), enemy_actor, key, InterceptionCommand(
                army_id=hostile_army, target_mission_id=target, x=point[0], y=point[1],
                patrol_seconds=0, expected_pair_revision=4, confirm_losses=True))
            hostile_id = UUID(hostile.result['mission_id'])
            assert hostile_id.int < target.int and db.get(Mission, hostile_id).due_us == q['meeting_us']
        at(wid, q['meeting_us'])
        with sessions() as db:
            encounter = db.get(InterceptionBattle, (wid, hostile_id))
            assert encounter is not None and db.get(Battle, encounter.attacker_battle_id).result['winner'] == 'defender'
            assert db.get(InterceptionPatrol, (wid, target)).closed_us is None
            assert db.get(SupplyDelivery, courier).outcome == 'delivered'
            assert db.get(Mission, target).supplies['food'] == 1000*Q
        complete(wid, target)
        complete(wid, courier)
