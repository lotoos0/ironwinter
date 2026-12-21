import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.admin.models import AdminAudit
from app.cities.service import settle_jobs
from app.database import sessions
from app.models import Account
from app.season_clock import DAY_US
from app.standings import FinalStandings, SeasonMedal
from app.worker import process_world
from app.worlds.models import World
from tests.test_city import admin_command, command, player
from tests.test_relations_api import discover


def test_season_configuration_is_audited_isolated_and_follows_world_time():
    body = dict(name='Winter season', mode='development', manual_clock=True, season_days=120,
                reason='Verify the seasonal schedule')
    with player(admin=True) as operator, player() as citizen:
        assert admin_command(citizen, '/worlds', body).status_code == 403
        assert admin_command(operator, '/worlds', dict(body, mode='public', manual_clock=False)).status_code == 422
        assert admin_command(operator, '/worlds', dict(body, season_days=89)).status_code == 422
        key = uuid4()
        created = admin_command(operator, '/worlds', body, key)
        assert created.status_code == 201, created.text
        assert admin_command(operator, '/worlds', body, key).json() == created.json()
        assert admin_command(operator, '/worlds', dict(body, season_days=121), key).status_code == 409
        legacy = admin_command(operator, '/worlds', dict(body, season_days=None))
        assert legacy.status_code == 201, legacy.text
        wid, other = (r.json()['world_id'] for r in (created, legacy))
        url = f'/api/v1/worlds/{wid}/season'
        rollover_path = f'/worlds/{wid}/season/rollover'
        rollover_body = dict(name='Next winter', reason='Start a clean successor season')
        assert admin_command(citizen, rollover_path, rollover_body).status_code == 403
        assert admin_command(operator, rollover_path, rollover_body).json()['detail'] == 'season_not_archived'
        assert operator.get(url).status_code == 404
        assert citizen.get(url).status_code == 404
        for world_id in (wid, other):
            assert command(operator, f'/{world_id}/join',
                           dict(city_name='Settlement', faction='foundry')).status_code == 200
        assert command(operator, f'/{wid}/city/construction',
                       dict(plot=2, building='coal_mine')).status_code == 200
        assert operator.get(f'/api/v1/worlds/{other}/season').json() is None
        quest_url = f'/api/v1/worlds/{wid}/quests'
        assert [item['quest'] for item in operator.get(quest_url).json()] == ['build']
        unavailable = command(operator, f'/{wid}/quests/claim', dict(quest='research', period_start_us=0))
        assert unavailable.status_code == 409 and unavailable.json()['detail'] == 'quest_unavailable'
        assert operator.get(url).json() == dict(start_us=0, end_us=120 * DAY_US, game_us=0, days=120,
                                              phase='awakening', successor_id=None, archived=False)
        for days, phase in [(15, 'expansion'), (30, 'resource_wars'), (45, 'final_winter'), (30, None)]:
            advanced = admin_command(operator, f'/worlds/{wid}/advance',
                                     dict(seconds=days * 86400, reason='Advance to the next season boundary'))
            assert advanced.status_code == 200, advanced.text
            assert operator.get(url).json()['phase'] == phase
            assert [item['quest'] for item in operator.get(quest_url).json()] == ([] if phase is None else ['build'])
        with player(admin=True) as late:
            assert command(late, f'/{wid}/join', dict(city_name='Late arrival', faction='foundry')).status_code == 200
            interrupted = subprocess.run([sys.executable, '-c', '''
import os
import sys
from unittest.mock import patch
from uuid import UUID
from app.worker import archive, process_world

def exit_after_archive(db, world, window):
    archive(db, world, window)
    db.flush()
    os._exit(73)

with patch('app.worker.archive', side_effect=exit_after_archive):
    process_world(UUID(sys.argv[1]))
''', wid], timeout=15)
            assert interrupted.returncode == 73
            with sessions() as db:
                assert db.get(FinalStandings, UUID(wid)) is None
                assert db.scalar(select(SeasonMedal).where(SeasonMedal.world_id == UUID(wid))) is None
            assert not operator.get(url).json()['archived']
            subprocess.run([sys.executable, '-c',
                'import sys; from uuid import UUID; from app.worker import process_world; '
                'process_world(UUID(sys.argv[1]))', wid], timeout=15, check=True)
            assert late.get('/api/v1/worlds/season/medals').json() == []
        assert operator.get(url).json()['archived']
        medals_url = '/api/v1/worlds/season/medals'
        medal, = operator.get(medals_url).json()
        assert medal == dict(world_id=wid, world_name=body['name'], ended_us=120 * DAY_US, place=1)
        assert citizen.get(medals_url).json() == []
        standings_url = url + '/standings'
        archived = operator.get(standings_url).json()
        row, = archived
        assert row['name'] == 'Settlement' and row['score'] == 2 and row['rank'] == 1
        assert command(operator, f'/{wid}/city/construction', dict(plot=3, building='coal_mine')).status_code == 200
        assert admin_command(operator, f'/worlds/{wid}/advance',
                             dict(seconds=600, reason='Verify archive after later construction')).status_code == 200
        process_world(UUID(wid))
        assert operator.get(standings_url).json() == archived
        assert operator.get(medals_url).json() == [medal]
        rollover_key = uuid4()
        successor = admin_command(operator, rollover_path, rollover_body, rollover_key)
        assert successor.status_code == 201, successor.text
        assert admin_command(operator, rollover_path, rollover_body, rollover_key).json() == successor.json()
        assert admin_command(operator, rollover_path, rollover_body).json()['detail'] == 'season_successor_exists'
        new_id = successor.json()['world_id']
        assert operator.get(url).json()['successor_id'] == new_id
        assert operator.get(f'/api/v1/worlds/{new_id}/city').status_code == 404
        assert command(operator, f'/{new_id}/join', dict(city_name='New settlement', faction='foundry')).status_code == 200
        new_url = f'/api/v1/worlds/{new_id}/season'
        assert operator.get(new_url).json()['game_us'] == 0
        new_ranking, = operator.get(new_url + '/standings').json()
        assert new_ranking['score'] == 0 and new_ranking['id'] != row['id']
        assert operator.get(standings_url).json() == archived
        with sessions() as db:
            audit = db.scalars(select(AdminAudit).where(AdminAudit.world_id == UUID(wid),
                                                       AdminAudit.action == 'world_created')).one()
            assert audit.details['season_days'] == 120
            assert db.get_one(FinalStandings, UUID(wid)).ended_us == 120 * DAY_US
            assert db.get(FinalStandings, UUID(other)) is None
        # Revoke the test operator while keeping the same authenticated session.
        with sessions.begin() as db:
            db.get_one(Account, audit.actor_id).is_admin = False
        assert operator.get(medals_url).json() == []
        assert operator.get(standings_url).status_code == 404
        assert operator.get(new_url).status_code == 404
        assert admin_command(operator, rollover_path, rollover_body, rollover_key).status_code == 403


