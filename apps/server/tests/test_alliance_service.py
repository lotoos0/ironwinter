from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.cities.models import City
from app.combat.models import Battle
from app.content import Catalog, load_catalog
from app.database import sessions
from app.diplomacy.alliance_models import Alliance, AllianceEvent, AllianceInvite, AllianceMember
from app.diplomacy.alliance_service import ChangeAlliance, FoundAlliance, command, load_roster
from app.diplomacy.attack_models import CityAttack
from app.diplomacy.models import RelationEvent
from app.military.models import Army
from tests.test_city import player
from tests.test_city_attacks import prepared, send as attack
from tests.test_rail_intercity import finish
from tests.test_relations_api import act, discover, setup


def send(wid, cid, body, key=None):
    with sessions() as db:
        actor = db.get_one(City, cid).account_id
        return command(db, wid, actor, key or uuid4(), body).model_dump(mode='json')


def change(aid, revision, action, **kwargs):
    return ChangeAlliance(alliance_id=aid, action=action, expected_alliance_revision=revision, **kwargs)


def alliance_catalog():
    data = load_catalog('support-1').model_dump(exclude_unset=True)
    data['version'] = 'alliance-fixture'
    data['alliance'] = {'algorithm': 'alliance-1', 'maximum_members': 50}
    return patch('app.worlds.service.load_catalog', return_value=Catalog.model_validate(data))


def test_competing_cross_faction_acceptance_is_serialized_and_other_offer_does_not_revive():
    with player(admin=True) as operator, player() as first, player() as second, player() as guest:
        other, (foreign, _) = setup(operator, first, second)
        with pytest.raises(HTTPException, match='alliances_not_active'):
            send(other, foreign, FoundAlliance(name='Unavailable'))
        with alliance_catalog():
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


def test_real_membership_after_peace_blocks_arrival_war_and_new_dispatch_until_departure():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        with alliance_catalog():
            wid, a, d, army = prepared(operator, attacker, defender)
        aid = UUID(send(wid, a, FoundAlliance(name='North'))['result']['alliance_id'])
        send(wid, a, change(aid, 1, 'invite', target_id=d))
        with sessions() as db:
            invitation = db.scalar(select(AllianceInvite.id).where(AllianceInvite.world_id == wid))
        accept = change(aid, 2, 'accept', invitation_id=invitation)
        with patch('app.diplomacy.attacks.visible_at', return_value=True):
            dispatched = attack(attacker, wid, army, d)
        assert dispatched.status_code == 200, dispatched.text
        mid = UUID(dispatched.json()['result']['mission_id'])
        with pytest.raises(HTTPException, match='alliance_conflict'):
            send(wid, d, accept)
        peace = act(attacker, wid, d, 'propose', 4, relation='neutral')
        pid = peace.json()['result']['relation']['proposal']['id']
        assert act(defender, wid, a, 'accept', 5, proposal_id=pid).status_code == 200
        key = uuid4()
        with patch('app.diplomacy.alliance_service.notify', side_effect=RuntimeError('after flush')):
            with pytest.raises(RuntimeError, match='after flush'):
                send(wid, d, accept, key)
        with sessions() as db:
            assert db.get(AllianceMember, (wid, d)) is None
            assert db.get(AllianceInvite, (wid, invitation))
            assert db.get(AllianceEvent, (wid, aid, 3)) is None
        send(wid, d, accept, key)
        finish(wid, mid)
        assert act(attacker, wid, d, 'declare_war', 6).status_code == 409
        assert act(defender, wid, a, 'declare_war', 6).status_code == 409
        with patch('app.diplomacy.attacks.visible_at', return_value=True):
            rejected = attack(attacker, wid, army, d, revision=6)
            assert rejected.status_code == 409 and rejected.json()['detail'] == 'hostile_action_denied'
        with sessions() as db:
            assert db.get_one(CityAttack, (wid, mid)).outcome == 'blocked'
            assert db.get_one(Army, army).status == 'stationed'
            assert not db.scalar(select(Battle.id).where(Battle.world_id == wid))
            latest = db.scalar(select(RelationEvent).where(RelationEvent.world_id == wid)
                .order_by(RelationEvent.pair_revision.desc()))
            assert latest.relation == 'neutral' and latest.pair_revision == 6
        assert attacker.get(f'/api/v1/worlds/{wid}/diplomacy/protection').json()['forfeited_us'] == 0
        send(wid, d, change(aid, 3, 'leave'))
        assert act(attacker, wid, d, 'declare_war', 6).status_code == 200
