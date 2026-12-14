"""Ordinary accounts with isolated station costs, remembered contact and clock."""
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.cities.models import City
from app.content import Catalog, load_catalog
from app.database import sessions
from app.economy.kernel import settle_timeline
from app.exploration.models import CityPosition
from app.logistics import permissions, work
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_market_api import tick
from tests.test_rail_permissions import consent, setup
from tests.test_rail_work import catalog
from tests.test_relations_api import discover


def test_departure_expires_only_bound_access_and_preserves_paid_construction():
    data = load_catalog('support-1').model_dump(exclude_unset=True)
    data['alliance'] = {'algorithm': 'alliance-1', 'maximum_members': 50}
    data['version'] = 'alliance-rail-fixture'
    railway = catalog().model_dump(exclude_unset=True)
    data['buildings']['railway_station'] = railway['buildings']['railway_station']
    data['rail'] = railway['rail']
    with player() as leader, player() as peer, player() as stranger:
        with patch('tests.test_rail_permissions.catalog', return_value=Catalog.model_validate(data)):
            wid, (a, b, c) = setup(leader, peer, stranger)
        root = f'/{wid}/alliances'
        url = '/api/v1/worlds' + root
        aid = command(leader, root, {'name': 'Ice Express'}).json()['result']['alliance_id']
        with sessions.begin() as db:
            home = db.get_one(CityPosition, (wid, a))
            points = ((home.x, home.y), (home.x + (1 if home.x < 128 else -1), home.y))
            target = db.get_one(CityPosition, (wid, b))
            target.x, target.y = points[-1]
        discover(wid, leader, b)

        def act(client, revision, action, **kwargs):
            return command(client, root + '/actions', dict(alliance_id=aid, action=action,
                expected_alliance_revision=revision, **kwargs))

        def join(revision):
            assert act(leader, revision, 'invite', target_id=str(b)).status_code == 200
            offer, = peer.get(url).json()['incoming']
            assert act(peer, revision+1, 'accept', invitation_id=offer['invitation_id']).status_code == 200

        def grant(client, city, scope, revision=3, key=None, permit=None):
            return command(client, root + '/rail', dict(alliance_id=aid, expected_alliance_revision=revision,
                beneficiary_city_id=str(city), scope=scope, allowed=permit is None, expected_permission_id=permit), key)

        def shares(client):
            return client.get(url).json()['roster']['rail']

        join(1)
        assert not shares(leader)
        assert grant(leader, c, 'network').status_code == 404
        assert grant(stranger, a, 'endpoint').status_code == 404
        assert grant(peer, a, 'endpoint', 2).status_code == 409
        key = uuid4()
        issued = grant(peer, a, 'endpoint', key=key)
        assert issued.status_code == 200, issued.text
        assert grant(peer, a, 'endpoint', key=key).json() == issued.json()
        assert grant(leader, b, 'network').status_code == 200
        assert consent(leader, wid, b).status_code == 409
        assert consent(leader, wid, b, scope='endpoint').status_code == 200
        assert grant(leader, b, 'endpoint').status_code == 409
        assert len(shares(peer)) == 3 and shares(peer) == shares(leader)
        assert grant(peer, a, 'endpoint', permit=str(uuid4())).status_code == 409
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            city = db.get_one(City, a)
            at = db.get_one(WorldClock, wid).game_us
            rules = world_catalog(db, world)
            settle_timeline(db, world, city, rules, at)
            work.start_build(db, world, city, rules, 2, uuid4(), points, at)
        with patch('app.diplomacy.alliance_service.persist', side_effect=RuntimeError('after expiry')):
            with pytest.raises(RuntimeError, match='after expiry'):
                act(peer, 3, 'leave')
        assert len(shares(peer)) == 3
        assert act(peer, 3, 'leave').status_code == 200
        tick(wid, 1800)
        with sessions() as db:
            world = db.get_one(World, wid)
            rules = world_catalog(db, world)
            assert not permissions.allowed(db, world, b, a, 'endpoint')
            assert permissions.allowed(db, world, a, b, 'endpoint')
            assert len(permissions.network(db, world, db.get_one(City, a), rules)) == 1
            assert not permissions.network(db, world, db.get_one(City, b), rules)
        join(4)
        remaining, = shares(peer)
        assert not remaining['bound'] and remaining['scope'] == 'endpoint'
        assert grant(leader, b, 'endpoint', 6, permit=remaining['permit_id']).status_code == 409
        assert grant(leader, b, 'network', 6).status_code == 200
        with sessions() as db:
            world = db.get_one(World, wid)
            assert len(permissions.network(db, world, db.get_one(City, b), world_catalog(db, world))) == 1
        network = next(p for p in shares(peer) if p['bound'])
        assert grant(leader, b, 'network', 6, permit=network['permit_id']).status_code == 200
        assert grant(leader, b, 'network', 6).status_code == 200
        assert act(leader, 6, 'remove', target_id=str(b)).status_code == 200
        with sessions() as db:
            assert not permissions.allowed(db, db.get_one(World, wid), a, b, 'network')