@pytest.mark.parametrize('ruleset,expected', [('alliance-1', 4), ('multiplayer-1', 60)])
def test_archive_reconstructs_alliance_membership_before_the_exclusive_cutoff(ruleset, expected):
    with player(admin=True) as leader, player(admin=True) as peer:
        created = admin_command(leader, '/worlds', dict(name='Alliance winter', mode='development',
                                ruleset=ruleset, manual_clock=True, season_days=90,
                                reason='Verify closing alliance membership'))
        assert created.status_code == 201, created.text
        wid = UUID(created.json()['world_id'])
        for client, name in [(leader, 'Furnace'), (peer, 'Railyard')]:
            joined = command(client, f'/{wid}/join', dict(city_name=name, faction='foundry'))
            assert joined.status_code == 200, joined.text
        peer_city = UUID(joined.json()['result']['city_id'])
        discover(wid, leader, peer_city)
        path = f'/{wid}/alliances'
        created_alliance = command(leader, path, dict(name='Winter League'))
        assert created_alliance.status_code == 200, created_alliance.text
        aid = created_alliance.json()['result']['alliance_id']

        def action(client, name, revision, **fields):
            return command(client, path + '/actions', dict(alliance_id=aid, action=name,
                           expected_alliance_revision=revision, **fields))

        assert action(leader, 'invite', 1, target_id=str(peer_city)).status_code == 200
        offer, = peer.get('/api/v1/worlds' + path).json()['incoming']
        assert action(peer, 'accept', 2, invitation_id=offer['invitation_id']).status_code == 200
        message = dict(channel='alliance', body='First winter only', alliance_id=aid)
        assert command(leader, f'/{wid}/chat', message).status_code == 200
        history = f'/api/v1/worlds/{wid}/chat?channel=alliance'
        assert [row['body'] for row in peer.get(history).json()] == [message['body']]
        deposit = dict(alliance_id=aid, action='deposit', city_id=str(peer_city), amount_milli=100,
                       expected_alliance_revision=3, expected_treasury_revision=0)
        paid = command(peer, path + '/treasury', deposit)
        assert paid.status_code == 200, paid.text
        treasury = '/api/v1/worlds' + path + '/treasury'
        entries = leader.get(treasury).json()['history']
        assert len(entries) == 1
        for client in (leader, peer):
            built = command(client, f'/{wid}/city/construction', dict(plot=2, building='coal_mine'))
            assert built.status_code == 200, built.text
        progressed = admin_command(leader, f'/worlds/{wid}/advance',
                                   dict(seconds=21600, reason='Settle both paid mine orders'))
        assert progressed.status_code == 200, progressed.text
        for _ in range(12):
            process_world(wid)
        url = f'/api/v1/worlds/{wid}/season/standings?alliance=true'
        live, = leader.get(url).json()
        assert live['score'] == live['breakdown']['economy'] == expected
        ended = admin_command(leader, f'/worlds/{wid}/advance',
                              dict(seconds=90 * 86400 - 21600, reason='Advance to the exclusive season cutoff'))
        assert ended.status_code == 200, ended.text
        # Settle the simulation backlog without running the archival step,
        # so the first worker pass still sees a post-cutoff roster change.
        for _ in range(64):
            with sessions.begin() as db:
                world = db.scalars(select(World).where(World.id == wid).with_for_update()).one()
                pending = settle_jobs(db, world, datetime.now(UTC))
            if not pending:
                break
        left = action(peer, 'leave', 3)
        assert left.status_code == 200, left.text
        assert peer.get(history).status_code == peer.get(treasury).status_code == 404
        for _ in range(64):
            process_world(wid)
            with sessions() as db:
                if db.get(FinalStandings, wid):
                    break
        assert leader.get(url).json() == [live]
        assert peer.get(url).json() == [live]
        medals = '/api/v1/worlds/season/medals'
        placements = {
            entry['place']
            for client in (leader, peer)
            for entry in client.get(medals).json()
            if entry['world_id'] == str(wid)
        }
        assert placements == {1, 2}

        def rollover(client):
            return admin_command(client, f'/worlds/{wid}/season/rollover',
                                 dict(name='Winter League next season', reason='Verify a shared season reset'))

        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(rollover, (leader, peer)))
        assert sorted(reply.status_code for reply in replies) == [201, 409]
        assert next(reply for reply in replies if reply.status_code == 409).json()['detail'] == 'season_successor_exists'
        successor = next(reply.json()['world_id'] for reply in replies if reply.status_code == 201)
        new_url = f'/api/v1/worlds/{successor}'
        for client, name in [(leader, 'New Furnace'), (peer, 'New Railyard')]:
            assert client.get(new_url + '/city').status_code == 404
            joined = command(client, f'/{successor}/join', dict(city_name=name, faction='foundry'))
            assert joined.status_code == 200, joined.text
            assert client.get(new_url + '/alliances').json()['roster'] is None
            assert client.get(new_url + '/chat?channel=alliance').status_code == 404
            assert client.get(new_url + '/alliances/treasury').status_code == 404
            assert command(client, f'/{successor}/chat', message).status_code == 404
            assert client.get(new_url + '/quests/history').json() == []
            assert client.get(url).json() == [live]
        rows = leader.get(new_url + '/season/standings').json()
        assert len(rows) == 2 and {row['score'] for row in rows} == {0}
        assert leader.get(treasury).json()['history'] == entries
        assert [row['body'] for row in leader.get(history).json()] == [message['body']]
