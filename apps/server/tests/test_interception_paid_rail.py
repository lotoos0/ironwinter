"""Paid train, commissioned track and physical field encounter; no grants.

Authored source-at-creation, seed46, isolated clock and native meeting oracle
remain explicit fixtures. Existing track consent does not grant hostile rights.
"""
from unittest.mock import patch
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import func, select

from app.cities.models import City, Ledger
from app.content import load_catalog
from app.database import sessions
from app.diplomacy.interception_battles import InterceptionBattle
from app.exploration.mission_queue import decode
from app.exploration.mission_schemas import DispatchScout
from app.exploration.mission_service import quoted_plan
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.military.models import Army, UnitLedger
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_interception_combat import reports
from tests.test_interception_paid_air import finish
from tests.test_rail_intercity import fund, paid_railway
from tests.test_rail_permissions import consent
from tests.test_relations_api import act


def test_paid_commissioned_railway_and_train_reach_real_field_interception_without_grants():
    with player(admin=True) as operator, player() as owner, player() as enemy:
        with patch('app.worlds.service.load_catalog', return_value=load_catalog('interception-1')):
            wid, cid, did, train, tracks = paid_railway(operator, owner, enemy)
        fund(owner, wid, {'food': 20000, 'fuel': 20000})
        fund(enemy, wid, {'food': 20000, 'fuel': 20000})
        assert consent(enemy, wid, cid).status_code == 200
        with sessions() as db:
            home, foreign = db.get(CityPosition, (wid, cid)), db.get(CityPosition, (wid, did))
            own_position, foreign_position = (home.x, home.y), (foreign.x, foreign.y)
            observer, target_army = [db.scalar(select(Army.id).where(Army.world_id == wid,
                Army.city_id == city_id, Army.name == 'Paid supply_crawler')) for city_id in (cid, did)]
        seen = command(owner, f'/{wid}/missions/scout',
            {'army_id': str(observer), 'x': foreign_position[0], 'y': foreign_position[1]})
        assert seen.status_code == 200, seen.text
        scout_id = UUID(seen.json()['result']['mission_id'])
        with sessions() as db:
            scouting = db.get(Mission, scout_id)
            plan = decode(scouting)
            arrival = scouting.started_us+sum(plan.durations_us[:plan.turn_index])
        at(wid, arrival)
        assert act(enemy, wid, cid, 'declare_war', 0).status_code == 200
        target = command(enemy, f'/{wid}/missions/scout',
            {'army_id': str(target_army), 'x': own_position[0], 'y': own_position[1]})
        assert target.status_code == 200, target.text
        tid = UUID(target.json()['result']['mission_id'])
        contacts = owner.get(f'/api/v1/worlds/{wid}/formations', params={
            'x': max(0, min(224, foreign_position[0]-16)),
            'y': max(0, min(224, foreign_position[1]-16)), 'width': 32, 'height': 32})
        assert contacts.status_code == 200 and any(row['mission_id'] == str(tid)
            for row in contacts.json()['contacts']), contacts.text
        with sessions() as db:
            world, city = db.get(World, wid), db.get(City, cid)
            catalog, trip = world_catalog(db, world), db.get(Mission, tid)
            now, target_at = db.get(WorldClock, wid).game_us, trip.started_us
            route, meeting = decode(trip), None
            for step, point in enumerate(route.points[:route.turn_index]):
                if step:
                    target_at += route.durations_us[step-1]
                if point == own_position or point not in tracks:
                    continue
                try:
                    plan = quoted_plan(db, world, city, catalog,
                        DispatchScout(army_id=UUID(train), x=point[0], y=point[1]), now, patrol_seconds=3600)
                except HTTPException as error:
                    assert error.status_code == 409 and error.detail == 'rail_requires_tracks'
                    continue
                assert plan.algorithm == 'rail-travel-1' and set(plan.points) <= set(tracks)
                arrival = now+sum(plan.durations_us[:plan.turn_index])
                if arrival <= target_at < arrival+3600_000_000:
                    meeting = point, target_at
                    break
            assert meeting is not None, 'Paid commissioned railway has no reachable actual patrol window'
        point, due = meeting
        params = {'army_id': train, 'target_mission_id': str(tid),
            'x': point[0], 'y': point[1], 'patrol_seconds': 3600}
        quote = owner.get(f'/api/v1/worlds/{wid}/missions/interception-quote', params=params)
        assert quote.status_code == 200, quote.text
        frame = quote.json()
        payload = {**params, 'confirm_losses': True, 'expected_revision': frame['world_revision'],
            'expected_pair_revision': frame['pair_revision']}
        key = uuid4()
        sent = command(owner, f'/{wid}/missions/interception', payload, key)
        assert sent.status_code == 200, sent.text
        assert command(owner, f'/{wid}/missions/interception', payload, key).json() == sent.json()
        mid = UUID(sent.json()['result']['mission_id'])
        at(wid, due)
        reports(wid, mid, owner, enemy)
        for identifier in (mid, tid, scout_id):
            finish(wid, identifier)
        with sessions() as db:
            assert decode(db.get(Mission, mid)).algorithm == 'rail-travel-1'
            assert db.scalar(select(func.count()).select_from(InterceptionBattle).where(
                InterceptionBattle.world_id == wid)) == 1
            assert db.scalar(select(func.sum(UnitLedger.delta)).where(UnitLedger.world_id == wid,
                UnitLedger.unit == 'freight_train', UnitLedger.reason == 'recruitment')) == 1
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(
                UnitLedger.world_id == wid, UnitLedger.reason.like('%fixture%'))) == 0
            assert db.scalar(select(func.count()).select_from(Ledger).where(
                Ledger.world_id == wid, Ledger.reason.like('%fixture%') | Ledger.reason.like('admin%'))) == 0
            assert tuple((db.get(CityPosition, (wid, city_id)).x,
                db.get(CityPosition, (wid, city_id)).y) for city_id in (cid, did)) == (own_position, foreign_position)
