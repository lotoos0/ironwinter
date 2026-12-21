from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.database import sessions
from app.npc.raids import Raid
from app.season_clock import DAY_US
from app.standings import FinalStandings
from app.worker import process_world
from app.worlds.models import WorldClock
from tests.test_city import admin_command, command, player
from tests.test_m4_progression import advance
from tests.test_military import recruit


@pytest.mark.parametrize('ruleset,score', [('raids-1', 2), ('multiplayer-1', 30)])
def test_final_winter_achievement_uses_the_actual_city_defense(ruleset, score):
    with player(admin=True) as operator:
        created = admin_command(operator, '/worlds', dict(name='Winter Defense', mode='development',
            ruleset=ruleset, seed='46', manual_clock=True, season_days=120,
            reason='Verify a Final Winter raid defense'))
        assert created.status_code == 201, created.text
        wid = UUID(created.json()['world_id'])
        moved = admin_command(operator, f'/worlds/{wid}/advance',
                              dict(seconds=90 * 86400, reason='Start the Final Winter defense scenario'))
        assert moved.status_code == 200
        for _ in range(24):
            process_world(wid)
        joined = command(operator, f'/{wid}/join', dict(faction='foundry', city_name='Winter Hearth'))
        assert joined.status_code == 200, joined.text
        path = f'/{wid}/quests/claim'
        body = dict(quest='repel_raid', period_start_us=90 * DAY_US)
        assert command(operator, path, body).json()['detail'] == 'quest_incomplete'
        assert command(operator, f'/{wid}/city/construction', dict(plot=2, building='barracks')).status_code == 200
        advance(operator, wid, 600)
        result = recruit(operator, wid, count=10)
        assert result.status_code == 200, result.text
        advance(operator, wid, 18000)
        with sessions() as db:
            rid = db.scalars(select(Raid.id).where(Raid.world_id == wid)).one()
        for expected in ('warning', 'outbound', 'returning'):
            with sessions() as db:
                raid = db.get_one(Raid, rid)
                now = db.get_one(WorldClock, wid).game_us
                seconds = (raid.due_us - now + 999_999) // 1_000_000
            advance(operator, wid, seconds)
            with sessions() as db:
                raid = db.get_one(Raid, rid)
                assert raid.phase == expected, (raid.phase, raid.outcome)
        assert raid.outcome in ('held', 'raiders_defeated')
        key = uuid4()
        claimed = command(operator, path, body, key)
        assert claimed.status_code == 200, claimed.text
        assert command(operator, path, body, key).json() == claimed.json()
        assert command(operator, path, body).json()['detail'] == 'quest_already_claimed'
        with sessions() as db:
            now = db.get_one(WorldClock, wid).game_us
        advance(operator, wid, (120 * DAY_US - now) // 1_000_000)
        season_url = f'/api/v1/worlds/{wid}/season'
        for _ in range(32):
            process_world(wid)
            with sessions() as db:
                if db.get(FinalStandings, wid):
                    break
        season = operator.get(season_url).json()
        assert season['archived'] and season['phase'] is None
        row, = operator.get(season_url + '/standings').json()
        assert row['name'] == 'Winter Hearth' and row['rank'] == 1 and row['score'] == score
        medal, = operator.get('/api/v1/worlds/season/medals').json()
        assert medal['world_id'] == str(wid) and medal['place'] == 1
        successor = admin_command(operator, f'/worlds/{wid}/season/rollover',
                                  dict(name='Winter after the thaw', reason='Verify a clean season reset'))
        assert successor.status_code == 201, successor.text
        new_id = successor.json()['world_id']
        new_url = f'/api/v1/worlds/{new_id}'
        assert operator.get(new_url + '/city').status_code == 404
        assert command(operator, f'/{new_id}/join',
                       dict(faction='foundry', city_name='New Hearth')).status_code == 200
        next_season = operator.get(new_url + '/season').json()
        assert next_season['game_us'] == 0 and next_season['phase'] == 'awakening'
        new_row, = operator.get(new_url + '/season/standings').json()
        assert new_row['score'] == 0
        assert operator.get(new_url + '/quests/history').json() == []
        old_history = operator.get(f'/api/v1/worlds/{wid}/quests/history').json()
        assert len(old_history) == 1 and old_history[0]['quest'] == 'repel_raid'
        assert operator.get('/api/v1/worlds/season/medals').json() == [medal]
