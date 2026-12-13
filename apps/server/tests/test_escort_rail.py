"""Internal train reservations with explicit source, force, track damage and clock fixtures."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.database import sessions
from app.diplomacy.escort_defense import present, defenders, provider_cities
from app.cities.models import City
from app.worlds.models import World
from app.diplomacy.escort_planning import reserve
from app.economy.kernel import replan_city
from app.exploration.mission_queue import apply_step, decode
from app.simulation.models import Outbox
from app.worker import process_world
from app.worlds.models import WorldClock
from app.exploration.missions import Mission
from app.logistics.disruption import waiting_since
from app.military.models import Army, UnitStack
from tests.test_city import command, player
from tests.test_relations_api import act, discover
from tests.test_city_attacks import at
from tests.test_escort_permissions import scenario, issue
from tests.test_interception_paid_air import finish
from tests.test_rail_disruption import damage
from tests.test_rail_permissions import consent
from tests.test_rail_shipments import context


def escort_phase(client, wid, mid, phase):
    response = client.get(f'/api/v1/worlds/{wid}/missions')
    assert response.status_code == 200
    trip = next(row for row in response.json() if row['id'] == str(mid))
    assert trip['kind'] == 'escort' and trip['escort_phase'] == phase
    assert not {'plan', 'convoy_army_id', 'convoy_account_id', 'convoy_plan_hash'} & trip.keys()
    return trip


def concurrent_meeting(wid, mid, convoy, due):
    with sessions.begin() as db:
        db.get(WorldClock, wid).game_us = due
        initial = [dict(db.get(Mission, m).supplies) for m in (convoy, mid)]

    def fail_after_flush(db, world, city, catalog, mission):
        apply_step(db, world, city, catalog, mission)
        if mission.id == mid:
            assert db.get(Mission, convoy).step == mission.step == 1
            raise RuntimeError('interrupted meeting')

    def events(db):
        return list(db.scalars(select(Outbox).where(Outbox.world_id == wid,
            Outbox.kind == 'escort_step', Outbox.payload['entity_id'].as_string() == str(mid))))

    with patch('app.exploration.mission_queue.apply_step', fail_after_flush):
        with pytest.raises(RuntimeError, match='interrupted meeting'):
            process_world(wid)
    with sessions() as db:
        assert not events(db)
        for m, stock in zip((convoy, mid), initial):
            trip = db.get(Mission, m)
            assert trip.step == 0 and trip.supplies == stock

    barrier = Barrier(2)

    def run(_):
        barrier.wait(timeout=10)
        process_world(wid)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(run, range(2)))
    process_world(wid)
    with sessions() as db:
        assert len(events(db)) == 1
        for m, stock in zip((convoy, mid), initial):
            trip = db.get(Mission, m)
            assert trip.step == 1 and trip.supplies['food'] < stock['food']


def checkpoint_unload(wid, convoy):
    from app.market.models import MarketOrder
    from app.npc.timeline import next_event, settle_events
    from app.worlds.service import world_catalog

    with sessions.begin() as db:
        arrival = db.get(Mission, convoy).due_us
        db.get(WorldClock, wid).game_us = arrival
        order_id = db.scalar(select(MarketOrder.id).where(MarketOrder.mission_id == convoy))
    for _ in range(32):
        with sessions.begin() as db:
            world = db.get(World, wid, with_for_update=True)
            catalog = world_catalog(db, world)
            event = next_event(db, world, catalog)
            assert event is not None and event.due_us <= arrival
            assert db.get(MarketOrder, order_id).phase == 'transit'
            if event.unload:
                assert event.entity.id == convoy and event.due_us == arrival
                break
            assert settle_events(db, world, catalog, arrival, event_limit=1)
    else:
        pytest.fail('Missing pending unload after checkpoint')
    for _ in range(2):
        process_world(wid)
        with sessions() as db:
            order = db.get(MarketOrder, order_id)
            assert order.phase == 'settled' and order.delivered_milli == order.quantity_milli
            assert order.seller_credits_milli == order.payment_milli and not order.buyer_refund_milli
            assert not db.get(Mission, convoy).loot


@pytest.mark.parametrize("action", ["repair", "revoke", "normal", "late_repair", "blocked_follow", "battle",
                                    "simultaneous", "ambush", "destination", "destination_ambush",
                                    "dual_ambush", "protected_ambush"])
def test_escort_train_physical_retry(action):
    with player() as owner, player() as provider:
        protected = action == 'protected_ambush'
        dual = protected or action == 'dual_ambush'
        encounter = action in {'simultaneous', 'ambush', 'destination', 'destination_ambush'} or dual
        wid, cid, pid, actor, convoy = scenario(owner, provider, retry_seconds=60 if action == 'repair' else None,
                                               grants=2 if dual else 1)
        extra = ()
        mid = None
        edge = None
        try:
            assert consent(owner, wid, pid).status_code == 200
            destination = action.startswith('destination')
            guard_city, guard_owner = (cid, owner) if destination or protected else (pid, provider)
            issue(wid, actor, convoy, guard_city)
            with sessions.begin() as db:
                world, city, catalog, now = context(db, wid, guard_city)
                army = Army(id=uuid4(), world_id=wid, city_id=guard_city, account_id=city.account_id,
                            name='Escort train', kind='field', status='stationed')
                db.add(army)
                db.flush()
                db.add(UnitStack(world_id=wid, army_id=army.id, unit='freight_train', count=1, wound_milli=0))
                db.flush()
                replan_city(db, world, city, catalog)
                army_id = army.id
            if action == 'battle' or encounter:
                from tests.test_interception_dispatch import acquire_equipped
                commander_id = acquire_equipped(guard_owner, wid, guard_city)
                assigned = command(guard_owner, f'/{wid}/commanders/change', {'commander_id': commander_id,
                    'action': 'assign', 'role': 'army', 'target_id': str(army_id)})
                assert assigned.status_code == 200, assigned.text
            with sessions.begin() as db:
                world, city, catalog, now = context(db, wid, guard_city)
                trip = reserve(db, world, city, army_id, convoy, now, uuid4())
                plan = decode(trip)
                due = trip.due_us
                identifier = trip.id
            mid = identifier
            assert plan.algorithm == 'rail-travel-1'
            if dual:
                from tests.test_escort_courier import force
                other_city = pid if protected else cid
                issue(wid, actor, convoy, other_city)
                with sessions.begin() as db:
                    world, city, catalog, now = context(db, wid, other_city)
                    guard = force(db, world, city, catalog, 'freight_train', 1)
                    extra = (reserve(db, world, city, guard, convoy, now, uuid4()).id,)
            if encounter:
                if destination:
                    assert plan.follow_end > 2
                    at(wid, due)
                    with sessions() as db:
                        due = db.get(Mission, convoy).due_us
                        assert db.get(Mission, mid).due_us == due
                with player() as attacker:
                    joined = command(attacker, f'/{wid}/join', {'city_name':'Field rival', 'faction':'foundry'})
                    rival = UUID(joined.json()['result']['city_id'])
                    discover(wid, provider, rival)
                    if not protected:
                        assert act(provider, wid, rival, 'declare_war', 0).status_code == 200
                    verify_interception(wid, cid, pid, rival, owner, provider, attacker, convoy, mid, due,
                                        UUID(commander_id), simultaneous=True, ambush=action.endswith('ambush'),
                                        destination=destination, extra=extra, protected=protected)
                return
            if action == 'normal':
                escort_phase(provider, wid, mid, 'approach')
                foreign = owner.get(f'/api/v1/worlds/{wid}/missions')
                assert foreign.status_code == 200 and str(mid) not in foreign.text
                concurrent_meeting(wid, mid, convoy, due)
                escort_phase(provider, wid, mid, 'following')
                checkpoint_unload(wid, convoy)
            elif action in {'blocked_follow', 'battle'}:
                assert plan.follow_end > plan.turn_index == 1
                at(wid, due)
                with sessions() as db:
                    escort = db.get(Mission, mid)
                    carrier = db.get(Mission, convoy)
                    assert escort.step == carrier.step == 1
                    assert plan.points[1] == decode(carrier).points[1]
                    assert escort.status == 'outbound'
                    world = db.get(World, wid)
                    city = db.get(City, pid)
                    assert present(db, world, carrier, due) == [(city, escort)]
                    assert list(db.scalars(provider_cities(world, convoy, plan.points[1], due))) == [pid]
                    assert not db.scalar(provider_cities(world, convoy, plan.points[0], due))
                    assert not db.scalar(provider_cities(world, convoy, plan.points[1], escort.due_us))
                    assert not defenders(db, world, catalog, city, carrier, due)
                    assert not present(db, world, carrier, min(carrier.due_us, escort.due_us))
                    boundary = escort.due_us
                with player() as attacker:
                    joined = command(attacker, f'/{wid}/join', {'city_name':'Field rival', 'faction':'foundry'})
                    assert joined.status_code == 200, joined.text
                    rival = UUID(joined.json()['result']['city_id'])
                    discover(wid, provider, rival)
                    with sessions() as db:
                        assert not defenders(db, db.get(World, wid), catalog,
                            db.get(City, rival), db.get(Mission, convoy), due)
                    war = act(provider, wid, rival, 'declare_war', 0)
                    assert war.status_code == 200, war.text
                    with sessions() as db:
                        world = db.get(World, wid)
                        carrier = db.get(Mission, convoy)
                        enemy = db.get(City, rival)
                        admitted = defenders(db, world, catalog, enemy, carrier, due)
                        assert admitted == [(db.get(City, pid), db.get(Mission, mid))]
                        if action == 'blocked_follow':
                            verify_field_simulation(db, world, catalog, enemy, carrier, admitted, due)
                    if action == 'battle':
                        verify_interception(wid, cid, pid, rival, owner, provider, attacker, convoy, mid, due,
                                            UUID(commander_id))
                        return
                edge = plan.points[1:3]
                damage(wid, pid, *edge, 0)
                at(wid, boundary)
                blocked = escort_phase(provider, wid, mid, 'following')
                assert blocked['rail_blocked'] and blocked['return_us'] is None
                with sessions() as db:
                    escort = db.get(Mission, mid)
                    assert escort.step == 1 and waiting_since(escort) == boundary
                    assert db.get(Mission, convoy).step == 1
                    retry = escort.due_us
                issue(wid, actor, convoy, pid, False)
                with sessions() as db:
                    assert not present(db, db.get(World, wid), db.get(Mission, convoy), boundary)
                at(wid, retry)
                assert escort_phase(provider, wid, mid, 'returning')['outcome'] == 'escort_unavailable'
                with sessions() as db:
                    escort = db.get(Mission, mid)
                    assert escort.status == 'returning' and escort.recalled_us is None
                    assert escort.outcome == 'escort_unavailable'
                    assert decode(escort).points == (plan.points[1], plan.points[0])
                    blocked_return = escort.due_us
                at(wid, blocked_return)
                with sessions() as db:
                    escort = db.get(Mission, mid)
                    assert escort.step == 0 and waiting_since(escort) == blocked_return
                    resume = escort.due_us
                damage(wid, pid, *edge, 1000)
                at(wid, resume)
                with sessions() as db:
                    escort = db.get(Mission, mid)
                    assert escort.step == 0 and waiting_since(escort) is None
                    assert escort.due_us >= resume + decode(escort).durations_us[0]
            else:
                edge = plan.points[:2]
                damage(wid, pid, *edge, 0)
                at(wid, due)
                with sessions() as db:
                    trip = db.get(Mission, mid)
                    assert trip.step == 0 and waiting_since(trip) == due
                    retry = trip.due_us
                    stock = trip.supplies['food']
                if action == 'revoke':
                    issue(wid, actor, convoy, pid, False)
                else:
                    damage(wid, pid, *edge, 1000)
                at(wid, retry)
                with sessions() as db:
                    trip = db.get(Mission, mid)
                    assert waiting_since(trip) is None and trip.step == 0
                    if action == 'repair':
                        assert trip.due_us >= retry + plan.durations_us[0]
                        assert trip.supplies['food'] < stock
                    else:
                        if action == 'late_repair':
                            assert db.get(Mission, convoy).status == 'completed'
                        assert trip.status == 'completed' and trip.outcome == 'escort_unavailable'
                        assert trip.recalled_us is None
            finish(wid, mid)
            if action == 'normal':
                assert escort_phase(provider, wid, mid, 'completed')['outcome'] == 'escorted'
            with sessions() as db:
                trip = db.get(Mission, mid)
                assert decode(trip).points[trip.step] == plan.points[0]
                if action == 'normal':
                    assert trip.outcome == 'escorted'
        finally:
            if edge:
                damage(wid, pid, *edge, 1000)
            if mid:
                finish(wid, mid)
            for other in extra:
                finish(wid, other)
            finish(wid, convoy)


def recover_battle(wid, intercept, convoy, mid, arrival, extra=(), protected=False):
    from app.combat.models import Battle
    from app.commanders.custody_models import CommanderCapture
    from app.diplomacy.field_encounter import resolve
    from app.diplomacy.interception_battles import InterceptionBattle
    from app.market.models import MarketOrder

    def frame(db):
        return [(m.id, m.step, m.status, m.settled_us, m.due_us, dict(m.supplies), dict(m.loot))
                for m in (db.get(Mission, key) for key in (intercept, convoy, mid, *extra))]

    def reports(db):
        return list(db.execute(select(Battle.id, Battle.result_hash).where(
            Battle.world_id == wid).order_by(Battle.id)))

    def captures(db):
        return list(db.scalars(select(CommanderCapture.id).where(CommanderCapture.world_id == wid)))

    with sessions.begin() as db:
        db.get(WorldClock, wid).game_us = arrival
        initial = frame(db)
        order_id = db.scalar(select(MarketOrder.id).where(MarketOrder.mission_id == convoy))
        assert db.get(MarketOrder, order_id).phase == 'transit'
    expected = []

    def interrupt(db, *args, **kwargs):
        assert resolve(db, *args, **kwargs)
        assert db.get(MarketOrder, order_id).phase == 'settled'
        assert len(captures(db)) == 1
        expected.extend(reports(db))
        assert len(expected) == 3 + len(extra) - int(protected)
        raise RuntimeError('interrupted after field settlement')

    with patch('app.diplomacy.field_encounter.resolve', interrupt):
        with pytest.raises(RuntimeError, match='interrupted after field settlement'):
            process_world(wid)
    with sessions() as db:
        assert frame(db) == initial and not reports(db) and not captures(db)
        assert db.get(MarketOrder, order_id).phase == 'transit'
        assert db.get(InterceptionBattle, (wid, intercept)) is None

    barrier = Barrier(2)

    def retry(_):
        barrier.wait(timeout=10)
        process_world(wid)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(retry, range(2)))
    process_world(wid)
    with sessions() as db:
        assert reports(db) == expected and len(captures(db)) == 1
        receipt = db.get(InterceptionBattle, (wid, intercept))
        order = db.get(MarketOrder, order_id)
        assert order.phase == 'settled' and order.delivered_milli == order.seller_credits_milli == 0
        assert order.buyer_refund_milli == order.payment_milli
        assert db.get(Mission, intercept).loot == receipt.loot == {'steel': order.quantity_milli}
        assert not db.get(Mission, convoy).loot and not db.get(Mission, mid).loot
    return order_id


def verify_interception(wid, cid, pid, rival, owner, provider, attacker, convoy, mid, due, commander_id,
                        *, simultaneous=False, ambush=False, destination=False, extra=(), protected=False):
    from app.diplomacy.interception_dispatch import InterceptionCommand, dispatch
    from app.diplomacy.interception_battles import FieldParticipant
    from app.exploration.models import CityPosition
    from app.exploration.geography import region
    from app.combat.models import Battle

    discover(wid, owner, rival)
    war = act(owner, wid, rival, 'declare_war', 0)
    assert war.status_code == 200, war.text
    with sessions.begin() as db:
        world, city, catalog, now = context(db, wid, rival)
        carrier = db.get(Mission, convoy)
        x, y = decode(carrier).points[decode(carrier).turn_index if destination else 1]
        # Explicit geometry, force and delayed-leg boundaries for this encounter.
        pos = db.get(CityPosition, (wid, rival))
        pos.x, pos.y = x, y + (1 if y < 128 else -1)
        city.region = region((pos.x, pos.y))
        carrier.due_us = db.get(Mission, mid).due_us = due + 600_000_000
        army = Army(id=uuid4(), world_id=wid, city_id=rival, account_id=city.account_id,
                    name='Interceptor', kind='field', status='stationed')
        db.add(army)
        db.flush()
        db.add(UnitStack(world_id=wid, army_id=army.id, unit='iron_grenadiers', count=45, wound_milli=0))
        db.flush()
        replan_city(db, world, city, catalog)
        sent = dispatch(db, world, city.account_id, uuid4(), InterceptionCommand(army_id=army.id,
            target_mission_id=convoy, x=x, y=y, patrol_seconds=600 if ambush else 0,
            expected_pair_revision=1, confirm_losses=True))
        intercept = UUID(sent.result['mission_id'])
        arrival = db.get(Mission, intercept).due_us
        if simultaneous:
            assert carrier.step == db.get(Mission, mid).step == int(destination)
            arrival = max(arrival, due) + (10_000_000 if ambush else 0)
            for identifier in ((convoy, mid, *extra) if ambush else (intercept, convoy, mid, *extra)):
                db.get(Mission, identifier).due_us = arrival
    if ambush:
        with sessions() as db:
            wake = db.get(Mission, intercept).due_us
        at(wid, wake)
        with sessions() as db:
            patrol = db.get(Mission, intercept)
            assert patrol.step == decode(patrol).turn_index and patrol.due_us > arrival
            assert db.get(Mission, convoy).step == db.get(Mission, mid).step == int(destination)
    order_id = recover_battle(wid, intercept, convoy, mid, arrival, extra, protected)
    if protected:
        from app.diplomacy.protection import party
        with sessions() as db:
            excluded = db.get(Mission, extra[0])
            assert excluded.step == 1 and excluded.settled_us == arrival
            assert decode(excluded).points[excluded.step] == (x, y)
            assert party(db, db.get(World, wid), db.get(City, pid), catalog).protection.active(arrival) == 'beginner'
            assert db.scalar(select(UnitStack.count).where(UnitStack.army_id == excluded.army_id)) == 1
            assert excluded.battle_id is None
    finish(wid, intercept)
    from app.market.models import MarketOrder
    from app.market.persistence import claim_payment
    from app.exploration.mission_stock import stock_state
    from app.economy.engine import INVENTORY_DENOMINATOR as Q
    with sessions.begin() as db:
        world, buyer, catalog, now = context(db, wid, pid)
        order = db.get(MarketOrder, order_id)
        trip = db.get(Mission, intercept)
        assert trip.delivered['steel'] + stock_state(trip, decode(trip)).abandoned.get('steel', 0) == order.quantity_milli * Q
        assert claim_payment(db, world, buyer, catalog, order, now) == order.payment_milli
        assert claim_payment(db, world, buyer, catalog, order, now) == 0
    with sessions() as db:
        reports = db.execute(select(Battle.city_id, Battle.id).join(FieldParticipant,
            FieldParticipant.battle_id == Battle.id).where(FieldParticipant.world_id == wid,
            FieldParticipant.mission_id == intercept)).all()
        assert len(reports) == 3 + len(extra) - int(protected)
        if extra:
            from app.military.models import UnitLedger
            participants = db.scalars(select(FieldParticipant).where(
                FieldParticipant.world_id == wid, FieldParticipant.mission_id == intercept)).all()
            assert {p.escort_id for p in participants if p.escort_id} == ({mid} if protected else {mid, *extra})
            for p in participants:
                if p.escort_id:
                    assert p.army_id == db.get(Mission, p.escort_id).army_id
                    assert list(db.scalars(select(UnitLedger.delta).where(UnitLedger.world_id == wid,
                        UnitLedger.army_id == p.army_id, UnitLedger.correlation_id == p.battle_id,
                        UnitLedger.unit == 'freight_train'))) == [-1]
        assert {city for city, _ in reports} == ({cid, rival} if destination or protected else {cid, pid, rival})
    for city_id, client in [(cid, owner), (pid, provider), (rival, attacker)]:
        for other, bid in reports:
            path = f'/api/v1/worlds/{wid}/reports/{bid}'
            detail = client.get(path)
            replay = client.get(path + '/replay')
            if other == city_id:
                assert detail.status_code == 200 and detail.json()['version'] == 2
                assert replay.json()['matches']
            else:
                assert detail.status_code == replay.status_code == 404
    if destination or protected:
        return
    reports = dict(reports)
    from app.commanders.custody_models import CommanderCapture
    from app.commanders.models import Commander
    with sessions() as db:
        capture = db.scalar(select(CommanderCapture).where(CommanderCapture.world_id == wid,
            CommanderCapture.commander_id == commander_id))
        assert capture is not None, db.get(Battle, reports[pid]).effects
        assert capture.field_mission_id == intercept and capture.captor_city_id == rival
        assert capture.losing_battle_id == reports[pid] and capture.winning_battle_id == reports[rival]
        assert db.get(Commander, commander_id).condition == 'captured'
        body = {'capture_id': str(capture.id), 'action': 'ransom', 'confirm': True}
        ransom = capture.ransom_quantity
    from tests.test_capture_release import totals
    assert owner.get(f'/api/v1/worlds/{wid}/commanders/captures').json() == []
    assert command(owner, f'/{wid}/commanders/captures/resolve', body).status_code == 404
    # Finish accrued production before measuring only the same-time transfer.
    with sessions.begin() as db:
        for participant in (pid, rival):
            context(db, wid, participant)
    before = totals(wid, [pid, rival])
    key = uuid4()
    paid = command(provider, f'/{wid}/commanders/captures/resolve', body, key)
    assert paid.status_code == 200, paid.text
    assert command(provider, f'/{wid}/commanders/captures/resolve', body, key).json() == paid.json()
    after = totals(wid, [pid, rival])
    assert before[pid] - after[pid] == after[rival] - before[rival] == ransom * Q
    with sessions() as db:
        assert db.get(Commander, commander_id).condition == 'ready'


def verify_field_simulation(db, world, catalog, enemy, carrier, admitted, due):
    """Actual trains against a rollback-only attacker and environment fixture."""
    from app.combat.coalition import Formation
    from app.combat.coalition_snapshot import replay, restore_snapshot, snapshot_adapter
    from app.combat.engine import Environment, Side, Stack
    from app.combat.snapshot import fingerprint
    from app.diplomacy.field_formations import apply_field_effects, escorted_battle, formation
    from app.exploration.mission_stock import stock_state

    def owned(city, trip):
        return formation(db, world, catalog, city, trip, stock_state(trip, decode(trip)), due)

    attack = Formation(uuid4(), enemy.id, enemy.account_id,
                       Side((Stack('unit:frost_riflemen', 'frost_riflemen', 20),)))
    primary = owned(db.get(City, carrier.city_id), carrier)
    escorts = tuple(owned(city, trip) for city, trip in admitted)
    snapshot, result = escorted_battle(world, catalog, 42, Environment('frozen_plains', -20),
                                       attack, primary, escorts)
    assert {f.initial.army_id for f in result.defenders} == {primary.army_id, escorts[0].army_id}
    payload = snapshot_adapter.dump_python(snapshot, mode='json')
    assert replay(restore_snapshot(payload, fingerprint(payload)), result)
    with db.begin_nested() as trial:
        db.add(Army(id=attack.army_id, world_id=world.id, city_id=enemy.id,
                    account_id=enemy.account_id, name='Field fixture', kind='field', status='deployed'))
        db.flush()
        db.add(UnitStack(world_id=world.id, army_id=attack.army_id, unit='frost_riflemen',
                         count=20, wound_milli=0))
        db.flush()
        from app.diplomacy.field_reports import write_reports
        from app.combat.models import Battle, BattleRound
        from app.combat.coalition_snapshot import result_adapter
        encounter = uuid4()
        effects = apply_field_effects(db, world, catalog, encounter, snapshot, result, due)
        reports = write_reports(db, world, encounter, due, snapshot, result, effects)
        ids = [r.id for r in reports.values()]
        db.expire_all()
        full = result_adapter.dump_python(result, mode='json', exclude_none=True)
        phases = list(db.scalars(select(BattleRound).where(BattleRound.battle_id.in_(ids))
                                 .order_by(BattleRound.sequence)))
        assert [p.payload for p in phases] == full['rounds']
        assert {p.battle_id for p in phases} == {reports[primary.army_id].id}
        # Native receipt insertion needs a dispatched interceptor. Exercise the
        # decoder with explicit receipt/binding fixtures and reloaded reports.
        from app.diplomacy.field_reports import restore_owned
        from app.diplomacy.interception_battles import FieldEncounter, FieldParticipant, InterceptionBattle
        frozen = snapshot_adapter.dump_python(snapshot, mode='json', exclude_none=True)
        shared = FieldEncounter(world_id=world.id, mission_id=encounter, snapshot=frozen,
            snapshot_hash=fingerprint(frozen), result={k:v for k,v in full.items() if k != 'rounds'},
            result_hash=fingerprint({'result': full, 'effects': {}}))
        receipt = InterceptionBattle(world_id=world.id, mission_id=encounter, catalog_id=world.catalog_id,
            settled_us=due, attacker_battle_id=reports[attack.army_id].id,
            defender_battle_id=reports[primary.army_id].id)
        members = [FieldParticipant(world_id=world.id, mission_id=encounter, army_id=army,
            battle_id=report.id, escort_id=admitted[0][1].id if army == escorts[0].army_id else None)
            for army, report in reports.items()]
        with pytest.raises(RuntimeError, match='Incomplete field participants'):
            restore_owned(reports[primary.army_id], shared, receipt, members[:-1], phases)
        with pytest.raises(RuntimeError, match='Incomplete field rounds'):
            restore_owned(reports[primary.army_id], shared, receipt, members, phases[1:])
        for force in (*snapshot.attackers, *snapshot.defenders):
            report = reports[force.army_id]
            restored = restore_owned(report, shared, receipt, members, phases)
            assert replay(restored.snapshot, restored.result)
            assert (report.city_id, report.account_id) == (force.city_id, force.account_id)
            assert report.effects == effects[force.army_id]
            assert report.result_hash == fingerprint({'result': full, 'effects': report.effects})
        assert set(effects) == {attack.army_id, primary.army_id, escorts[0].army_id}
        assert any(e['units_lost'] for e in effects.values())
        for row in (*result.attackers, *result.defenders):
            army = row.initial.army_id
            assert effects[army]['damage_dealt_milli'] == row.damage_dealt_milli
            for stack in row.survivors:
                actual = db.scalar(select(UnitStack).where(UnitStack.army_id == army,
                                                           UnitStack.unit == stack.unit))
                assert (actual.count, actual.wound_milli) == (stack.count, stack.wound_milli)
        trial.rollback()
    assert db.get(Army, attack.army_id) is None
    assert not db.scalar(select(Battle.id).where(Battle.id.in_(ids)))
    assert not db.scalar(select(BattleRound.battle_id).where(BattleRound.battle_id.in_(ids)))
    for train in (primary, *escorts):
        assert db.scalar(select(UnitStack.count).where(UnitStack.army_id == train.army_id)) == 1
