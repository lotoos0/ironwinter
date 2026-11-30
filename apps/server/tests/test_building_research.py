import copy
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.cities.models import City, Ledger, Plot
from app.cities.service import building_quotes, legal_quotes
from app.content import Catalog, catalog_id, load_catalog
from app.database import sessions
from app.economy.engine import Trace, ensure_plan, release_plan
from app.economy.persistence import load_state
from app.simulation.models import Job
from app.worlds.models import World
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_m4_progression import advance
from tests.test_research import setup


def test_building_research_references_unique_gates_and_bootstrap_reachability():
    legacy = load_catalog('special-commanders-1')
    assert catalog_id(legacy) == '4912f8592eadd60003c8b0d0a0d1162c749993df6b738975ec684da76a85c317'
    assert all(not node.unlock_buildings for node in legacy.research.technologies.values())
    current = load_catalog('building-research-1')
    assert current.research.building_requirement('heating_station') == 'generator_calibration'
    assert current.research.building_requirement('artillery_foundry') == 'steel_alloys'
    assert current.research.building_requirement('airfield') == 'recon_aeronautics'
    for name in ['missing', 'generator', 'command_center', 'research_institute']:
        data = current.model_dump(exclude_unset=True)
        data['research']['technologies']['generator_calibration']['unlock_buildings'] = [name]
        with pytest.raises(ValidationError):
            Catalog.model_validate(data)
    for mutate in (
        lambda d: d['research']['technologies']['field_optics'].update(unlock_buildings=['heating_station']),
        lambda d: d['research']['technologies']['generator_calibration'].update(unlock_buildings=['heating_station', 'heating_station']),
        lambda d: d['research']['technologies']['federation_arsenal'].update(unlock_buildings=['power_plant']),
        lambda d: d['buildings']['research_institute']['requires'].update(heating_station=1),
    ):
        data = current.model_dump(exclude_unset=True)
        mutate(data)
        with pytest.raises(ValidationError):
            Catalog.model_validate(data)


def test_all_authored_building_quotes_explain_research_and_keep_physical_prerequisites():
    catalog = load_catalog('building-research-1')
    plots = [Plot(number=0, ring=1, building='generator', level=1),
        Plot(number=1, ring=1, building='command_center', level=3),
        Plot(number=2, ring=1, building='refinery', level=1),
        Plot(number=3, ring=1, building='steelworks', level=1),
        Plot(number=4, ring=2, building=None, level=0)]
    for building, technology in [('heating_station', 'generator_calibration'),
                                  ('airfield', 'recon_aeronautics'), ('artillery_foundry', 'steel_alloys')]:
        locked = next(q for q in building_quotes(catalog, plots, plots[4]) if q.building == building)
        assert locked.research_requirement == technology and not locked.research_unlocked
        assert building not in {q.building for q in legal_quotes(catalog, plots, plots[4])}
        assert building in {q.building for q in legal_quotes(catalog, plots, plots[4], [technology])}
    # Research completion cannot invent a refinery/Command Center prerequisite.
    assert 'airfield' not in {q.building for q in building_quotes(catalog, plots[:2] + plots[3:], plots[4], ['recon_aeronautics'])}
    old = load_catalog('special-commanders-1')
    assert all(q.research_requirement is None and q.research_unlocked for q in building_quotes(old, plots, plots[4]))


@pytest.mark.parametrize('speed', [1, 5, 10])
def test_actual_research_completion_enables_paid_construction_heat_and_upgrade_at_every_speed(speed):
    with player(admin=True) as operator, player() as stranger:
        wid = setup(operator, speed=speed, ruleset='building-research-1')
        url = f'/api/v1/worlds/{wid}/city'
        before = operator.get(url).json()
        cid = UUID(before['id'])
        offer = next(q for q in before['plots'][2]['quotes'] if q['building'] == 'heating_station')
        assert offer['research_requirement'] == 'generator_calibration' and not offer['research_unlocked']
        assert stranger.get(url).status_code == 404
        body = {'plot': 2, 'building': 'heating_station'}
        assert command(operator, f'/{wid}/city/construction', body).json()['detail'] == 'building_research_locked'
        assert command(stranger, f'/{wid}/city/construction', body).status_code == 404
        assert command(operator, f'/{wid}/city/construction', {**body, 'research_unlocked': True}).status_code == 422
        with sessions() as db:
            assert db.get(Plot, (wid, cid, 2)).building is None
            assert db.scalar(select(func.count()).select_from(Job).where(Job.city_id == cid)) == 2
        assert operator.get(url).json()['balances'] == before['balances']
        started = command(operator, f'/{wid}/research', {'technology': 'generator_calibration'})
        assert started.status_code == 200, started.text
        assert command(operator, f'/{wid}/city/construction', body).json()['detail'] == 'building_research_locked'
        jid = started.json()['result']['job_id']
        assert command(operator, f'/{wid}/jobs/{jid}/cancel', {}).status_code == 200
        assert command(operator, f'/{wid}/city/construction', body).json()['detail'] == 'building_research_locked'
        assert command(operator, f'/{wid}/research', {'technology': 'generator_calibration'}).status_code == 200
        advance(operator, wid, 7200)
        ready = operator.get(url).json()
        offer = next(q for q in ready['plots'][2]['quotes'] if q['building'] == 'heating_station')
        assert offer['research_unlocked']
        key = uuid4()
        built = command(operator, f'/{wid}/city/construction', body, key)
        assert built.status_code == 200, built.text
        assert command(operator, f'/{wid}/city/construction', body, key).json() == built.json()
        after = operator.get(url).json()
        assert all(after['balances'][r] == ready['balances'][r] - cost for r, cost in offer['cost'].items())
        with sessions() as db:
            job_id = UUID(built.json()['result']['job_id'])
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.correlation_id == job_id)) == len(offer['cost'])
        advance(operator, wid, 1200)
        complete = operator.get(url).json()
        assert complete['plots'][2]['level'] == 1
        assert complete['plots'][2]['workers'] == 5
        assert complete['plots'][2]['quotes'][0]['research_unlocked']
        with sessions() as db:
            world = db.get(World, wid)
            content = world_catalog(db, world)
            actual = load_state(db, world, db.get(City, cid), content)
        release_plan(actual, Trace())
        counterfactual = copy.deepcopy(actual)
        counterfactual.buildings = [b for b in counterfactual.buildings if b.number != 2]
        assert ensure_plan(actual, content, Trace()).temperatures[0] - ensure_plan(counterfactual, content, Trace()).temperatures[0] == 1500
        upgraded = command(operator, f'/{wid}/city/construction', body)
        assert upgraded.status_code == 200, upgraded.text
        # Completing a technology in this world never unlocks another world.
        other = setup(operator, speed=speed, ruleset='building-research-1')
        assert command(operator, f'/{other}/city/construction', body).json()['detail'] == 'building_research_locked'
