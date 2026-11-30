"""Normal full-tree progression, not a grant-backed research fixture."""
import json
from unittest.mock import patch

import pytest
from sqlalchemy import func, select

from app.cities.models import Ledger
from app.content import load_catalog
from app.database import sessions
from app.simulation.models import Job
from tests.test_city import command, player
from tests.test_commanders_api import listing
from tests.test_m4_progression import advance
from tests.test_m5_mythic_progression import Progression
from tests.test_outpost_persistence import scenario


@pytest.mark.parametrize('faction', ['black_oil', 'iron_rail', 'eternal_flame', 'foundry'])
def test_normal_full_research_tree_and_offline_day(faction):
    catalog = load_catalog('civic-progression-1')
    nodes = catalog.research.technologies
    eligible = {name for name, node in nodes.items() if node.faction in {None, faction}}
    with player(admin=True) as operator:
        with patch('app.worlds.service.secrets.randbits', return_value=46):
            wid, _ = scenario(operator, with_post=False, mode='development', speed=10,
                              ruleset='civic-progression-1', faction=faction)
        progress = Progression(operator, wid)
        progress.build(0, 'generator')
        progress.priorities(['heating', 'food', 'construction', 'extraction', 'industry', 'civic'])
        for plot, kind in [(1, 'command_center'), (2, 'coal_mine'), (4, 'greenhouse'),
                           (5, 'iron_mine'), (6, 'steelworks'), (7, 'workshop'), (9, 'housing'),
                           (2, 'coal_mine'), (2, 'coal_mine'), (6, 'steelworks'),
                           (5, 'iron_mine'), (1, 'command_center'), (3, 'research_institute'),
                           (3, 'research_institute'), (3, 'research_institute')]:
            progress.build(plot, kind)
        progress.priorities(['heating', 'food', 'civic', 'construction', 'extraction', 'industry'])
        completed = set()
        while completed != eligible:
            available = sorted(name for name in eligible - completed
                               if set(nodes[name].requires) <= completed)
            assert available, ('Unreachable research', faction, eligible - completed)
            # Thermal improvements first reduce the cost of sustained operation;
            # every other prerequisite is still paid and completed normally.
            technology = min(available, key=lambda name: (nodes[name].branch != 'thermal', name))
            progress.funds({r: value * catalog.quantity_scale for r, value in nodes[technology].cost.items()})
            reply = command(operator, f'/{wid}/research', {'technology': technology})
            assert reply.status_code == 200, (technology, reply.text, progress.diagnostics())
            for _ in range(40):
                advance(operator, wid, 3600)
                if technology in listing(operator, wid)['researched']:
                    break
            else:
                raise AssertionError(('Research stalled', technology, progress.diagnostics()))
            completed.add(technology)
        before = operator.get(f'/api/v1/worlds/{wid}/research').json()
        assert {o['technology'] for o in before['options'] if o['status'] == 'completed'} == eligible
        assert len(eligible) == 37
        for technology in nodes.keys() - eligible:
            denied = command(operator, f'/{wid}/research', {'technology': technology})
            assert denied.status_code == 403 and denied.json()['detail'] == 'technology_faction_locked'
        # One audited advance represents 24 real hours at the server's fixed x10.
        # No player command, supply grant or emergency intervention during it.
        advance(operator, wid, 24 * 3600 * 10)
        after = progress.city()
        assert after['population'] >= 95, progress.diagnostics()
        assert all(amount >= 0 for amount in after['balances'].values())
        assert set(listing(operator, wid)['researched']) == eligible
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(Ledger).where(
                Ledger.world_id == wid, Ledger.reason == 'admin_development_grant')) == 0
            assert db.scalar(select(func.count()).select_from(Job).where(
                Job.world_id == wid, Job.kind == 'research', Job.status == 'completed')) == 37
            actual_costs = dict(db.execute(select(Ledger.resource, func.sum(Ledger.delta)).where(
                Ledger.world_id == wid, Ledger.reason == 'research_reservation')
                .group_by(Ledger.resource)).all())
            expected_costs = {}
            for name in eligible:
                for resource, amount in nodes[name].cost.items():
                    expected_costs[resource] = expected_costs.get(resource, 0) - amount * catalog.quantity_scale
            assert actual_costs == expected_costs
        print('M5_FULL_RESEARCH_CASE ' + json.dumps({
            'seed': 46, 'speed': 10, 'faction': faction, 'world_id': str(wid),
            'completed': sorted(completed), 'minimum_observed_population': progress.minimum_population,
            'offline_population': after['population'], 'simulation_us': after['clock']['game_us'],
            'resource_waits': progress.waits, 'balances_milli': after['balances'],
        }, sort_keys=True))
