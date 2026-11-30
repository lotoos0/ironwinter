"""Measured authored Mythic progression; no resource/unit/research/XP grants."""
import json
from time import monotonic, sleep
from unittest.mock import patch
from uuid import UUID

import pytest
from sqlalchemy import func, select

from app.cities.models import City, Ledger
from app.commanders.models import Commander
from app.content import load_catalog
from app.database import sessions
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.military.models import Army, UnitStack
from app.npc.models import Camp
from app.worlds.models import WorldClock
from tests.test_city import command, player
from tests.test_commanders_api import acquire, listing
from tests.test_m4_progression import advance, finish, sent
from tests.test_outpost_persistence import scenario


class Progression:
    def __init__(self, operator, wid):
        self.operator, self.wid = operator, wid
        self.minimum_population = 100
        self.waits = 0
        self.last_command = 0.0
        # Accelerated simulation still respects the real authenticated command
        # limit; do not disable Redis or erase a player's rate-limit counters.
        operator.event_hooks['request'].append(self.pace_commands)

    def pace_commands(self, request):
        if request.method == 'POST':
            sleep(max(0, 0.55 - (monotonic() - self.last_command)))
            self.last_command = monotonic()

    def city(self):
        response = self.operator.get(f'/api/v1/worlds/{self.wid}/city')
        assert response.status_code == 200, response.text
        view = response.json()
        self.minimum_population = min(self.minimum_population, view['population'])
        return view

    def diagnostics(self):
        view = self.city()
        return {'world': str(self.wid), 'game_us': view['clock']['game_us'],
            'population': view['population'], 'balances': view['balances'],
            'rates': {r: v['net_per_hour'] for r, v in view['survival']['resources'].items()},
            'workers': view['survival']['sector_workers'], 'jobs': view['jobs']}

    def funds(self, costs):
        for _ in range(80):
            view = self.city()
            if all(view['balances'].get(r, 0) >= amount for r, amount in costs.items()):
                return
            self.waits += 1
            advance(self.operator, self.wid, 6 * 3600)
        raise AssertionError(('Normal economy failed to fund action', costs, self.diagnostics()))

    def build(self, plot, building):
        view = self.city()
        quote = next((q for q in view['plots'][plot]['quotes'] if q['building'] == building), None)
        assert quote is not None, (plot, building, self.diagnostics())
        self.funds(quote['cost'])
        response = command(self.operator, f'/{self.wid}/city/construction', {'plot': plot, 'building': building})
        assert response.status_code == 200, (building, response.text, self.diagnostics())
        for _ in range(40):
            advance(self.operator, self.wid, 3600)
            view = self.city()
            if view['plots'][plot]['level'] == quote['target_level']:
                return
        raise AssertionError(('Construction stalled', plot, building, self.diagnostics()))

    def priorities(self, order):
        reply = command(self.operator, f'/{self.wid}/city/survival', {'setting': 2, 'automation': True,
            'reserve_hours': 1, 'priorities': order})
        assert reply.status_code == 200, reply.text

    def research(self, technology):
        node = load_catalog('special-commanders-1').research.technologies[technology]
        self.funds({r: value * 1000 for r, value in node.cost.items()})
        reply = command(self.operator, f'/{self.wid}/research', {'technology': technology})
        assert reply.status_code == 200, (technology, reply.text, self.diagnostics())
        for _ in range(40):
            advance(self.operator, self.wid, 3600)
            if technology in listing(self.operator, self.wid)['researched']:
                return
        raise AssertionError(('Research stalled', technology, self.diagnostics()))


