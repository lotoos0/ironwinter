from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.cities.models import Ledger
from app.database import sessions
from app.economy.engine import INVENTORY_DENOMINATOR
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.military.models import Army
from app.npc.models import Camp
from app.worlds.models import WorldClock
from app.worker import process_world
from tests.test_city import admin_command, command, player
from tests.test_expeditions import attack
from tests.test_military import recruit
from tests.test_scout_missions import send


def run_expedition(speed, *, faction='foundry', ruleset='frontier-1', with_quests=False):
    with player(admin=True) as operator, player() as observer:
        created = admin_command(operator, '/worlds', dict(name='Winter expedition', mode='development',
            ruleset=ruleset, seed='46', speed=speed, manual_clock=True, season_days=120 if with_quests else None,
            reason='Repeat a lone-player expedition'))
        assert created.status_code == 201, created.text
        wid = UUID(created.json()['world_id'])
        quest_url = f'/api/v1/worlds/{wid}/quests'
        quest_path = f'/{wid}/quests/claim'

        def claim(quest):
            view = next(row for row in operator.get(quest_url).json() if row['quest'] == quest)
            assert view['completed'] and not view['claimed']
            body = dict(quest=quest, period_start_us=view['period_start_us'])
            key = uuid4()
            sent = command(operator, quest_path, body, key)
            assert sent.status_code == 200, sent.text
            assert command(operator, quest_path, body, key).json() == sent.json()
            assert command(operator, quest_path, body).json()['detail'] == 'quest_already_claimed'

        def advance(seconds):
            response = admin_command(operator, f'/worlds/{wid}/advance',
                                     dict(seconds=seconds, reason='Advance the expedition scenario'))
            assert response.status_code == 200, response.text
            assert response.json()['clock']['speed'] == speed
            for _ in range(12):
                process_world(wid)

        joined = command(operator, f'/{wid}/join', dict(city_name='Survey Hearth', faction=faction))
        assert joined.status_code == 200, joined.text
        cid = UUID(joined.json()['result']['city_id'])
        if with_quests:
            assert observer.get(quest_url).status_code == 404
            assert command(operator, quest_path, dict(quest='build', period_start_us=0)).json()['detail'] == 'quest_incomplete'
        assert command(operator, f'/{wid}/city/construction', dict(plot=2, building='barracks')).status_code == 200
        advance(600)
        if with_quests:
            claim('build')
        assert recruit(operator, wid, count=6).status_code == 200
        advance(9000)
        if with_quests:
            claim('recruit')
        assert command(operator, f'/{wid}/city/survival', dict(setting=1, automation=True, reserve_hours=1,
            priorities=['heating', 'food', 'construction', 'extraction', 'industry', 'civic'])).status_code == 200
        formed = command(operator, f'/{wid}/armies', dict(name='Survey patrol'))
        assert formed.status_code == 200, formed.text
        army = formed.json()['result']['army_id']
        with sessions() as db:
            garrison = db.scalars(select(Army).where(Army.world_id == wid, Army.kind == 'garrison')).one()
            position = db.get_one(CityPosition, (wid, cid))
            camp = db.scalars(select(Camp).where(Camp.world_id == wid, Camp.x == position.x + 4,
                                                Camp.y == position.y + 4)).one()
        assert command(operator, f'/{wid}/armies/transfer', dict(source_id=str(garrison.id),
            target_id=army, unit='frost_riflemen', count=5)).status_code == 200

        def finish(mid):
            with sessions() as db:
                mission = db.get_one(Mission, mid)
                end = mission.started_us + decode(mission).duration_us
                now = db.get_one(WorldClock, wid).game_us
            advance((end - now + 999_999) // 1_000_000)

        finish(send(operator, wid, dict(army_id=army, x=camp.x, y=camp.y)))
        key = uuid4()
        mid = attack(operator, wid, army, camp.id, key)
        assert attack(operator, wid, army, camp.id, key) == mid
        finish(mid)
        with sessions() as db:
            mission = db.get_one(Mission, mid)
            assert mission.status == 'completed' and mission.outcome == 'victory' and mission.delivered
            assert db.get_one(Camp, camp.id).phase == 'ruins'
            rows = list(db.scalars(select(Ledger).where(Ledger.world_id == wid, Ledger.correlation_id == mid,
                                                       Ledger.reason == 'expedition_loot')))
            assert rows and all(row.city_id == cid and row.delta > 0 for row in rows)
            assert len({row.resource for row in rows}) == len(rows)
            assert {row.resource: row.delta * INVENTORY_DENOMINATOR for row in rows} == mission.delivered
            bid = mission.battle_id
            outcome = (mission.outcome, dict(mission.delivered))
        replay = operator.get(f'/api/v1/worlds/{wid}/reports/{bid}/replay')
        assert replay.status_code == 200 and replay.json()['matches']
        if with_quests:
            claim('expedition')
            ranking_url = f'/api/v1/worlds/{wid}/season/standings'
            assert observer.get(ranking_url).status_code == 404
            standing, = operator.get(ranking_url).json()
            assert standing['rank'] == 1 and standing['id'] == str(cid)
            military, economy = (200, 30) if ruleset == 'multiplayer-1' else (10, 2)
            assert standing['score'] == military + economy
            assert standing['breakdown'] == dict(territory=0, holdings=0, military=military,
                                                 economy=economy, research=0)
            assert operator.get(ranking_url + '?offset=25').json() == []
            advance(86400)
            assert command(operator, quest_path, dict(quest='recruit', period_start_us=0)).json()['detail'] == 'quest_period_ended'
            daily = next(row for row in operator.get(quest_url).json() if row['quest'] == 'recruit')
            assert not daily['claimed'] and not daily['completed']
            history = operator.get(quest_url + '/history')
            assert history.status_code == 200 and {row['quest'] for row in history.json()} == {
                'build', 'recruit', 'expedition',
            }
            assert operator.get(quest_url + '/history?offset=25').json() == []
            assert observer.get(quest_url + '/history').status_code == 404
        return outcome


@pytest.mark.parametrize('speed', [1, 5, 10])
def test_sole_player_completes_paid_expedition_on_manual_development_clock(speed):
    run_expedition(speed)


def test_independent_seeded_expeditions_produce_the_same_result():
    assert run_expedition(5) == run_expedition(5)


@pytest.mark.parametrize('faction', ['black_oil', 'iron_rail', 'eternal_flame', 'foundry'])
@pytest.mark.parametrize('speed', [1, 5, 10])
def test_paid_expedition_with_current_catalog_faction_rules(faction, speed):
    run_expedition(speed, faction=faction, ruleset='civic-progression-1')


def test_paid_construction_recruitment_and_expedition_unlock_quest_claims():
    run_expedition(1, ruleset='civic-progression-1', with_quests=True)


@pytest.mark.parametrize('faction', ['black_oil', 'iron_rail', 'eternal_flame', 'foundry'])
@pytest.mark.parametrize('speed', [1, 5, 10])
def test_multiplayer_season_expedition_score_and_quests(faction, speed):
    run_expedition(speed, faction=faction, ruleset='multiplayer-1', with_quests=True)
