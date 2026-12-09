"""Moving aircraft/train targets; explicit source/units/geometry/rail fixtures.

No target plan or combat result is rewritten. Real commands launch both armies;
check both actual tile occupancy and its exclusive departure boundary.
"""
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.cities.models import City, Plot
from app.database import sessions
from app.diplomacy.interception_battles import InterceptionBattle
from app.diplomacy.patrol_models import InterceptionPatrol
from app.economy.engine import FACTOR
from app.economy.kernel import replan_city
from app.exploration.geography import region
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import stock_state
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.logistics.models import RailTrack
from app.military.models import UnitLedger, UnitStack
from app.worlds.models import World
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_interception_combat import reports
from tests.test_interception_patrol_quote import setup
from tests.test_interception_runtime import complete


@pytest.mark.parametrize('unit', ['iron_zeppelin', 'armored_train'])
@pytest.mark.parametrize('departure_boundary', [False, True])
def test_actual_moving_target_mid_leg_or_exact_departure_preserves_physical_occupancy_and_fuel(unit, departure_boundary):
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, cid, did, army = setup(operator, attacker, defender)
        for client in (attacker, defender):
            setting = command(client, f'/{wid}/city/survival', {'setting': 1, 'automation': True,
                'reserve_hours': 1, 'priorities': ['heating', 'food', 'industry', 'civic', 'construction', 'extraction']})
            assert setting.status_code == 200, setting.text
        formed = command(defender, f'/{wid}/armies', {'name': 'Moving '+unit+' target'})
        assert formed.status_code == 200, formed.text
        target_army = UUID(formed.json()['result']['army_id'])
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            catalog = world_catalog(db, world)
            home = db.get(CityPosition, (wid, cid))
            actor_home = (home.x, home.y)
            middle, origin = (home.x+1, home.y), (home.x+2, home.y)
            target_home = db.get(CityPosition, (wid, did))
            target_home.x, target_home.y = origin
            city = db.get(City, did)
            city.region = region(origin)
            db.add(UnitStack(world_id=wid, army_id=target_army, unit=unit, count=1, wound_milli=0))
            db.flush()
            db.add(UnitLedger(world_id=wid, army_id=target_army, unit=unit, delta=1,
                reason='moving_mode_fixture', correlation_id=uuid4(), game_us=0))
            if unit == 'armored_train':
                for number, building, level in [(0, 'generator', 3), (1, 'command_center', 2),
                        (2, 'railway_station', 1), (9, 'power_plant', 1)]:
                    plot = db.get(Plot, (wid, did, number))
                    plot.building, plot.level, plot.condition = building, level, 1000
                for start, end in [(origin, middle), (middle, actor_home)]:
                    a, b = sorted((start, end))
                    db.add(RailTrack(id=uuid4(), world_id=wid, city_id=did,
                        account_id=city.account_id, catalog_id=world.catalog_id,
                        a_x=a[0], a_y=a[1], b_x=b[0], b_y=b[1], condition=1000,
                        created_us=0, commissioned_us=0, job_id=None))
            replan_city(db, world, city, catalog)
        sent = command(defender, f'/{wid}/missions/scout', {'army_id': str(target_army),
            'x': actor_home[0], 'y': actor_home[1]})
        assert sent.status_code == 200, sent.text
        tid = UUID(sent.json()['result']['mission_id'])
        with sessions() as db:
            target = db.get(Mission, tid)
            original_hash = target.plan_hash
            plan = decode(target)
            assert plan.points[:3] == (origin, middle, actor_home)
            first, second = plan.durations_us[0], sum(plan.durations_us[:2])
        params = {'army_id': str(army), 'target_mission_id': str(tid),
            'x': middle[0], 'y': middle[1], 'patrol_seconds': 0 if departure_boundary else 600}
        response = attacker.get(f'/api/v1/worlds/{wid}/missions/interception-quote', params=params)
        assert response.status_code == 200, response.text
        quote = response.json()
        encounter_us = quote['outward_us']
        assert first < encounter_us < second
        if departure_boundary:
            departure = second-encounter_us
            assert 0 < departure < first
            at(wid, departure)
            response = attacker.get(f'/api/v1/worlds/{wid}/missions/interception-quote', params=params)
            assert response.status_code == 200, response.text
            quote = response.json()
            encounter_us = departure+quote['outward_us']
            assert encounter_us == second
        assert quote['observed_target'] == {'x': origin[0], 'y': origin[1]}
        sent = command(attacker, f'/{wid}/missions/interception', {**params, 'confirm_losses': True,
            'expected_revision': quote['world_revision'], 'expected_pair_revision': quote['pair_revision']})
        assert sent.status_code == 200, sent.text
        mid = UUID(sent.json()['result']['mission_id'])
        at(wid, encounter_us-1)
        with sessions() as db:
            target = db.get(Mission, tid)
            assert target.step == 1 and decode(target).points[target.step] == middle
            stock = stock_state(target, decode(target))
            expected_fuel = max(0, target.supplies['fuel']
                - stock.fuel_rate*(encounter_us-target.settled_us)*FACTOR)
            previous_abandoned = stock.abandoned.get('fuel', 0)
            assert db.get(InterceptionBattle, (wid, mid)) is None
        at(wid, encounter_us)
        if not departure_boundary:
            reports(wid, mid, attacker, defender)
        with sessions() as db:
            if departure_boundary:
                assert db.get(InterceptionBattle, (wid, mid)) is None
                patrol = db.get(InterceptionPatrol, (wid, mid))
                assert patrol.outcome == 'missed' and patrol.closed_us == encounter_us
                assert decode(db.get(Mission, tid)).points[db.get(Mission, tid).step] == actor_home
            else:
                assert db.get(InterceptionBattle, (wid, mid)).settled_us == encounter_us
            target = db.get(Mission, tid)
            assert target.plan_hash == original_hash
            stock = stock_state(target, decode(target))
            assert target.supplies.get('fuel', 0)+target.returned.get('fuel', 0)+stock.abandoned.get('fuel', 0) == expected_fuel+previous_abandoned
            if target.status == 'returning':
                assert decode(target).points[-1] == origin
        complete(wid, mid)
        complete(wid, tid)
        if departure_boundary:
            with sessions() as db:
                assert db.get(InterceptionBattle, (wid, mid)) is None
