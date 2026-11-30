from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.cities.models import City
from app.commanders.models import Commander, CommanderReward, EquipmentLedger
from app.content import catalog_id, load_catalog
from app.database import sessions
from app.economy.kernel import settle_economy_timeline
from app.economy.models import EconomyCheckpoint
from app.economy.persistence import load_state
from app.simulation.models import Job
from app.worker import process_world
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_commanders_api import acquire, listing
from tests.test_m4_progression import advance
from tests.test_military import setup as military_setup
from tests.test_research import setup


def hire(operator, wid):
    candidate = min(listing(operator, wid)['candidates'], key=lambda c: c['credits_milli'])
    response = acquire(operator, wid, candidate['id'])
    assert response.status_code == 200, response.text
    return candidate['id']


def assign(operator, wid, cid, officer, role):
    response = command(operator, f'/{wid}/commanders/change', {'commander_id': officer,
        'action': 'assign', 'role': role, 'target_id': str(cid)})
    assert response.status_code == 200, response.text


def test_research_projection_never_writes_and_completion_records_exact_time_once():
    assert catalog_id(load_catalog('building-research-1')) == '0b55cd0d8a76bfb5191d4a9fc07c8cbecdaa37348ca10d70c737ae4a7bef13a9'
    assert load_catalog('building-research-1').commanders.civic_rewards is None
    with player(admin=True) as operator:
        wid = setup(operator, ruleset='civic-progression-1')
        cid = UUID(operator.get(f'/api/v1/worlds/{wid}/city').json()['id'])
        officer = hire(operator, wid)
        assign(operator, wid, cid, officer, 'research')
        response = command(operator, f'/{wid}/research', {'technology': 'hydroponics'})
        assert response.status_code == 200, response.text
        jid = UUID(response.json()['result']['job_id'])
        with sessions.begin() as db:
            clock = db.get(WorldClock, wid)
            clock.game_us += 7200 * 1000000
            prior_checkpoint = db.get(EconomyCheckpoint, (wid, cid)).settled_us
        for _ in range(3):
            view = listing(operator, wid)['commanders'][0]
            assert view['experience'] == 120 and view['level'] == 2 and view['skill_points'] == 1
        with sessions() as db:
            assert db.get(Commander, UUID(officer)).experience == 0
            assert db.get(Job, jid).status == 'active'
            assert db.get(EconomyCheckpoint, (wid, cid)).settled_us == prior_checkpoint
            assert db.scalar(select(func.count()).select_from(CommanderReward).where(CommanderReward.world_id == wid)) == 0
        process_world(wid)
        process_world(wid)
        with sessions() as db:
            row = db.get(Commander, UUID(officer))
            assert row.experience == 120
            reward = db.scalar(select(CommanderReward).where(CommanderReward.commander_id == row.id))
            assert reward.source == 'civic:research' and reward.experience == 120
            assert reward.game_us == db.get(Job, jid).due_us
            assert db.scalar(select(func.count()).select_from(CommanderReward).where(CommanderReward.world_id == wid)) == 1
        # Cancellation provides no experience; changing role settles the old work first.
        next_study = command(operator, f'/{wid}/research', {'technology': 'coal_processing'})
        assert next_study.status_code == 200, next_study.text
        cancelled = command(operator, f"/{wid}/jobs/{next_study.json()['result']['job_id']}/cancel", {})
        assert cancelled.status_code == 200
        assert listing(operator, wid)['commanders'][0]['experience'] == 120
        learned = command(operator, f'/{wid}/commanders/change', {'commander_id': officer,
            'action': 'learn', 'skill': 'intelligence_training'})
        assert learned.status_code == 200, learned.text


def test_industry_crafting_pays_real_costs_rollback_idempotency_daily_diminishing_and_restart():
    with player(admin=True) as operator:
        with patch('app.worlds.service.secrets.randbits', return_value=46):
            wid, cid = military_setup(operator, ruleset='civic-progression-1')
        for plot, kind in [(1, 'command_center'), (3, 'iron_mine'), (4, 'steelworks'),
                           (5, 'power_plant'), (6, 'workshop')]:
            built = command(operator, f'/{wid}/city/construction', {'plot': plot, 'building': kind})
            assert built.status_code == 200, built.text
            advance(operator, wid, 1200)
        officer = hire(operator, wid)
        assign(operator, wid, cid, officer, 'industry')
        before = listing(operator, wid)
        with patch('app.commanders.service.notify', side_effect=RuntimeError('interrupted civic craft')):
            with pytest.raises(RuntimeError, match='interrupted civic craft'):
                command(operator, f'/{wid}/equipment/craft', {'item': 'field_rifle'})
        assert listing(operator, wid)['balances'] == before['balances']
        assert listing(operator, wid)['commanders'][0]['experience'] == 0
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(CommanderReward).where(CommanderReward.world_id == wid)) == 0
            assert db.scalar(select(func.count()).select_from(EquipmentLedger).where(EquipmentLedger.world_id == wid)) == 0
        gains = []
        for _ in range(11):
            key = uuid4()
            made = command(operator, f'/{wid}/equipment/craft', {'item': 'field_rifle'}, key)
            assert made.status_code == 200, made.text
            assert command(operator, f'/{wid}/equipment/craft', {'item': 'field_rifle'}, key).json() == made.json()
            xp = listing(operator, wid)['commanders'][0]['experience']
            gains.append(xp - sum(gains))
        assert gains == [60, 30, 20, 15, 12, 10, 8, 7, 6, 6, 0]
        after = listing(operator, wid)
        assert after['inventory']['field_rifle'] == 11 and after['commanders'][0]['level'] == 2
        assert after['balances']['credits'] == before['balances']['credits'] - 110000
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(CommanderReward).where(CommanderReward.world_id == wid)) == 11
        advance(operator, wid, 86400)
        process_world(wid)
        assert command(operator, f'/{wid}/equipment/craft', {'item': 'field_rifle'}).status_code == 200
        assert listing(operator, wid)['commanders'][0]['experience'] == sum(gains) + 60


