"""Public creation and paid gameplay. Only elapsed time is accelerated in the database."""
import json
import subprocess
import sys
from uuid import UUID, uuid4

import pytest

from app.content import catalog_id, load_catalog
from app.database import sessions
from app.season_clock import DAY_US
from app.standings import Dominion, FinalStandings, rank, weighted
from app.worker import process_world
from app.worlds.models import World, WorldClock
from tests.test_city import admin_command, command, player


def test_multiplayer_binding_and_victory_weights():
    catalog = load_catalog('multiplayer-1')
    assert catalog_id(catalog) == 'f865ea360eaac44fee05c93ef63841a6b699cf953ca9c032aa2b5a7cc07aab5f'
    assert catalog.model_dump(exclude={'version'}) == load_catalog('alliance-1').model_dump(exclude={'version'})
    maximum = weighted(Dominion(territory=100, holdings=100, military=100, economy=100, research=100))
    assert maximum.model_dump() == dict(territory=3000, holdings=2500, military=2000, economy=1500, research=1000)
    assert maximum.total() == 10000
    rows = rank([(uuid4(), 'Research', weighted(Dominion(research=100))),
                 (uuid4(), 'Frontier', weighted(Dominion(territory=40)))])
    assert [row.score for row in rows] == [1200, 1000]


@pytest.mark.parametrize('speed,days', [(1, 90), (5, None), (10, 180)])
def test_public_season_operator_boundaries_and_paid_score(speed, days):
    with player(admin=True) as gm, player() as citizen:
        reason = 'Verify public season isolation'
        body = dict(mode='public', ruleset='multiplayer-1', name='Open winter',
                    speed=speed, season_days=days, reason=reason)
        assert admin_command(citizen, '/worlds', body).status_code == 403
        for changes in (dict(seed='46'), dict(manual_clock=True), dict(season_days=181)):
            assert admin_command(gm, '/worlds', {**body, **changes}).status_code == 422
        created = admin_command(gm, '/worlds', body)
        assert created.status_code == 201, created.text
        wid = UUID(created.json()['world_id'])
        root = f'/worlds/{wid}'
        joined = command(citizen, f'/{wid}/join', dict(city_name='Free city', faction='foundry'))
        assert joined.status_code == 200, joined.text
        city = citizen.get('/api/v1' + root + '/city').json()
        assert city['alliance_available'] and city['escort_available'] and city['reinforcement_available']
        url = '/api/v1' + root + '/season'
        assert citizen.get(url).json()['days'] == (days or 120)
        assert admin_command(gm, root + '/advance', dict(seconds=600, reason=reason)).status_code == 403
        grant = dict(city_id=joined.json()['result']['city_id'], amounts={'steel': 1000}, reason=reason)
        assert admin_command(gm, root + '/resources', grant).status_code == 403
        path = root + '/season/rollover'
        successor = dict(name='Second winter', reason=reason)
        assert admin_command(citizen, path, successor).status_code == 403
        assert admin_command(gm, path, successor).status_code == 409
        order = command(citizen, f'/{wid}/city/construction', dict(plot=2, building='coal_mine'))
        assert order.status_code == 200, order.text
        with sessions.begin() as db:
            clock = db.get_one(WorldClock, wid, with_for_update=True)
            assert not clock.paused and clock.speed == speed
            clock.game_us = 6 * 3600 * 1000000
        for _ in range(12):
            process_world(wid)
            rows = citizen.get(url + '/standings').json()
            if rows[0]['score']:
                break
        assert rows[0]['score'] == rows[0]['breakdown']['economy'] == 30
        if days != 90:
            return
        with sessions.begin() as db:
            db.get_one(WorldClock, wid, with_for_update=True).game_us = days * DAY_US
        for _ in range(64):
            process_world(wid)
            with sessions() as db:
                if db.get(FinalStandings, wid):
                    break
        assert citizen.get(url + '/standings').json() == rows
        key = uuid4()
        result = admin_command(gm, path, successor, key)
        assert result.status_code == 201, result.text
        assert admin_command(gm, path, successor, key).json() == result.json()
        next_id = UUID(result.json()['world_id'])
        with sessions() as db:
            new = db.get_one(World, next_id)
            assert new.mode == 'public' and new.catalog_id == db.get_one(World, wid).catalog_id
            assert not db.get_one(WorldClock, next_id).paused
        assert command(citizen, f'/{next_id}/join', dict(city_name='Next city', faction='iron_rail')).status_code == 200
        assert citizen.get(f'/api/v1/worlds/{next_id}/season/standings').json()[0]['score'] == 0


def test_operator_cli_public_season_keeps_clock_and_seed_controls_private():
    with player(admin=True) as gm, player() as citizen:
        args = [sys.executable, '-m', 'app.admin.bootstrap', 'create-world', '--actor',
                gm.get('/api/v1/auth/session').json()['email'], '--mode', 'public',
                '--name', 'Multiplayer CLI', '--ruleset', 'multiplayer-1', '--season-days', '119',
                '--reason', 'Verify public operator workflow']
        for option in (['--seed', '46'], ['--manual-clock']):
            rejected = subprocess.run(args + option, capture_output=True, text=True)
            assert rejected.returncode == 2 and 'development' in rejected.stderr
        result = subprocess.run(args, capture_output=True, text=True, check=True)
        wid = json.loads(result.stdout)['world_id']
        assert command(citizen, f'/{wid}/join', dict(city_name='Free city', faction='black_oil')).status_code == 200
        assert citizen.get(f'/api/v1/worlds/{wid}/season').json()['days'] == 119
