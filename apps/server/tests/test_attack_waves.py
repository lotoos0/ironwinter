"""Native attack waves with explicit force, source, sight, location and time fixtures."""
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.cities.models import City
from app.database import sessions
from app.diplomacy.alliance_models import AttackWave
from app.diplomacy.attack_models import CityAttack
from app.economy.kernel import replan_city
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.military.models import UnitLedger, UnitStack
from app.worlds.models import World
from app.worlds.service import world_catalog
from tests.test_alliance_service import alliance_catalog
from tests.test_city import command, player
from tests.test_city_attacks import at, prepared
from tests.test_rail_intercity import finish
from tests.test_relations_api import discover


def test_native_waves_are_voluntary_private_and_physically_independent():
    with player(admin=True) as operator, player() as first, player() as defender, player() as second:
        with alliance_catalog():
            wid, a, d, army = prepared(operator, first, defender, second)
        root = f'/{wid}/alliances'
        path = root + '/waves'
        url = '/api/v1/worlds' + path + '?target_city_id=' + str(d)
        other = UUID(command(second, f'/{wid}/armies', {'name': 'Ice wing'}).json()['result']['army_id'])
        with sessions.begin() as db:
            world = db.get_one(World, wid)
            peer = db.scalar(select(City).where(City.world_id == wid, City.id.not_in([a, d])))
            b = peer.id
            home = db.get_one(CityPosition, (wid, d))
            pos = db.get_one(CityPosition, (wid, b))
            pos.x, pos.y = home.x, home.y + (1 if home.y < 128 else -1)
            db.add(UnitStack(world_id=wid, army_id=other, unit='frost_riflemen', count=10, wound_milli=0))
            db.flush()
            db.add(UnitLedger(world_id=wid, army_id=other, unit='frost_riflemen', delta=10,
                reason='pvp_strength_fixture', correlation_id=uuid4(), game_us=0))
            db.flush()
            replan_city(db, world, peer, world_catalog(db, world))
        discover(wid, first, b)
        aid = command(first, root, {'name': 'North Watch'}).json()['result']['alliance_id']
        assert command(first, root + '/actions', dict(alliance_id=aid, action='invite',
            target_id=str(b), expected_alliance_revision=1)).status_code == 200
        offer, = second.get('/api/v1/worlds' + root).json()['incoming']
        assert command(second, root + '/actions', dict(alliance_id=aid, action='accept',
            invitation_id=offer['invitation_id'], expected_alliance_revision=2)).status_code == 200
        body = dict(alliance_id=aid, expected_alliance_revision=3, operation_id=None, army_id=str(army),
                    target_city_id=str(d), expected_pair_revision=3, confirm_losses=True)
        join = dict(body, army_id=str(other), expected_pair_revision=0)
        key = uuid4()
        with patch('app.diplomacy.attacks.visible_at', return_value=True):
            assert command(second, path, join).status_code == 409
            assert first.get(url).json()['can_start']
            assert command(first, path, dict(body, confirm_losses=1)).status_code == 422
            with patch('app.diplomacy.attack_waves.dispatch_plan', side_effect=RuntimeError('after launch')):
                with pytest.raises(RuntimeError, match='after launch'):
                    command(first, path, body, key)
            with sessions() as db:
                assert db.scalar(select(CityAttack).where(CityAttack.world_id == wid)) is None
            sent = command(first, path, body, key)
            assert sent.status_code == 200, sent.text
            assert command(first, path, body, key).json() == sent.json()
            lead = sent.json()['result']
            join['operation_id'] = lead['operation_id']
            assert defender.get(url).status_code == 404
            assert not first.get(url).json()['can_join']
            status = second.get(url).json()
            assert status['can_join'] and len(status['waves']) == 1
            assert set(status['waves'][0]) == {'city_name', 'scheduled_arrival_us', 'is_lead'}
        with patch('app.diplomacy.attacks.visible_at', return_value=False):
            assert second.get(url).status_code == 404
            assert command(second, path, join).status_code == 404
        with patch('app.diplomacy.attacks.visible_at', return_value=True):
            assert command(second, path, dict(join, operation_id=str(uuid4()))).status_code == 409
            assert command(second, path, dict(join, expected_pair_revision=1)).status_code == 409
            key = uuid4()
            sent = command(second, path, join, key)
            assert sent.status_code == 200, sent.text
            assert command(second, path, join, key).json() == sent.json()
            follower = sent.json()['result']
            assert follower['operation_id'] == lead['operation_id']
            assert command(second, path, join).status_code == 409
            assert len(first.get(url).json()['waves']) == 2
        mids = [UUID(r['mission_id']) for r in (lead, follower)]
        with sessions() as db:
            waves = list(db.scalars(select(AttackWave).where(AttackWave.world_id == wid)))
            assert len(waves) == 2 and {w.city_id for w in waves} == {a, b}
            assert [db.get_one(Mission, mid).city_id for mid in mids] == [a, b]
        at(wid, max(r['scheduled_arrival_us'] for r in (lead, follower)))
        with sessions() as db:
            orders = [db.get_one(CityAttack, (wid, mid)) for mid in mids]
            assert any(o.outcome == 'battle' for o in orders)
            assert all(o.outcome in ('battle', 'blocked') for o in orders)
            assert all(o.settled_us == r['scheduled_arrival_us'] for o, r in zip(orders, (lead, follower)))
        for mid in mids:
            finish(wid, mid)
