from uuid import UUID, uuid4

from sqlalchemy import select

from app.admin.models import AdminAudit
from app.database import sessions
from app.season_clock import DAY_US
from app.standings import FinalStandings
from app.worker import process_world
from tests.test_city import admin_command, command, player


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
        assert operator.get(url).status_code == 404
        assert citizen.get(url).status_code == 404
        for world_id in (wid, other):
            assert command(operator, f'/{world_id}/join',
                           dict(city_name='Settlement', faction='foundry')).status_code == 200
        assert command(operator, f'/{wid}/city/construction',
                       dict(plot=2, building='coal_mine')).status_code == 200
        assert operator.get(f'/api/v1/worlds/{other}/season').json() is None
        assert operator.get(url).json() == dict(start_us=0, end_us=120 * DAY_US, game_us=0, days=120,
                                              phase='awakening')
        for days, phase in [(15, 'expansion'), (30, 'resource_wars'), (45, 'final_winter'), (30, None)]:
            advanced = admin_command(operator, f'/worlds/{wid}/advance',
                                     dict(seconds=days * 86400, reason='Advance to the next season boundary'))
            assert advanced.status_code == 200, advanced.text
            assert operator.get(url).json()['phase'] == phase
        with player(admin=True) as late:
            assert command(late, f'/{wid}/join', dict(city_name='Late arrival', faction='foundry')).status_code == 200
        process_world(UUID(wid))
        standings_url = url + '/standings'
        archived = operator.get(standings_url).json()
        row, = archived
        assert row['name'] == 'Settlement' and row['score'] == 2 and row['rank'] == 1
        assert command(operator, f'/{wid}/city/construction', dict(plot=3, building='coal_mine')).status_code == 200
        assert admin_command(operator, f'/worlds/{wid}/advance',
                             dict(seconds=600, reason='Verify archive after later construction')).status_code == 200
        process_world(UUID(wid))
        assert operator.get(standings_url).json() == archived
        with sessions() as db:
            audit = db.scalars(select(AdminAudit).where(AdminAudit.world_id == UUID(wid),
                                                       AdminAudit.action == 'world_created')).one()
            assert audit.details['season_days'] == 120
            assert db.get_one(FinalStandings, UUID(wid)).ended_us == 120 * DAY_US
            assert db.get(FinalStandings, UUID(other)) is None
