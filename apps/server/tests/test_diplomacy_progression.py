"""Authored paid scouts unlock real diplomacy; only source/clock fixtures apply.

No observation, unit, stock, city-position or research grants. The source v24
selector is deliberately still gated; setup injects that exact authored catalog.
"""
import json
import subprocess
import sys
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy import func, select

from app.cities.models import Ledger
from app.database import sessions
from app.diplomacy.models import RelationEvent
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition, Observation
from app.military.models import Army
from app.worlds.models import World, WorldClock
from tests.test_city import command, player
from tests.test_rail_intercity import build, priorities, recruit_army
from tests.test_relations_api import act, listing, setup


def returned_by_new_worker(wid, mid):
    with sessions.begin() as db:
        db.scalar(select(World).where(World.id == wid).with_for_update())
        mission = db.get(Mission, mid)
        clock = db.get(WorldClock, wid)
        clock.game_us = max(clock.game_us, mission.started_us + decode(mission).duration_us)
    code = ("from uuid import UUID; from app.worker import process_world; "
            f"[process_world(UUID('{wid}')) for _ in range(16)]")
    subprocess.run([sys.executable, '-c', code], check=True, timeout=60)
    with sessions() as db:
        mission = db.get(Mission, mid)
        assert mission.status == 'completed' and mission.outcome != 'destroyed'
        assert db.get(Army, mission.army_id).status == 'stationed'


def test_paid_reciprocal_scouting_unlocks_bilateral_diplomacy_after_worker_restart():
    with player(admin=True) as operator, player() as owner, player() as peer:
        # Stable natural spawn slots, not moved/adjacent cities or cheap rules.
        with patch('app.worlds.service.secrets.randbits', return_value=46):
            wid, (a, b) = setup(operator, owner, peer)
        assert listing(owner, wid, b).status_code == listing(peer, wid, a).status_code == 404
        assert act(owner, wid, b, 'propose', 0, relation='non_aggression').status_code == 404
        with sessions() as db:
            positions = {identifier: (db.get(CityPosition, (wid, identifier)).x,
                db.get(CityPosition, (wid, identifier)).y) for identifier in [a, b]}
            assert sum(abs(x-y) for x, y in zip(positions[a], positions[b])) >= 10
        armies = {}
        for client, identifier in [(owner, a), (peer, b)]:
            build(client, wid, 0, 'generator')
            priorities(client, wid)
            for plot, kind in [(1, 'command_center'), (2, 'coal_mine'),
                               (3, 'housing'), (4, 'greenhouse'), (5, 'barracks')]:
                build(client, wid, plot, kind)
            armies[identifier] = recruit_army(client, wid, identifier, 5, 'frost_riflemen')
        missions = []
        for client, identifier, other in [(owner, a, b), (peer, b, a)]:
            assert listing(client, wid, other).status_code == 404
            sent = command(client, f'/{wid}/missions/scout', {'army_id': armies[identifier],
                'x': positions[other][0], 'y': positions[other][1]})
            assert sent.status_code == 200, sent.text
            mid = UUID(sent.json()['result']['mission_id'])
            returned_by_new_worker(wid, mid)
            missions.append(str(mid))
            with sessions() as db:
                army = db.get(Army, UUID(armies[identifier]))
                observation = db.get(Observation, (wid, army.account_id, *positions[other]))
                assert observation and observation.payload['city']['city_id'] == str(other)
            row = listing(client, wid, other)
            assert row.status_code == 200, row.text
            assert row.json()[0]['pair_revision'] == 0 and row.json()[0]['relation'] == 'neutral'
            contacts = client.get(f'/api/v1/worlds/{wid}/rail/contacts').json()
            assert any(row['city_id'] == str(other) for row in contacts)
        own_protection = f'/api/v1/worlds/{wid}/diplomacy/protection'
        assert owner.get(own_protection).json()['kind'] == peer.get(own_protection).json()['kind'] == 'beginner'
        # Both independent revisions are carried by the exact retry envelope.
        revision = owner.get(f'/api/v1/worlds/{wid}/city').json()['clock']['revision']
        body = {'other_city_id': str(b), 'action': 'propose', 'relation': 'non_aggression',
                'expected_pair_revision': 0, 'expected_revision': revision}
        key = uuid4()
        proposed = command(owner, f'/{wid}/diplomacy/relations', body, key)
        assert proposed.status_code == 200, proposed.text
        assert command(owner, f'/{wid}/diplomacy/relations', body, key).json() == proposed.json()
        pid = proposed.json()['result']['relation']['proposal']['id']
        accepted = act(peer, wid, a, 'accept', 1, proposal_id=pid)
        assert accepted.status_code == 200, accepted.text
        assert act(owner, wid, b, 'declare_war', 2).status_code == 409
        assert act(owner, wid, b, 'terminate', 2).status_code == 200
        assert act(owner, wid, b, 'declare_war', 3).status_code == 200
        assert owner.get(own_protection).json()['forfeited_us'] is not None
        assert peer.get(own_protection).json()['kind'] == 'beginner'
        peace = act(owner, wid, b, 'propose', 4, relation='neutral')
        assert peace.status_code == 200, peace.text
        pid = peace.json()['result']['relation']['proposal']['id']
        assert act(peer, wid, a, 'accept', 5, proposal_id=pid).status_code == 200
        # A fresh service process must retain observation, peace and forfeiture.
        subprocess.run([sys.executable, '-c',
            f"from uuid import UUID; from app.worker import process_world; process_world(UUID('{wid}'))"],
            check=True, timeout=60)
        for client, other in [(owner, b), (peer, a)]:
            state = listing(client, wid, other).json()[0]
            assert state['relation'] == 'neutral' and state['pair_revision'] == 6 and state['proposal'] is None
        assert owner.get(own_protection).json()['kind'] is None
        assert peer.get(own_protection).json()['kind'] == 'beginner'
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == 'admin_development_grant')) == 0
            assert db.scalar(select(func.count()).select_from(RelationEvent).where(RelationEvent.world_id == wid)) == 6
        print('DIPLOMACY_PAID_CASE '+json.dumps({'world_id': str(wid), 'owner_city_id': str(a),
            'peer_city_id': str(b), 'armies': {str(k): v for k, v in armies.items()}, 'missions': missions,
            'owner': owner.get('/api/v1/auth/session').json()['email'],
            'peer': peer.get('/api/v1/auth/session').json()['email']}, sort_keys=True))
