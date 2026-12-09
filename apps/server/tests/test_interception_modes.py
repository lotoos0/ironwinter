"""Actual air/train interception execution with explicit initial-state fixtures.

Source, forces, city geometry, operational stations and one commissioned edge
are scenario boundaries, not normal paid aircraft/rail acquisition evidence.
Quotes, permission commands, reservations, movement, combat and returns are real.
"""
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.cities.models import City, Ledger, Plot
from app.database import sessions
from app.diplomacy.interception_battles import InterceptionBattle
from app.diplomacy.interception_models import InterceptionOrder
from app.diplomacy.patrol_models import InterceptionPatrol
from app.economy.kernel import replan_city
from app.exploration.geography import region
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.logistics.models import RailTrack
from app.logistics.routing import verify
from app.military.models import Army, UnitLedger, UnitStack
from app.worlds.models import World
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_interception_combat import reports
from tests.test_interception_dispatch import setup
from tests.test_interception_runtime import complete
from tests.test_rail_permissions import consent


@pytest.mark.parametrize('mode', ['air', 'rail', 'foreign_rail'])
def test_real_mode_patrol_encounter_and_return_preserve_geometry_and_accepted_rail_lease(mode):
    with player(admin=True) as operator, player() as owner, player() as enemy:
        wid, cid, did, _, body = setup(operator, owner, enemy)
        unit = 'iron_zeppelin' if mode == 'air' else 'armored_train'
        algorithm = 'travel-1' if mode == 'air' else 'rail-travel-1'
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            catalog = world_catalog(db, world)
            target = db.get(Mission, body.target_mission_id)
            target_plan = decode(target)
            point = target_plan.points[2]
            collision_us = sum(target_plan.durations_us[:2])
            home = db.get(CityPosition, (wid, cid))
            home.x, home.y = point[0], point[1]+1
            city = db.get(City, cid)
            city.region = region((home.x, home.y))
            old = db.get(UnitStack, (wid, body.army_id, 'frost_riflemen'))
            count, old.count, old.wound_milli = old.count, 0, 0
            db.add(UnitLedger(world_id=wid, army_id=body.army_id, unit=old.unit, delta=-count,
                reason='interception_mode_fixture', correlation_id=uuid4(), game_us=0))
            db.add(UnitStack(world_id=wid, army_id=body.army_id, unit=unit, count=1, wound_milli=0))
            db.flush()
            db.add(UnitLedger(world_id=wid, army_id=body.army_id, unit=unit, delta=1,
                reason='interception_mode_fixture', correlation_id=uuid4(), game_us=0))
            if mode != 'air':
                for identifier in (cid, did):
                    for number, building, level in [(0, 'generator', 3), (1, 'command_center', 2),
                            (2, 'railway_station', 1), (9, 'power_plant', 1)]:
                        plot = db.get(Plot, (wid, identifier, number))
                        plot.building, plot.level, plot.condition = building, level, 1000
                    replan_city(db, world, db.get(City, identifier), catalog)
                a, b = sorted(((home.x, home.y), point))
                track_owner = db.get(City, did if mode == 'foreign_rail' else cid)
                db.add(RailTrack(id=uuid4(), world_id=wid, city_id=track_owner.id,
                    account_id=track_owner.account_id, catalog_id=world.catalog_id,
                    a_x=a[0], a_y=a[1], b_x=b[0], b_y=b[1], condition=1000,
                    created_us=0, commissioned_us=0, job_id=None))
            replan_city(db, world, city, catalog)
        params = {'army_id': str(body.army_id), 'target_mission_id': str(body.target_mission_id),
            'x': point[0], 'y': point[1], 'patrol_seconds': 600}
        path = f'/api/v1/worlds/{wid}/missions/interception-quote'
        if mode == 'foreign_rail':
            denied = owner.get(path, params=params)
            assert denied.status_code == 409 and denied.json()['detail'] == 'rail_requires_tracks'
            with sessions() as db:
                assert db.get(Army, body.army_id).status == 'stationed'
                assert db.scalar(select(func.count()).select_from(InterceptionOrder).where(InterceptionOrder.world_id == wid)) == 0
                assert db.scalar(select(func.count()).select_from(Ledger).where(
                    Ledger.world_id == wid, Ledger.city_id == cid, Ledger.reason == 'mission_supply_reservation')) == 0
            granted = consent(enemy, wid, cid)
            assert granted.status_code == 200, granted.text
        response = owner.get(path, params=params)
        assert response.status_code == 200, response.text
        q = response.json()
        assert q['outward_us'] < collision_us < q['outward_us']+600_000_000
        sent = command(owner, f'/{wid}/missions/interception', {**params, 'confirm_losses': True,
            'expected_revision': q['world_revision'], 'expected_pair_revision': q['pair_revision']})
        assert sent.status_code == 200, sent.text
        mid = UUID(sent.json()['result']['mission_id'])
        with sessions() as db:
            trip = db.get(Mission, mid)
            assert decode(trip).algorithm == algorithm
            assert decode(trip).speed == catalog.military.units[unit].speed
            assert decode(trip).fuel_per_hour == catalog.military.units[unit].fuel_per_hour
            original_hash = trip.plan_hash
            if mode != 'air':
                verify(trip)
                assert len(trip.operation['rail_authorization']['tracks']) == 1
                assert len(trip.operation['rail_authorization']['permits']) == (1 if mode == 'foreign_rail' else 0)
        if mode == 'foreign_rail':
            revoked = consent(enemy, wid, cid, allowed=False)
            assert revoked.status_code == 200, revoked.text
        at(wid, q['outward_us'])
        with sessions() as db:
            patrol = db.get(InterceptionPatrol, (wid, mid))
            assert patrol.arrived_us == q['outward_us'] and patrol.closed_us is None
            assert decode(db.get(Mission, mid)).points[db.get(Mission, mid).step] == point
        at(wid, collision_us)
        reports(wid, mid, owner, enemy)
        with sessions() as db:
            trip = db.get(Mission, mid)
            assert db.get(InterceptionBattle, (wid, mid)).settled_us == collision_us
            assert trip.plan_hash == original_hash and trip.status == 'returning'
            assert decode(trip).algorithm == algorithm
            assert decode(trip).points[-1] == (point[0], point[1]+1)
        complete(wid, mid)
        complete(wid, body.target_mission_id)
