"""Real arrived armies and checkpoint continuation; no combat result mock.

Clock boundaries and initial force/contact remain explicit source fixtures.
The queue-only NPC test rolls back an outbound-phase boundary fixture; it does
not claim a real NPC departure, resolved coalition fight or paid progression.
"""
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.cities.models import City, Ledger
from app.content import load_catalog
from app.database import sessions
from app.diplomacy.attack_arrival import settle_destination
from app.diplomacy.reinforcement_economy import settle_providers
from app.diplomacy.reinforcement_permissions import current
from app.economy.kernel import replan_city, settle_economy_timeline
from app.economy.models import EconomyCheckpoint
from app.exploration.geography import region
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.military.models import UnitLedger, UnitStack
from app.npc.raids import Raid
from app.npc.timeline import settle_events
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_interception_paid_air import finish
from tests.test_reinforcement_dispatch import scenario
from tests.test_reinforcement_permissions import change
from tests.test_reinforcement_runtime import launched, send
from tests.test_relations_api import act, discover


def physical(db, wid, mid):
    m = db.get(Mission, mid)
    return (m.step, m.due_us, m.settled_us, m.status, dict(m.supplies), m.plan_hash, m.return_plan_hash)


def add_force(wid, cid, client):
    response = command(client, f'/{wid}/armies', {'name': 'Defense economy initial force'})
    assert response.status_code == 200, response.text
    aid = UUID(response.json()['result']['army_id'])
    with sessions.begin() as db:
        world = db.scalar(select(World).where(World.id == wid).with_for_update())
        db.add(UnitStack(world_id=wid, army_id=aid, unit='frost_riflemen', count=5, wound_milli=0))
        db.flush()
        db.add(UnitLedger(world_id=wid, army_id=aid, unit='frost_riflemen', delta=5,
            reason='defense_force_fixture', correlation_id=uuid4(),
            game_us=db.get(WorldClock, wid).game_us))
        replan_city(db, world, db.get(City, cid), world_catalog(db, world))
    return aid


def relocate_new_city_near(wid, cid, neighbor):
    # Explicit source spawn-position boundary, before any army is dispatched.
    with sessions.begin() as db:
        world = db.scalar(select(World).where(World.id == wid).with_for_update())
        near = db.get(CityPosition, (wid, neighbor))
        occupied = {(p.x, p.y) for p in db.scalars(select(CityPosition).where(CityPosition.world_id == wid))}
        point = next((x, y) for x, y in [(near.x+1, near.y), (near.x-1, near.y),
            (near.x, near.y+1), (near.x, near.y-1)] if 0 <= x <= 255 and 0 <= y <= 255 and (x, y) not in occupied)
        position = db.get(CityPosition, (wid, cid))
        position.x, position.y = point
        city = db.get(City, cid)
        city.region = region(point)
        replan_city(db, world, city, world_catalog(db, world))


def test_provider_budget_resumes_actual_checkpoints_without_moving_or_charging_carried_supplies():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, _, body, _, _, mid, _, arrival = launched(operator, host, provider)
        at(wid, arrival)
        cut = arrival+3599000000
        with sessions.begin() as db:
            db.get(WorldClock, wid).game_us = cut
            world = db.get(World, wid)
            catalog, recipient = world_catalog(db, world), db.get(City, body.recipient_city_id)
            before = physical(db, wid, mid)
            host_checkpoint = db.get(EconomyCheckpoint, (wid, recipient.id)).settled_us
            checkpoint = db.get(EconomyCheckpoint, (wid, cid)).settled_us
            assert not settle_providers(db, world, catalog, recipient, arrival)
            assert settle_providers(db, world, catalog, recipient, cut, max_segments=0)
            assert db.get(EconomyCheckpoint, (wid, cid)).settled_us == checkpoint
            assert settle_providers(db, world, catalog, recipient, cut, max_segments=1)
            assert checkpoint < db.get(EconomyCheckpoint, (wid, cid)).settled_us < cut
            assert physical(db, wid, mid) == before
        for _ in range(32):
            with sessions.begin() as db:
                world = db.get(World, wid)
                pending = settle_providers(db, world, world_catalog(db, world),
                    db.get(City, body.recipient_city_id), cut, max_segments=1)
                assert physical(db, wid, mid) == before
            if not pending:
                break
        else:
            pytest.fail('Bounded reinforcement economy did not drain')
        with sessions.begin() as db:
            world = db.get(World, wid)
            ledger_count = db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid))
            assert db.get(EconomyCheckpoint, (wid, cid)).settled_us == cut
            assert db.get(EconomyCheckpoint, (wid, body.recipient_city_id)).settled_us == host_checkpoint
            assert not settle_providers(db, world, world_catalog(db, world), db.get(City, body.recipient_city_id), cut)
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid)) == ledger_count
        finish(wid, mid)


