"""Actual join transaction/private reads, with explicit unactivated-source clocks."""
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.cities.models import City
from app.content import catalog_id, load_catalog
from app.database import sessions
from app.diplomacy import protection
from app.diplomacy.hostility import HOUR_US
from app.diplomacy.protection_models import ProtectionAnchor
from app.main import app
from app.npc.timeline import next_event
from app.security import origin
from app.worlds.models import Membership, World, WorldClock
from app.worker import process_world
from tests.test_city import admin_command, command, player


def create(operator, speed=1):
    # Source only, no selector promotion or cheap gameplay data.
    with patch('app.worlds.service.load_catalog', return_value=load_catalog('protection-1')):
        response = admin_command(operator, '/worlds', {'name': 'Protection join boundary', 'mode': 'public',
            'speed': speed, 'ruleset': 'friendly-supply-1', 'reason': 'Isolated protection persistence acceptance'})
    assert response.status_code == 201, response.text
    wid = UUID(response.json()['world_id'])
    with sessions.begin() as db:
        clock = db.get(WorldClock, wid)
        clock.game_us, clock.paused = 42*HOUR_US*speed, True
    # Late joining must wait for actual global NPC catch-up, even with no city.
    for _ in range(64):
        process_world(wid)
        with sessions() as db:
            world = db.get(World, wid)
            event = next_event(db, world)
            if event is None or event.due_us > db.get(WorldClock, wid).game_us:
                break
    else:
        raise AssertionError('Late-world catch-up did not finish')
    return wid


@pytest.mark.parametrize('speed', [1, 5, 10])
def test_join_records_exact_late_simulation_anchor_and_exclusive_real_hour_expiry(speed):
    with player(admin=True) as operator, player() as owner:
        wid = create(operator, speed)
        key = uuid4()
        body = {'city_name': 'Protected Foundry', 'faction': 'foundry'}
        joined = command(owner, f'/{wid}/join', body, key)
        assert joined.status_code == 200, joined.text
        assert command(owner, f'/{wid}/join', body, key).json() == joined.json()
        cid = UUID(joined.json()['result']['city_id'])
        path = f'/api/v1/worlds/{wid}/diplomacy/protection'
        state = owner.get(path).json()
        end = (42+72)*HOUR_US*speed
        assert state == {'available': True, 'kind': 'beginner', 'until_us': end, 'remaining_real_us': 72*HOUR_US, 'forfeited_us': None}
        with sessions() as db:
            row = db.get(ProtectionAnchor, (wid, cid))
            assert row.started_us == 42*HOUR_US*speed and row.beginner_until_us == end
            assert db.scalar(select(func.count()).select_from(ProtectionAnchor).where(ProtectionAnchor.world_id == wid)) == 1
            party = protection.party(db, db.get(World, wid), db.get(City, cid), load_catalog('protection-1'))
            assert party.protection.beginner_until_us == end
            assert not db.new and not db.dirty
        for at, kind, remaining in [(end-1, 'beginner', 1), (end, None, 0), (end+1, None, 0)]:
            with sessions.begin() as db:
                db.get(WorldClock, wid).game_us = at
            state = owner.get(path).json()
            assert state['kind'] == kind and state['remaining_real_us'] == remaining
            assert state['until_us'] == end


def test_private_status_never_reads_another_city_and_has_no_player_write_control():
    with player(admin=True) as operator, player() as owner, player() as peer, player() as stranger:
        wid = create(operator)
        joined = command(owner, f'/{wid}/join', {'city_name': 'First protected city', 'faction': 'foundry'})
        assert joined.status_code == 200
        cid = joined.json()['result']['city_id']
        with sessions.begin() as db:
            db.get(WorldClock, wid).game_us += 100
        assert command(peer, f'/{wid}/join', {'city_name': 'Second protected city', 'faction': 'black_oil'}).status_code == 200
        path = f'/api/v1/worlds/{wid}/diplomacy/protection'
        first, second = owner.get(path).json(), peer.get(path).json()
        assert second['until_us'] == first['until_us']+100
        assert peer.get(path+'?city_id='+cid).json() == second
        assert stranger.get(path).status_code == 404
        with TestClient(app, base_url=origin) as anonymous:
            assert anonymous.get(path).status_code == 401
        assert command(owner, f'/{wid}/diplomacy/protection', {'until_us': 0}).status_code == 405


def test_native_owner_constraints_and_immutable_initial_history():
    with player(admin=True) as operator, player() as owner:
        wid = create(operator)
        joined = command(owner, f'/{wid}/join', {'city_name': 'Immutable protection', 'faction': 'foundry'})
        assert joined.status_code == 200
        cid = UUID(joined.json()['result']['city_id'])
        for delete in [False, True]:
            with pytest.raises(DBAPIError) as error, sessions.begin() as db:
                row = db.get(ProtectionAnchor, (wid, cid))
                if delete:
                    db.delete(row)
                else:
                    row.beginner_until_us += HOUR_US
                db.flush()
            assert 'Protection joining anchor is immutable' in str(error.value)
        with pytest.raises(IntegrityError) as error, sessions.begin() as db:
            db.add(ProtectionAnchor(world_id=wid, city_id=uuid4(), account_id=uuid4(),
                catalog_id=db.get(World, wid).catalog_id, started_us=0, beginner_until_us=1))
            db.flush()
        assert error.value.orig.sqlstate == '23503'


def test_anchor_failure_rolls_back_membership_city_and_command_before_same_key_retry():
    with player(admin=True) as operator, player() as owner:
        wid, key = create(operator), uuid4()
        body = {'city_name': 'Atomic protected city', 'faction': 'foundry'}
        initialize = protection.initialize

        def interrupted(*args):
            initialize(*args)
            raise RuntimeError('Forced protection join interruption')

        with patch('app.diplomacy.protection.initialize', side_effect=interrupted), pytest.raises(RuntimeError):
            command(owner, f'/{wid}/join', body, key)
        with sessions() as db:
            for model in [Membership, City, ProtectionAnchor]:
                assert db.scalar(select(func.count()).select_from(model).where(model.world_id == wid)) == 0
        assert command(owner, f'/{wid}/join', body, key).status_code == 200


def test_existing_worlds_stay_inactive_without_fabricated_join_anchors_or_hash_changes():
    assert catalog_id(load_catalog('friendly-supply-1')) == 'aabe97fbff0c50755bd237e5a82b1c7d4a61c5d204e40d971ae7b41cb14ee666'
    assert catalog_id(load_catalog('civic-progression-1')) == '9918fb2752e4b0f5bbb761c330a4555cb20a6bfa7db2d3931da3c2494da4f9dc'
    with player(admin=True) as operator, player() as owner:
        created = admin_command(operator, '/worlds', {'name': 'Retained friendly rules', 'ruleset': 'friendly-supply-1',
            'reason': 'Verify no implicit protection activation'})
        wid = UUID(created.json()['world_id'])
        assert command(owner, f'/{wid}/join', {'city_name': 'Legacy friendly city', 'faction': 'foundry'}).status_code == 200
        assert owner.get(f'/api/v1/worlds/{wid}/diplomacy/protection').json() == {
            'available': False, 'kind': None, 'until_us': None, 'remaining_real_us': 0, 'forfeited_us': None}
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(ProtectionAnchor).where(ProtectionAnchor.world_id == wid)) == 0
