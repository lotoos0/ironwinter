from unittest.mock import patch
from uuid import UUID
from uuid import uuid4
from sqlalchemy import select
import pytest

from app.cities.models import City
from app.commanders.models import Commander
from app.commanders import engine as commander_engine
from app.content import load_catalog
from app.database import sessions
from app.economy.kernel import project_timeline, work_orders
from app.economy.engine import FACTOR
from app.economy.models import EconomyCheckpoint
from app.economy.persistence import load_state
from app.economy.timeline import research_factor, research_speed_bonus
from app.simulation.models import Job, ScheduledEvent
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_commanders_api import acquire, listing, prepared
from tests.test_m4_progression import advance
from tests.test_commanders_engine import rules
from tests.test_economy_engine import city as simulation_city


def test_civic_maximums_respect_shared_research_cap_and_reject_injected_derived_bonus():
    content = rules()
    commander = commander_engine.Commander(uuid4(), 'mythic',
        dict.fromkeys(commander_engine.ATTRIBUTES, 100), role='industry', target=uuid4())
    assert commander_engine.civic_effects(commander, content, 0) == {
        'industrial_output_permille': 200, 'research_speed_permille': 0}
    commander.role = 'research'
    effect = commander_engine.civic_effects(commander, content, 0)
    assert effect == {'industrial_output_permille': 0, 'research_speed_permille': 200}
    state = simulation_city()
    state.faction = 'foundry'
    state.commander_research_permille = effect['research_speed_permille']
    state.research_support_permille = 300
    catalog = load_catalog('commanders-1')
    assert research_speed_bonus(state, catalog) == 500
    state.commander_research_permille = 201
    with pytest.raises(ValueError, match='commander research'):
        research_speed_bonus(state, catalog)


def test_real_civic_assignments_settle_history_then_change_industry_and_research_wakes():
    with player(admin=True) as operator:
        with patch('app.worlds.service.secrets.randbits', return_value=46):
            wid, cid = prepared(operator)
        assert command(operator, f'/{wid}/city/survival', {'setting': 1, 'automation': True,
            'reserve_hours': 1, 'priorities': ['heating', 'food', 'civic', 'industry', 'construction', 'extraction']}).status_code == 200
        for plot, building in [(1, 'command_center'), (3, 'iron_mine'), (4, 'steelworks'),
                               (5, 'power_plant'), (6, 'workshop'), (7, 'research_institute')]:
            response = command(operator, f'/{wid}/city/construction', {'plot': plot, 'building': building})
            assert response.status_code == 200, response.text
            advance(operator, wid, 1200)
        option = min(listing(operator, wid)['candidates'], key=lambda c: c['credits_milli'])
        assert acquire(operator, wid, option['id']).status_code == 200
        # Move only the isolated test clock, leaving settlement to the real command.
        with sessions.begin() as db:
            world, city = db.get(World, wid), db.get(City, cid)
            target = db.get(WorldClock, wid).game_us + 1000000
            expected, _, _ = project_timeline(db, world, city, world_catalog(db, world), target)
            totals = {r: expected.total(r) for r in expected.stocks}
            db.get(WorldClock, wid).game_us = target
        assigned = command(operator, f'/{wid}/commanders/change', {'commander_id': option['id'],
            'action': 'assign', 'role': 'industry', 'target_id': str(cid)})
        assert assigned.status_code == 200, assigned.text
        effect = listing(operator, wid)['commanders'][0]['civic_effects']['industrial_output_permille']
        assert effect > 0
        with sessions() as db:
            world, city = db.get(World, wid), db.get(City, cid)
            catalog = world_catalog(db, world)
            state = load_state(db, world, city, catalog)
            assert state.time_us == target and state.commander_industry_permille == effect
            assert {r: state.total(r) for r in state.stocks} == totals
            steel = next(f for f in state.plan.flows if f.identifier == '4')
            base = catalog.buildings['steelworks'].economy.recipe.outputs_per_hour['steel']
            assert steel.outputs['steel'] == base * (1100 + effect) // 1000
            payload = db.get(EconomyCheckpoint, (wid, cid)).payload['state']
            assert 'commander_industry_permille' not in payload and 'commander_research_permille' not in payload
        started = command(operator, f'/{wid}/research', {'technology': 'hydroponics'})
        assert started.status_code == 200, started.text
        jid = UUID(started.json()['result']['job_id'])
        with sessions.begin() as db:
            world, city = db.get(World, wid), db.get(City, cid)
            catalog = world_catalog(db, world)
            target = db.get(WorldClock, wid).game_us + 1000000
            expected, expected_jobs, _ = project_timeline(db, world, city, catalog, target)
            expected_job = next(j for j in expected_jobs if j.identifier == str(jid))
            old_factor = research_factor(expected, catalog, 7)
            db.get(WorldClock, wid).game_us = target
        assigned = command(operator, f'/{wid}/commanders/change', {'commander_id': option['id'],
            'action': 'assign', 'role': 'research', 'target_id': str(cid)})
        assert assigned.status_code == 200, assigned.text
        with sessions() as db:
            world, city = db.get(World, wid), db.get(City, cid)
            catalog = world_catalog(db, world)
            state = load_state(db, world, city, catalog)
            job = db.get(Job, jid)
            assert job.remaining_work_us == expected_job.remaining_work_us
            assert job.work_residual == expected_job.work_residual
            assert state.commander_industry_permille == 0 and state.commander_research_permille > 0
            factor = research_factor(state, catalog, 7)
            assert factor > old_factor > 0
            _, orders = work_orders(db, world, city)
            order = next(j for j in orders if j.identifier == str(jid))
            expected_due = target + (order.remaining_work_us * FACTOR - order.work_residual + factor - 1) // factor
            assert job.due_us == expected_due
            event = db.scalar(select(ScheduledEvent).where(ScheduledEvent.job_id == jid, ScheduledEvent.done.is_(False)))
            assert event is not None and event.due_us == job.due_us
            assert db.get(Commander, UUID(option['id'])).role == 'research'
        other = next(c for c in listing(operator, wid)['candidates'] if c['id'] != option['id'])
        assert acquire(operator, wid, other['id']).status_code == 200
        conflict = command(operator, f'/{wid}/commanders/change', {'commander_id': other['id'],
            'action': 'assign', 'role': 'research', 'target_id': str(cid)})
        assert conflict.status_code == 409 and conflict.json()['detail'] == 'commander_role_occupied'
