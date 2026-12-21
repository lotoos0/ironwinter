from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.database import sessions
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.military.models import Army
from app.outposts.models import Outpost
from app.quests import QuestClaim
from app.season_clock import DAY_US
from app.standings import FinalStandings
from app.worker import process_world
from app.worlds.models import WorldClock
from tests.test_city import admin_command, command, player
from tests.test_m4_progression import advance, finish, sent


@pytest.mark.parametrize('ruleset', ['outposts-1', 'multiplayer-1'])
def test_resource_wars_objective_requires_a_paid_deposit_and_a_full_day_of_control(ruleset):
    with player(admin=True) as operator:
        created = admin_command(operator, '/worlds', dict(name='Resource Wars', mode='development',
            ruleset=ruleset, seed='1213', manual_clock=True, season_days=120,
            reason='Verify a paid strategic deposit objective'))
        assert created.status_code == 201, created.text
        wid = UUID(created.json()['world_id'])
        joined = command(operator, f'/{wid}/join', dict(city_name='Deposit Hearth', faction='foundry'))
        assert joined.status_code == 200, joined.text
        cid = UUID(joined.json()['result']['city_id'])
        assert command(operator, f'/{wid}/city/survival', dict(setting=1, automation=True, reserve_hours=1,
            priorities=['heating', 'food', 'industry', 'civic', 'construction', 'extraction'])).status_code == 200
        for plot, building in [(1, 'command_center'), (2, 'iron_mine'), (3, 'steelworks'), (4, 'vehicle_factory')]:
            built = command(operator, f'/{wid}/city/construction', dict(plot=plot, building=building))
            assert built.status_code == 200, built.text
            advance(operator, wid, 1200)
        recruited = command(operator, f'/{wid}/military/recruit', dict(plot=4, unit='supply_crawler', count=1))
        assert recruited.status_code == 200, recruited.text
        advance(operator, wid, 9000)
        formed = command(operator, f'/{wid}/armies', dict(name='Pioneer Column'))
        assert formed.status_code == 200, formed.text
        aid = formed.json()['result']['army_id']
        with sessions() as db:
            position = db.get_one(CityPosition, (wid, cid))
            garrison = db.scalars(select(Army).where(Army.world_id == wid, Army.kind == 'garrison')).one()
        moved = command(operator, f'/{wid}/armies/transfer', dict(source_id=str(garrison.id), target_id=aid,
                        unit='supply_crawler', count=1))
        assert moved.status_code == 200, moved.text
        mid = sent(operator, wid, 'outposts/found', dict(army_id=aid, kind='mining', name='Coal Reach',
                                                       x=position.x + 3, y=position.y))
        finish(operator, wid, mid)
        with sessions() as db:
            oid = db.get_one(Mission, mid).outpost_id
            assert oid is not None and db.get_one(Outpost, oid).deposit == 'coal'
            now = db.get_one(WorldClock, wid).game_us
        url = f'/api/v1/worlds/{wid}/quests'
        path = f'/{wid}/quests/claim'
        body = dict(quest='hold_deposit', period_start_us=45 * DAY_US)
        assert all(row['quest'] != body['quest'] for row in operator.get(url).json())

        def jump(seconds):
            moved = admin_command(operator, f'/worlds/{wid}/advance',
                                  dict(seconds=seconds, reason='Advance the seasonal objective clock'))
            assert moved.status_code == 200, moved.text

        jump((46 * DAY_US - now) // 1_000_000 - 1)
        assert command(operator, path, body).json()['detail'] == 'quest_incomplete'
        jump(1)
        key = uuid4()
        earned = command(operator, path, body, key)
        assert earned.status_code == 200, earned.text
        standing, = operator.get(f'/api/v1/worlds/{wid}/season/standings').json()
        weighted = ruleset == 'multiplayer-1'
        assert standing['breakdown']['territory'] == (300 if weighted else 10)
        assert standing['breakdown']['holdings'] == (1125 if weighted else 45)
        assert command(operator, path, body, key).json() == earned.json()
        assert command(operator, path, body).json()['detail'] == 'quest_already_claimed'
        with sessions() as db:
            claim = db.get_one(QuestClaim, (wid, cid, 'hold_deposit', 45 * DAY_US))
            assert claim.evidence_id == oid
        jump(44 * 86400)
        assert command(operator, path, body).json()['detail'] == 'quest_period_ended'
        if weighted:
            ranking = f'/api/v1/worlds/{wid}/season/standings'
            assert operator.get(ranking).json()[0]['breakdown']['holdings'] == 89 * 25
            jump(11 * 86400)
            capped, = operator.get(ranking).json()
            assert capped['breakdown']['holdings'] == 2500
            jump(19 * 86400)
            for _ in range(96):
                process_world(wid)
                with sessions() as db:
                    if db.get(FinalStandings, wid):
                        break
            assert operator.get(ranking).json() == [capped]
