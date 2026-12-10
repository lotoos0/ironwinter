"""Ordinary paid aircraft acquisition/scouting and real field interception.

Only authored source-at-creation, seed46, clock and meeting oracle are fixtures.
No units, resources, observations, city coordinates or battle outcome are granted.
"""
from unittest.mock import patch
from uuid import UUID, uuid4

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
from app.military.models import UnitLedger
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_air_intercity import paid_aircraft
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_interception_combat import reports
from tests.test_market_api import view
from tests.test_rail_intercity import build, fund, recruit_army
from tests.test_relations_api import act


def finish(wid, identifier):
    for _ in range(256):
        with sessions() as db:
            trip = db.get(Mission, identifier)
            if trip.status == 'completed':
                return
            due = max(db.get(WorldClock, wid).game_us, trip.due_us)
        at(wid, due)
    raise AssertionError('Paid aircraft scenario did not physically finish')


def test_paid_aircraft_physically_scouts_then_intercepts_actual_paid_ground_formation():
    with player(admin=True) as operator, player() as owner, player() as enemy:
        with patch('app.worlds.service.load_catalog', return_value=load_catalog('interception-1')):
            wid, cid, aircraft = paid_aircraft(operator, owner, enemy)
        did = UUID(view(enemy, wid)['city_id'])
        build(enemy, wid, 5, 'barracks')
        target_army = recruit_army(enemy, wid, did, 5, 'frost_riflemen')
        observer = recruit_army(owner, wid, cid, 10, 'scout_balloon')
        fund(owner, wid, {'food': 20000, 'fuel': 20000})
        fund(enemy, wid, {'food': 20000})
        with sessions() as db:
            home, foreign = db.get(CityPosition, (wid, cid)), db.get(CityPosition, (wid, did))
            own_position, foreign_position = (home.x, home.y), (foreign.x, foreign.y)
        discovery = command(enemy, f'/{wid}/missions/scout',
            {'army_id': target_army, 'x': own_position[0], 'y': own_position[1]})
        assert discovery.status_code == 200, discovery.text
        finish(wid, UUID(discovery.json()['result']['mission_id']))
        scout = command(owner, f'/{wid}/missions/scout',
            {'army_id': observer, 'x': foreign_position[0], 'y': foreign_position[1]})
        assert scout.status_code == 200, scout.text
        scout_id = UUID(scout.json()['result']['mission_id'])
        with sessions() as db:
            scouting = db.get(Mission, scout_id)
            plan = decode(scouting)
            arrival = scouting.started_us+sum(plan.durations_us[:plan.turn_index])
        at(wid, arrival)
        assert act(enemy, wid, cid, 'declare_war', 0).status_code == 200
        target = command(enemy, f'/{wid}/missions/scout',
            {'army_id': target_army, 'x': own_position[0], 'y': own_position[1]})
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
                if point == own_position:
                    continue
                plan = quoted_plan(db, world, city, catalog,
                    DispatchScout(army_id=UUID(aircraft), x=point[0], y=point[1]), now, patrol_seconds=3600)
                arrival = now+sum(plan.durations_us[:plan.turn_index])
                if arrival <= target_at < arrival+3600_000_000:
                    meeting = point, target_at
                    break
            assert meeting is not None, 'Natural paid aircraft route cannot reach a patrol window'
        point, due = meeting
        params = {'army_id': aircraft, 'target_mission_id': str(tid),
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
            assert tuple((db.get(CityPosition, (wid, city_id)).x,
                db.get(CityPosition, (wid, city_id)).y) for city_id in (cid, did)) == (own_position, foreign_position)
            assert db.scalar(select(func.count()).select_from(InterceptionBattle).where(
                InterceptionBattle.world_id == wid)) == 1
            assert db.scalar(select(func.sum(UnitLedger.delta)).where(UnitLedger.world_id == wid,
                UnitLedger.unit == 'scout_balloon', UnitLedger.reason == 'recruitment')) == 2
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(
                UnitLedger.world_id == wid, UnitLedger.reason.like('%fixture%'))) == 0
            assert db.scalar(select(func.count()).select_from(Ledger).where(
                Ledger.world_id == wid, Ledger.reason.like('%fixture%') | Ledger.reason.like('admin%'))) == 0
