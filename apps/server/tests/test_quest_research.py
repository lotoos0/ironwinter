from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

from sqlalchemy import select

from app.database import sessions
from app.quests import QuestClaim
from app.season_clock import DAY_US
from app.simulation.models import Job
from app.worlds.models import WorldClock
from tests.test_city import admin_command, command, player
from tests.test_m4_progression import advance


def test_paid_research_grants_one_achievement_and_expires_at_week_boundary():
    with player(admin=True) as operator:
        created = admin_command(operator, '/worlds', dict(name='Research winter', mode='development',
                                 ruleset='civic-progression-1', manual_clock=True, season_days=120,
                                 seed='46', reason='Verify weekly research achievement'))
        assert created.status_code == 201, created.text
        wid = UUID(created.json()['world_id'])
        joined = command(operator, f'/{wid}/join', dict(faction='foundry', city_name='Research Hearth'))
        assert joined.status_code == 200, joined.text
        for plot, building in [(1, 'command_center'), (4, 'research_institute')]:
            built = command(operator, f'/{wid}/city/construction', dict(plot=plot, building=building))
            assert built.status_code == 200, built.text
            advance(operator, wid, 1200)
        path = f'/{wid}/quests'
        body = dict(quest='research', period_start_us=0)
        started = command(operator, f'/{wid}/research', dict(technology='coal_processing'))
        assert started.status_code == 200, started.text
        assert command(operator, path + '/claim', body).json()['detail'] == 'quest_incomplete'
        advance(operator, wid, 7200)
        job_id = UUID(started.json()['result']['job_id'])
        with sessions() as db:
            assert db.get_one(Job, job_id).status == 'completed'
        keys = [uuid4(), uuid4()]
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda key: command(operator, path + '/claim', body, key), keys))
        assert sorted(reply.status_code for reply in replies) == [200, 409]
        winner = next(i for i, reply in enumerate(replies) if reply.status_code == 200)
        assert command(operator, path + '/claim', body, keys[winner]).json() == replies[winner].json()
        with sessions() as db:
            claim = db.scalars(select(QuestClaim).where(QuestClaim.world_id == wid)).one()
            assert claim.quest == 'research' and claim.evidence_id == job_id
            now = db.get_one(WorldClock, wid).game_us
        advance(operator, wid, (7 * DAY_US - now) // 1_000_000)
        assert command(operator, path + '/claim', body).json()['detail'] == 'quest_period_ended'
        quests = operator.get('/api/v1/worlds' + path).json()
        weekly = next(row for row in quests if row['quest'] == 'research')
        assert weekly['period_start_us'] == 7 * DAY_US
        assert not weekly['completed'] and not weekly['claimed']
        assert command(operator, path + '/claim', dict(body, period_start_us=7 * DAY_US)).json()['detail'] == 'quest_incomplete'
        history = operator.get('/api/v1/worlds' + path + '/history').json()
        assert len(history) == 1 and history[0]['quest'] == 'research'
        standing, = operator.get(f'/api/v1/worlds/{wid}/season/standings').json()
        assert standing['score'] == 9
        assert standing['breakdown']['research'] == 5 and standing['breakdown']['economy'] == 4
