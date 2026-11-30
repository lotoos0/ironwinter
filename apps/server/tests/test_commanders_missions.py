from dataclasses import asdict
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest

from app.cities.models import City
from app.commanders import engine
from app.commanders.missions import modifiers
from app.database import sessions
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.travel import TravelModifiers
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_commanders_api import acquire, listing, preview
from tests.test_commanders_engine import rules
from tests.test_m4_progression import advance
from tests.test_outpost_founding import prepared


@pytest.mark.parametrize('attribute,field,delta,expected', [
    ('warfare', 'attack', 5, 10), ('leadership', 'attack', 10, 5),
    ('logistics', 'cargo_permille', 5, 10), ('engineering', 'fuel_reduction_permille', 5, 5),
    ('intelligence', 'speed_permille', 5, 5), ('survival', 'frost_resistance', 5, 1),
])
def test_each_attribute_has_a_real_bounded_army_consumer(attribute, field, delta, expected):
    content = rules()
    state = engine.Commander(uuid4(), 'rare', dict.fromkeys(engine.ATTRIBUTES, 50), role='army', target=uuid4())
    def effects():
        return {'attack': engine.army_attack(state, content, 0), **engine.army_travel(state, content, 0)}
    before = effects()
    state.base_attributes[attribute] += delta
    assert effects()[field] == before[field] + expected
    state.base_attributes = dict.fromkeys(engine.ATTRIBUTES, 100)
    assert engine.army_attack(state, content, 0) == 1250
    assert engine.army_travel(state, content, 0) == asdict(TravelModifiers(200, 100, 100, 2, 20))
    engine.incapacitate(state, content, 0)
    assert not any(engine.army_travel(state, content, 0).values())


def test_actual_carrier_quote_frozen_dispatch_recall_and_physical_return_keep_commander_effects():
    with player(admin=True) as operator:
        with patch('app.worlds.service.load_catalog', return_value=preview()), \
             patch('app.worlds.service.secrets.randbits', return_value=46):
            wid, cid, aid, _ = prepared(operator, ruleset='research-posts-1')
        with sessions() as db:
            position = db.get(CityPosition, (wid, cid))
            target = {'army_id': str(aid), 'x': position.x + 3, 'y': position.y}
        def quote():
            response = operator.get(f'/api/v1/worlds/{wid}/missions/quote', params=target)
            assert response.status_code == 200, response.text
            return response.json()
        baseline = quote()
        candidate = min(listing(operator, wid)['candidates'], key=lambda c: c['credits_milli'])
        assert acquire(operator, wid, candidate['id']).status_code == 200
        change = {'commander_id': candidate['id'], 'action': 'assign', 'role': 'army', 'target_id': str(aid)}
        assigned = command(operator, f'/{wid}/commanders/change', change)
        assert assigned.status_code == 200, assigned.text
        improved = quote()
        effects = listing(operator, wid)['commanders'][0]['travel_modifiers']
        assert improved['modifiers'] == effects
        assert improved['cargo_milli'] > baseline['cargo_milli']
        assert improved['duration_us'] < baseline['duration_us']
        assert improved['cost']['fuel'] < baseline['cost']['fuel']
        with sessions() as db:
            world, city = db.get(World, wid), db.get(City, cid)
            capped = TravelModifiers(500, 300, 300, 2, 20)
            assert modifiers(db, world, city, world_catalog(db, world), aid, db.get(WorldClock, wid).game_us, capped) == capped
        sent = command(operator, f'/{wid}/missions/scout', target)
        assert sent.status_code == 200, sent.text
        mid = UUID(sent.json()['result']['mission_id'])
        for body in [
            {'action': 'assign'}, {'action': 'learn', 'skill': 'warfare_training'},
            {'action': 'equip', 'item': 'field_rifle'}, {'action': 'unequip', 'slot': 'weapon'},
        ]:
            rejected = command(operator, f'/{wid}/commanders/change', {'commander_id': candidate['id'], **body})
            assert rejected.status_code == 409 and rejected.json()['detail'] == 'commander_army_deployed'
        assert command(operator, f'/{wid}/missions/{mid}/recall', {}).status_code == 200
        advance(operator, wid, 7200)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.status == 'completed' and mission.outcome == 'recalled'
            assert asdict(decode(mission).modifiers) == effects
        assert command(operator, f'/{wid}/commanders/change',
            {'commander_id': candidate['id'], 'action': 'assign'}).status_code == 200
        assert quote()['modifiers'] == asdict(TravelModifiers())
        history = operator.get(f'/api/v1/worlds/{wid}/missions').json()
        assert next(m for m in history if m['id'] == str(mid))['modifiers'] == effects
