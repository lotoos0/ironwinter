from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.cities.models import City
from app.content import Catalog, load_catalog
from app.database import sessions
from app.diplomacy.alliance_models import Alliance, AllianceEvent, AllianceInvite, AllianceMember
from app.diplomacy.alliance_service import ChangeAlliance, FoundAlliance, command, load_roster
from tests.test_city import player
from tests.test_relations_api import discover, setup


def send(wid, cid, body, key=None):
    with sessions() as db:
        actor = db.get_one(City, cid).account_id
        return command(db, wid, actor, key or uuid4(), body).model_dump(mode='json')


def change(aid, revision, action, **kwargs):
    return ChangeAlliance(alliance_id=aid, action=action, expected_alliance_revision=revision, **kwargs)


def test_competing_cross_faction_acceptance_is_serialized_and_other_offer_does_not_revive():
    data = load_catalog('support-1').model_dump(exclude_unset=True)
    data['version'] = 'alliance-fixture'
    data['alliance'] = {'algorithm': 'alliance-1', 'maximum_members': 50}
    with player(admin=True) as operator, player() as first, player() as second, player() as guest:
        other, (foreign, _) = setup(operator, first, second)
        with pytest.raises(HTTPException, match='alliances_not_active'):
            send(other, foreign, FoundAlliance(name='Unavailable'))
        with patch('app.worlds.service.load_catalog', return_value=Catalog.model_validate(data)):
            wid, (a, b, c) = setup(operator, first, second, guest, ruleset='interception-1',
                factions=('foundry', 'iron_rail', 'black_oil'))
        offers = []
        for owner, client, name in [(a, first, 'North'), (b, second, 'South')]:
            key = uuid4()
            body = FoundAlliance(name=name)
            result = send(wid, owner, body, key)
            assert send(wid, owner, body, key) == result
            aid = UUID(result['result']['alliance_id'])
            with pytest.raises(HTTPException, match='alliance_city_not_found'):
                send(wid, owner, change(aid, 1, 'invite', target_id=foreign))
            discover(wid, client, c)
            send(wid, owner, change(aid, 1, 'invite', target_id=c))
            with sessions() as db:
                invite = db.scalar(select(AllianceInvite.id).where(AllianceInvite.world_id == wid,
                    AllianceInvite.alliance_id == aid))
            offers.append((owner, aid, change(aid, 2, 'accept', invitation_id=invite), uuid4()))
        barrier = Barrier(2)

        def accept(offer):
            barrier.wait(timeout=10)
            try:
                return send(wid, c, offer[2], offer[3])
            except HTTPException as error:
                assert error.status_code == 404
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(accept, offers))
        assert results.count(None) == 1
        winner = 1 - results.index(None)
        owner, aid, accepted, key = offers[winner]
        assert send(wid, c, accepted, key) == results[winner]
        with sessions() as db:
            assert db.get_one(AllianceMember, (wid, c)).alliance_id == aid
            assert not db.scalar(select(AllianceInvite.id).where(AllianceInvite.world_id == wid))
            assert sorted(db.scalars(select(AllianceEvent.action).where(AllianceEvent.world_id == wid))) == [
                'accept', 'create', 'create', 'decline', 'invite', 'invite']
        for bad in [c, foreign]:
            with pytest.raises(IntegrityError), sessions.begin() as db:
                db.add(AllianceMember(world_id=wid, city_id=bad, alliance_id=offers[1-winner][1], officer=False))
                db.flush()
        with pytest.raises(DBAPIError, match='immutable'), sessions.begin() as db:
            db.delete(db.get_one(AllianceEvent, (wid, aid, 1)))
        send(wid, owner, change(aid, 3, 'promote', target_id=c))
        send(wid, owner, change(aid, 4, 'transfer', target_id=c))
        send(wid, owner, change(aid, 5, 'leave'))
        send(wid, c, change(aid, 6, 'disband'))
        with sessions() as db:
            assert load_roster(db, db.get_one(Alliance, (wid, aid)), 50).disbanded
            assert db.get(AllianceMember, (wid, c)) is None
        with pytest.raises(HTTPException, match='alliance_not_found'):
            send(wid, c, offers[1-winner][2])