def test_level_growth_reward_is_identical_in_batched_and_segmented_research_settlement():
    with player(admin=True) as operator:
        records = []
        for segmented in [False, True]:
            with patch('app.worlds.service.secrets.randbits', return_value=46):
                wid = setup(operator, ruleset='civic-progression-1')
            cid = UUID(operator.get(f'/api/v1/worlds/{wid}/city').json()['id'])
            officer = hire(operator, wid)
            # Explicit level-boundary fixture; gameplay has no XP-grant request.
            with sessions.begin() as db:
                db.get(Commander, UUID(officer)).experience = 2490
            assign(operator, wid, cid, officer, 'research')
            before = listing(operator, wid)['commanders'][0]
            response = command(operator, f'/{wid}/research', {'technology': 'hydroponics'})
            assert response.status_code == 200, response.text
            target = 18000 * 1000000
            for _ in range(100):
                with sessions.begin() as db:
                    world = db.scalar(select(World).where(World.id == wid).with_for_update())
                    db.get(WorldClock, wid).game_us = target
                    state, _ = settle_economy_timeline(db, world, db.get(City, cid), world_catalog(db, world),
                                                     target, max_segments=1 if segmented else 128)
                    done = state.time_us == target
                if done:
                    break
            else:
                raise AssertionError('Bounded settlement never completed')
            current = listing(operator, wid)['commanders'][0]
            assert current['experience'] == 2610 and current['level'] == 6
            assert all(current['attributes'][a] == v + 1 for a, v in before['attributes'].items())
            assert current['civic_effects']['research_speed_permille'] > before['civic_effects']['research_speed_permille']
            with sessions() as db:
                world = db.get(World, wid)
                state = load_state(db, world, db.get(City, cid), world_catalog(db, world))
                reward = db.scalar(select(CommanderReward).where(CommanderReward.world_id == wid))
                records.append((dict(state.stocks), state.population, state.commander_research_permille,
                                reward.game_us, reward.experience))
        assert records[0] == records[1]


def test_research_reward_and_job_rollback_together_then_role_change_rewards_previous_assignment():
    with player(admin=True) as operator:
        wid = setup(operator, ruleset='civic-progression-1')
        cid = UUID(operator.get(f'/api/v1/worlds/{wid}/city').json()['id'])
        officer = hire(operator, wid)
        assign(operator, wid, cid, officer, 'research')
        response = command(operator, f'/{wid}/research', {'technology': 'hydroponics'})
        assert response.status_code == 200, response.text
        jid = UUID(response.json()['result']['job_id'])
        with sessions.begin() as db:
            clock = db.get(WorldClock, wid)
            clock.game_us += 7200 * 1000000
            target = clock.game_us
        with patch('app.economy.kernel.save_state', side_effect=RuntimeError('interrupted research settlement')):
            with pytest.raises(RuntimeError, match='interrupted research settlement'):
                with sessions.begin() as db:
                    world = db.scalar(select(World).where(World.id == wid).with_for_update())
                    settle_economy_timeline(db, world, db.get(City, cid), world_catalog(db, world), target)
        with sessions() as db:
            assert db.get(Commander, UUID(officer)).experience == 0
            assert db.get(Job, jid).status == 'active'
            assert db.scalar(select(func.count()).select_from(CommanderReward).where(CommanderReward.world_id == wid)) == 0
        # The command settles the completed study while still in the old role.
        assign(operator, wid, cid, officer, 'industry')
        current = listing(operator, wid)['commanders'][0]
        assert current['experience'] == 120 and current['role'] == 'industry'
        response = command(operator, f'/{wid}/research', {'technology': 'coal_processing'})
        assert response.status_code == 200, response.text
        advance(operator, wid, 7200)
        assert listing(operator, wid)['commanders'][0]['experience'] == 120
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(CommanderReward).where(CommanderReward.world_id == wid)) == 1
