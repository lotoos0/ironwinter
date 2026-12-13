"""Internal source, force, contact, geometry and encounter clock fixtures."""
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.cities.models import City
from app.content import Catalog, load_catalog
from app.database import sessions
from app.diplomacy.escort_planning import reserve
from app.diplomacy.interception_battles import FieldParticipant
from app.diplomacy.interception_dispatch import InterceptionCommand, dispatch
from app.economy.kernel import replan_city
from app.exploration.geography import region
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.logistics.supply_arrival import arrive
from app.logistics.supply_models import SupplyDelivery
from app.logistics.supply_schemas import DispatchSupply
from app.military.models import Army, UnitStack
from app.worker import process_world
from app.worlds.models import WorldClock
from tests.test_city import player
from tests.test_city_attacks import at
from tests.test_escort_permissions import issue
from tests.test_field_supply_service import empty_target_rations, send, setup
from tests.test_interception_paid_air import finish
from tests.test_rail_shipments import context
from tests.test_relations_api import act, discover


def force(db, world, city, catalog, unit, count):
    army = Army(id=uuid4(), world_id=world.id, city_id=city.id, account_id=city.account_id,
                name='Courier encounter', kind='field', status='stationed')
    db.add(army)
    db.flush()
    db.add(UnitStack(world_id=world.id, army_id=army.id, unit=unit, count=count, wound_milli=0))
    db.flush()
    replan_city(db, world, city, catalog)
    return army.id


@pytest.mark.parametrize('action', ['safe', 'simultaneous', 'waiting', 'draw'])
def test_escorted_handover(action):
    data = load_catalog('interception-1').model_dump(exclude_unset=True)
    data['version'] = 'escort-courier-fixture'
    data['escort'] = {'algorithm': 'escort-1', 'maximum_active_grants': 1}
    with player(admin=True) as operator, player() as owner, player() as rival:
        with patch('app.worlds.service.load_catalog', return_value=Catalog.model_validate(data)):
            wid, cid, actor, recipient, army = setup(operator, owner, rival, ruleset='interception-1')
        trips = [recipient]
        try:
            empty_target_rations(recipient)
            courier = send(wid, actor, DispatchSupply(army_id=army, recipient_id=recipient, goods={'food': 1000}))
            trips.append(courier)
            issue(wid, actor, courier, cid)
            with sessions.begin() as db:
                world, city, catalog, now = context(db, wid, cid)
                guard = force(db, world, city, catalog, 'scout_balloon', 1)
                escort = reserve(db, world, city, guard, courier, now, uuid4())
                eid = escort.id
                row = db.get(SupplyDelivery, courier)
                meeting, x, y = row.meeting_us, row.x, row.y
                rid = db.scalar(select(City.id).where(City.world_id == wid, City.id != cid))
                assert decode(escort).points[1] == (x, y)
                assert escort.due_us == db.get(Mission, courier).due_us == meeting
            trips.append(eid)
            if action != 'safe':
                discover(wid, owner, rid)
                assert act(owner, wid, rid, 'declare_war', 0).status_code == 200
                with sessions.begin() as db:
                    world, city, catalog, now = context(db, wid, rid)
                    pos = db.get(CityPosition, (wid, rid))
                    pos.x, pos.y = x, y + (1 if y < 128 else -1)
                    city.region = region((pos.x, pos.y))
                    unit = 'iron_grenadiers' if action == 'draw' else 'heavy_gunners'
                    attack = force(db, world, city, catalog, unit, 45)
                    result = dispatch(db, world, city.account_id, uuid4(), InterceptionCommand(
                        army_id=attack, target_mission_id=courier, x=x, y=y,
                        patrol_seconds=600 if action == 'waiting' else 0,
                        expected_pair_revision=1, confirm_losses=True))
                    iid = UUID(result.result['mission_id'])
                    db.get(Mission, iid).due_us = meeting - (1_000_000 if action == 'waiting' else 0)
                trips.append(iid)
            if action == 'safe':
                with sessions.begin() as db:
                    db.get(WorldClock, wid).game_us = meeting

                def interrupted(db, world, catalog, trip):
                    assert trip.id == courier
                    assert db.get(Mission, eid).step == 1
                    assert db.get(Mission, recipient).settled_us == meeting
                    arrive(db, world, catalog, trip)
                    db.flush()
                    assert db.get(SupplyDelivery, courier).accepted['food'] > 0
                    raise RuntimeError('interrupted handover')

                with patch('app.logistics.supply_arrival.arrive', interrupted):
                    with pytest.raises(RuntimeError, match='interrupted handover'):
                        process_world(wid)
                with sessions() as db:
                    assert db.get(SupplyDelivery, courier).outcome == 'pending'
                    assert db.get(Mission, courier).loot == {'food': 1000}
                    assert db.get(Mission, recipient).supplies['food'] == 0
                    assert db.get(Mission, eid).step == 0
            at(wid, meeting)
            process_world(wid)
            with sessions() as db:
                row = db.get(SupplyDelivery, courier)
                if action == 'safe':
                    assert row.outcome == 'delivered' and row.accepted['food'] > 0
                    assert row.accepted['food'] + db.get(Mission, courier).loot.get('food', 0) == 1000
                else:
                    assert row.outcome in {'lost', 'missed'} and not row.accepted
                    assert db.get(Mission, recipient).supplies['food'] == 0
                    if action == 'draw':
                        assert db.get(Mission, iid).outcome == 'interception_draw'
                        assert not db.get(Mission, iid).loot
                        assert db.get(Mission, courier).loot == {'food': 1000}
                    else:
                        assert db.get(Mission, iid).outcome == 'interception_victory'
                        assert db.get(Mission, iid).loot == {'food': 1000}
                        assert not db.get(Mission, courier).loot
                    assert len(list(db.scalars(select(FieldParticipant.battle_id).where(
                        FieldParticipant.world_id == wid, FieldParticipant.mission_id == iid)))) == 3
        finally:
            for mid in reversed(trips):
                finish(wid, mid)