@pytest.mark.parametrize('faction', ['black_oil', 'iron_rail', 'eternal_flame', 'foundry'])
def test_normal_economy_research_three_camp_types_and_paid_mythic_acquisition(faction):
    with player(admin=True) as operator:
        with patch('app.worlds.service.secrets.randbits', return_value=46):
            wid, _ = scenario(operator, with_post=False, mode='development', speed=10,
                              ruleset='special-commanders-1', faction=faction)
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
        for technology in ['field_optics', 'long_range_radio', 'scientific_method', 'coal_processing',
                           'ore_sorting', 'steel_alloys', 'precision_tools', 'parallel_analysis', 'telemetry_analysis']:
            progress.research(technology)
        before = listing(operator, wid)
        mythic = next(c for c in before['special_candidates'] if c['call_sign'] == 'white_signal')
        assert not mythic['unlocked'] and before['returned_expedition_kinds'] == []
        progress.priorities(['heating', 'food', 'construction', 'industry', 'civic', 'extraction'])
        progress.build(8, 'barracks')
        progress.build(8, 'barracks')
        military = operator.get(f'/api/v1/worlds/{wid}/military').json()
        offer = next(o for o in military['catalog'] if o['unit'] == 'iron_grenadiers')
        progress.funds({r: amount * 8 for r, amount in offer['unit_cost'].items()})
        trained = command(operator, f'/{wid}/military/recruit', {'plot': 8, 'unit': 'iron_grenadiers', 'count': 8})
        assert trained.status_code == 200, (trained.text, progress.diagnostics())
        for _ in range(40):
            advance(operator, wid, 3600)
            with sessions() as db:
                garrison = db.scalar(select(Army).where(Army.world_id == wid, Army.kind == 'garrison'))
                stack = db.get(UnitStack, (wid, garrison.id, 'iron_grenadiers'))
                if stack and stack.count == 8:
                    break
        else:
            raise AssertionError(('Training stalled', progress.diagnostics()))
        made = command(operator, f'/{wid}/armies', {'name': 'White Signal Expedition'})
        assert made.status_code == 200, made.text
        aid = UUID(made.json()['result']['army_id'])
        with sessions() as db:
            city = db.scalar(select(City).where(City.world_id == wid))
            cid = city.id
            home = db.get(CityPosition, (wid, cid))
            origin = home.x, home.y
            garrison_id = db.scalar(select(Army.id).where(Army.world_id == wid, Army.kind == 'garrison'))
        moved = command(operator, f'/{wid}/armies/transfer', {'source_id': str(garrison_id),
            'target_id': str(aid), 'unit': 'iron_grenadiers', 'count': 8})
        assert moved.status_code == 200, moved.text
        progress.priorities(['heating', 'food', 'civic', 'extraction', 'industry', 'construction'])
        battles = []
        for count, kind in enumerate(['raider_camp', 'abandoned_depot', 'automaton_site'], 1):
            with sessions() as db:
                camps = list(db.scalars(select(Camp).where(Camp.world_id == wid, Camp.kind == kind)))
                camp = min(camps, key=lambda c: (abs(c.x - origin[0]) + abs(c.y - origin[1]), c.x, c.y))
                camp_id, x, y = camp.id, camp.x, camp.y
            scout = sent(operator, wid, 'missions/scout', {'army_id': str(aid), 'x': x, 'y': y})
            finish(operator, wid, scout)
            mid = sent(operator, wid, 'missions/expedition', {'army_id': str(aid), 'camp_id': str(camp_id), 'confirm_losses': True})
            finish(operator, wid, mid)
            with sessions() as db:
                mission = db.get(Mission, mid)
                assert mission.outcome == 'victory', (kind, mission.outcome, progress.diagnostics())
                battle_id = mission.battle_id
                battles.append(battle_id)
            assert operator.get(f'/api/v1/worlds/{wid}/reports/{battle_id}/replay').json()['matches']
            view = listing(operator, wid)
            assert len(view['returned_expedition_kinds']) == count
            assert next(c for c in view['special_candidates'] if c['id'] == mythic['id'])['unlocked'] == (count == 3)
        progress.funds({'credits': mythic['credits_milli']})
        hired = acquire(operator, wid, mythic['id'])
        assert hired.status_code == 200, (hired.text, progress.diagnostics())
        after = listing(operator, wid)
        officer = next(c for c in after['commanders'] if c['id'] == mythic['id'])
        assert officer['rarity'] == 'mythic' and officer['experience'] == 0
        assert not officer['equipment'] and officer['level'] == 1
        assert after['inventory']['hardened_rifle'] >= 1
        equipped = command(operator, f'/{wid}/commanders/change', {'commander_id': mythic['id'],
            'action': 'equip', 'item': 'hardened_rifle'})
        assert equipped.status_code == 200, equipped.text
        assigned = command(operator, f'/{wid}/commanders/change', {'commander_id': mythic['id'],
            'action': 'assign', 'role': 'army', 'target_id': str(aid)})
        assert assigned.status_code == 200, assigned.text
        current = next(c for c in listing(operator, wid)['commanders'] if c['id'] == mythic['id'])
        assert current['equipment']['weapon'] == 'hardened_rifle' and current['army_attack_permille'] == 1067
        quote = operator.get(f'/api/v1/worlds/{wid}/missions/quote', params={
            'army_id': str(aid), 'x': origin[0] + 4, 'y': origin[1] + 4})
        assert quote.status_code == 200, quote.text
        assert quote.json()['modifiers']['vision_tiles'] == 2
        assert quote.json()['modifiers']['cargo_permille'] >= 48
        for battle_id in battles:
            assert operator.get(f'/api/v1/worlds/{wid}/reports/{battle_id}/replay').json()['matches']
        with sessions() as db:
            assert db.get(Commander, UUID(mythic['id'])).call_sign == 'white_signal'
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == 'admin_development_grant')) == 0
            game_us = db.get(WorldClock, wid).game_us
        print('M5_MYTHIC_CASE ' + json.dumps({'seed': 46, 'speed': 10, 'world_id': str(wid),
            'faction': faction, 'simulation_us': game_us, 'minimum_population': progress.minimum_population,
            'resource_waits': progress.waits, 'returned_kinds': after['returned_expedition_kinds'],
            'balances_milli': after['balances'], 'commander': officer['id']}, sort_keys=True))
