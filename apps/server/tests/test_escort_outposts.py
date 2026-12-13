"""Internal catalog and guard fixture with a trained outpost carrier."""
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy import select

from app.cities.models import City
from app.content import Catalog, load_catalog
from app.database import sessions
from app.diplomacy.escort_planning import reserve
from app.diplomacy.interception_battles import FieldParticipant
from app.diplomacy.interception_dispatch import InterceptionCommand, dispatch
from app.exploration.geography import region
from app.exploration.models import CityPosition
from app.exploration.missions import Mission
from app.npc.timeline import next_event, settle_events
from app.outposts.models import Outpost, OutpostLedger
from app.worker import process_world
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_escort_courier import force
from tests.test_escort_permissions import issue
from tests.test_interception_paid_air import finish
from tests.test_outpost_founding import prepared, send
from tests.test_outpost_transfers import order, times
from tests.test_rail_shipments import context
from tests.test_relations_api import act, discover


def checkpoint(wid, mid, escort):
    arrival, _ = times(mid)
    with sessions.begin() as db:
        db.get(WorldClock, wid).game_us = arrival
    for _ in range(64):
        with sessions.begin() as db:
            world = db.get(World, wid, with_for_update=True)
            catalog = world_catalog(db, world)
            event = next_event(db, world, catalog)
            assert event and event.due_us <= arrival
            trip = db.get(Mission, mid)
            assert not trip.outcome
            if event.unload:
                assert event.entity.id == mid and event.due_us == arrival
                assert db.get(Mission, escort).settled_us == arrival
                assert not db.scalar(select(OutpostLedger.id).where(OutpostLedger.correlation_id == mid))
                if trip.kind == 'outpost_found':
                    assert trip.personnel > 0 and not trip.outpost_id
                break
            assert settle_events(db, world, catalog, arrival, event_limit=1)
    else:
        raise AssertionError('No outpost arrival after physical movements')


def setup(owner):
    data = load_catalog('interception-1').model_dump(exclude_unset=True)
    data['version'] = 'escort-outpost-fixture'
    data['escort'] = {'algorithm': 'escort-1', 'maximum_active_grants': 1}
    with patch('app.worlds.service.load_catalog', return_value=Catalog.model_validate(data)):
        wid, cid, carrier, body = prepared(owner, ruleset='interception-1')
    with sessions.begin() as db:
        world, city, catalog, _ = context(db, wid, cid)
        guard = force(db, world, city, catalog, 'supply_crawler', 1)
        actor = db.get(City, cid).account_id
    return wid, cid, carrier, body, guard, actor


def test_escorted_outpost_operations_survive_worker_checkpoints():
    with player(admin=True) as owner:
        wid, cid, carrier, body, guard, actor = setup(owner)
        oid = None
        for operation, params, expected in [
            ('found', {}, 'outpost_founded'),
            ('supply', {'goods': {'food': 1000}}, 'outpost_supplied'),
            ('upgrade', {'target': 2}, 'outpost_upgraded'),
            ('collect', {}, 'outpost_collected'),
        ]:
            mid = send(owner, wid, body) if operation == 'found' else order(
                owner, wid, carrier, oid, operation, **params)
            trips = [mid]
            try:
                issue(wid, actor, mid, cid)
                with sessions.begin() as db:
                    world, city, catalog, now = context(db, wid, cid)
                    eid = reserve(db, world, city, guard, mid, now, uuid4()).id
                trips.append(eid)
                checkpoint(wid, mid, eid)
                frames = []
                for _ in range(2):
                    process_world(wid)
                    with sessions() as db:
                        trip = db.get(Mission, mid)
                        assert trip.outcome == expected
                        oid = trip.outpost_id
                        post = db.get(Outpost, oid)
                        assert post.level == (2 if operation in {'upgrade', 'collect'} else 1)
                        frames.append((post.stocks, trip.loot, trip.personnel, set(db.scalars(
                            select(OutpostLedger.id).where(OutpostLedger.correlation_id == mid)))))
                assert frames[0] == frames[1]
            finally:
                for trip_id in trips:
                    finish(wid, trip_id)


def test_waiting_patrol_prevents_founding_at_destination():
    with player(admin=True) as owner, player(admin=True) as enemy:
        wid, cid, _, body, guard, actor = setup(owner)
        joined = command(enemy, f'/{wid}/join', {'city_name': 'Site rival', 'faction': 'foundry'})
        rid = UUID(joined.json()['result']['city_id'])
        discover(wid, owner, rid)
        assert act(owner, wid, rid, 'declare_war', 0).status_code == 200
        mid = send(owner, wid, body)
        trips = [mid]
        try:
            issue(wid, actor, mid, cid)
            arrival, _ = times(mid)
            with sessions.begin() as db:
                world, city, catalog, now = context(db, wid, cid)
                eid = reserve(db, world, city, guard, mid, now, uuid4()).id
            trips.append(eid)
            with sessions.begin() as db:
                world, rival, catalog, now = context(db, wid, rid)
                pos = db.get(CityPosition, (wid, rid))
                pos.x, pos.y = body['x'] - 1, body['y']
                rival.region = region((pos.x, pos.y))
                army = force(db, world, rival, catalog, 'iron_grenadiers', 45)
                result = dispatch(db, world, rival.account_id, uuid4(), InterceptionCommand(
                    army_id=army, target_mission_id=mid, x=body['x'], y=body['y'], patrol_seconds=600,
                    expected_pair_revision=1, confirm_losses=True))
                iid = UUID(result.result['mission_id'])
                db.get(Mission, iid).due_us = arrival - 1_000_000
            trips.append(iid)
            at(wid, arrival)
            with sessions() as db:
                assert db.get(Mission, iid).outcome == 'interception_victory'
                assert db.get(Mission, mid).outpost_id is None
                assert not db.scalar(select(Outpost.id).where(Outpost.world_id == wid))
                assert not db.scalar(select(OutpostLedger.id).where(OutpostLedger.world_id == wid))
                assert len(list(db.scalars(select(FieldParticipant.battle_id).where(
                    FieldParticipant.world_id == wid, FieldParticipant.mission_id == iid)))) == 3
        finally:
            for trip_id in trips:
                finish(wid, trip_id)