def test_pending_and_expired_windows_do_not_project_future_provider_participation():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, _, body, _, _, mid, _, arrival = launched(operator, host, provider)
        with sessions.begin() as db:
            world = db.get(World, wid)
            before = db.get(EconomyCheckpoint, (wid, cid)).settled_us
            assert not settle_providers(db, world, world_catalog(db, world), db.get(City, body.recipient_city_id), arrival-1)
            assert db.get(EconomyCheckpoint, (wid, cid)).settled_us == before
        at(wid, arrival)
        with sessions.begin() as db:
            world = db.get(World, wid)
            assert not settle_providers(db, world, world_catalog(db, world),
                db.get(City, body.recipient_city_id), arrival+3600000000)
            assert db.get(EconomyCheckpoint, (wid, cid)).settled_us == arrival
        finish(wid, mid)


def test_future_provider_checkpoint_rejects_rewind_without_moving_the_army():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, _, body, _, _, mid, _, arrival = launched(operator, host, provider)
        at(wid, arrival)
        with sessions() as db:
            world = db.get(World, wid)
            catalog = world_catalog(db, world)
            settle_economy_timeline(db, world, db.get(City, cid), catalog, arrival+200000000)
            before = physical(db, wid, mid)
            with pytest.raises(RuntimeError, match='crossed its defense economy boundary'):
                settle_providers(db, world, catalog, db.get(City, body.recipient_city_id), arrival+100000000)
            assert physical(db, wid, mid) == before
            db.rollback()
        finish(wid, mid)


def test_native_npc_queue_stops_before_fight_while_provider_budget_is_pending():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, _, body, _, _, mid, _, arrival = launched(operator, host, provider)
        at(wid, arrival)
        cut = arrival+3599000000
        with sessions() as db:
            world = db.get(World, wid)
            catalog, recipient = world_catalog(db, world), db.get(City, body.recipient_city_id)
            # Only queue-barrier fixture, all rolled back: no departure/plan or
            # result is claimed, and the handler must never be reached here.
            raid = db.scalar(select(Raid).where(Raid.world_id == wid, Raid.city_id == recipient.id))
            raid.phase, raid.due_us = 'outbound', cut
            db.flush()
            before = physical(db, wid, mid)
            assert settle_events(db, world, catalog, cut, max_segments=1)
            assert raid.changed_us < cut and raid.battle_id is None
            assert physical(db, wid, mid) == before
            # Calls first drain the host, then provider only partway. Stop at
            # that exact pending boundary, before unimplemented defense combat.
            for _ in range(8):
                assert settle_events(db, world, catalog, cut, max_segments=1)
                if db.get(EconomyCheckpoint, (wid, cid)).settled_us > arrival:
                    break
            else:
                pytest.fail('NPC queue did not reach provider catch-up')
            assert arrival < db.get(EconomyCheckpoint, (wid, cid)).settled_us < cut
            assert raid.changed_us < cut and raid.battle_id is None
            db.rollback()
        finish(wid, mid)


def test_city_attack_prearrival_drains_host_and_provider_under_one_shared_budget():
    with player(admin=True) as operator, player() as host, player() as provider, player() as enemy:
        wid, _, _, body, _, _, mid, _, arrival = launched(operator, host, provider)
        at(wid, arrival)
        joined = command(enemy, f'/{wid}/join', {'city_name': 'Defense boundary attacker', 'faction': 'foundry'})
        assert joined.status_code == 200, joined.text
        enemy_id = UUID(joined.json()['result']['city_id'])
        relocate_new_city_near(wid, enemy_id, body.recipient_city_id)
        discover(wid, host, enemy_id)
        discover(wid, enemy, body.recipient_city_id)
        assert act(host, wid, enemy_id, 'declare_war', 0).status_code == 200
        army = add_force(wid, enemy_id, enemy)
        attack = command(enemy, f'/{wid}/missions/city-attack', {'army_id': str(army),
            'target_city_id': str(body.recipient_city_id), 'expected_pair_revision': 1, 'confirm_losses': True})
        assert attack.status_code == 200, attack.text
        attack_id = UUID(attack.json()['result']['mission_id'])
        with sessions() as db:
            world = db.get(World, wid)
            catalog, trip = world_catalog(db, world), db.get(Mission, attack_id)
            assert decode(trip).turn_index == 1
            before, defender_before = physical(db, wid, attack_id), physical(db, wid, mid)
            assert settle_destination(db, world, catalog, trip, max_segments=1)
            for _ in range(16):
                if not settle_destination(db, world, catalog, trip, max_segments=1):
                    break
            else:
                pytest.fail('Actual city attack counterpart barrier did not drain')
            assert physical(db, wid, attack_id) == before and physical(db, wid, mid) == defender_before
            provider_id = db.get(Mission, mid).city_id
            assert db.get(EconomyCheckpoint, (wid, provider_id)).settled_us == trip.due_us
            assert db.get(EconomyCheckpoint, (wid, body.recipient_city_id)).settled_us == trip.due_us
            db.rollback()
        # Defense resolution is still guarded; recall the real accepted attack
        # before its next tile, then complete both real physical returns.
        recalled = command(enemy, f'/{wid}/missions/{attack_id}/recall', {})
        assert recalled.status_code == 200, recalled.text
        finish(wid, attack_id)
        finish(wid, mid)


@pytest.mark.parametrize('limiter', ['city', 'segments'])
def test_one_shared_budget_or_city_page_advances_only_actual_two_provider_cities(limiter):
    with player(admin=True) as operator, player() as host, player() as provider, player() as other:
        wid, cid, actor, body = scenario(operator, host, provider)
        joined = command(other, f'/{wid}/join', {'city_name': 'Second defense economy provider', 'faction': 'foundry'})
        assert joined.status_code == 200, joined.text
        other_id = UUID(joined.json()['result']['city_id'])
        relocate_new_city_near(wid, other_id, cid)
        discover(wid, host, other_id)
        aid = add_force(wid, other_id, other)
        change(wid, host, other_id)
        with sessions() as db:
            world = db.get(World, wid)
            other_actor = db.get(City, other_id).account_id
            permission = current(db, world, body.recipient_city_id, other_id).id
        sent = [send(wid, actor, body, uuid4()), send(wid, other_actor,
            body.model_copy(update={'army_id': aid, 'expected_permission_id': permission}), uuid4())]
        mids = [UUID(result.result['mission_id']) for result in sent]
        with sessions() as db:
            arrival = max(db.get(Mission, m).started_us+sum(decode(db.get(Mission, m)).durations_us[
                :decode(db.get(Mission, m)).turn_index]) for m in mids)
        at(wid, arrival)
        cut = arrival+123000000
        with sessions.begin() as db:
            db.get(WorldClock, wid).game_us = cut
            world, recipient = db.get(World, wid), db.get(City, body.recipient_city_id)
            catalog = world_catalog(db, world)
            before = {m: physical(db, wid, m) for m in mids}
            host_checkpoint = db.get(EconomyCheckpoint, (wid, recipient.id)).settled_us
            limits = {'city_limit': 1} if limiter == 'city' else {'max_segments': 1}
            assert settle_providers(db, world, catalog, recipient, cut, **limits)
            checkpoints = [db.get(EconomyCheckpoint, (wid, c)).settled_us for c in (cid, other_id)]
            assert sum(t == cut for t in checkpoints) == 1
            assert not settle_providers(db, world, catalog, recipient, cut, **limits)
            assert all(db.get(EconomyCheckpoint, (wid, c)).settled_us == cut for c in (cid, other_id))
            assert db.get(EconomyCheckpoint, (wid, recipient.id)).settled_us == host_checkpoint
            assert all(physical(db, wid, m) == before[m] for m in mids)
        for m in mids:
            finish(wid, m)


@pytest.mark.parametrize('budget', [-1, True, 1.5])
def test_invalid_budget_is_rejected_before_database_access(budget):
    with pytest.raises(ValueError, match='budget'):
        settle_providers(None, None, None, None, 0, max_segments=budget)


def test_legacy_catalog_gate_and_cross_world_recipient_fail_before_database_access():
    world = World(id=uuid4())
    recipient = City(world_id=world.id)
    catalog = load_catalog('city-combat-1')
    assert not settle_providers(None, world, catalog, recipient, 0)
    with pytest.raises(RuntimeError, match='Cross-world'):
        settle_providers(None, world, catalog, City(world_id=uuid4()), 0)
