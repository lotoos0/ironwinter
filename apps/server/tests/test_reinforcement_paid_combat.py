"""Paid three-account supported city battle: only source/seed/clock fixtures.

No force, resource, observation, position, population or combat outcome grants.
Natural quote times coordinate actual scout/support travel before the attack.
"""
from unittest.mock import patch
from uuid import UUID, uuid4
from contextlib import ExitStack

from sqlalchemy import func, select

from app.cities.models import Ledger
from app.combat.models import Battle
from app.combat.service import replay
from app.content import Catalog, load_catalog
from app.database import sessions
from app.diplomacy.coalition_city_models import CoalitionCityBattle, CoalitionCityParticipant
from app.diplomacy.coalition_city_records import decoded
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.military.models import Army, UnitLedger
from app.worlds.models import WorldClock
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_city_attack_progression import new_worker_at, paid_prepared
from tests.test_interception_paid_air import finish
from tests.test_rail_intercity import build, fund, priorities, recruit_army
from tests.test_relations_api import act


def scout(client, wid, army, point):
    response = command(client, f'/{wid}/missions/scout',
        {'army_id': str(army), 'x': point[0], 'y': point[1]})
    assert response.status_code == 200, response.text
    return UUID(response.json()['result']['mission_id'])


def battle_reports(db, wid, attack_id):
    return list(db.scalars(select(Battle).join(CoalitionCityParticipant,
        (CoalitionCityParticipant.world_id == Battle.world_id) & (CoalitionCityParticipant.battle_id == Battle.id))
        .where(Battle.world_id == wid, CoalitionCityParticipant.mission_id == attack_id)))


def test_paid_provider_army_physically_defends_host_with_private_replay_and_once_only_effects():
    source = load_catalog('commander-capture-1').model_dump(exclude_unset=True)
    source['version'] = 'reinforcement-paid-combat-fixture'
    source['reinforcement'] = {'algorithm': 'reinforcement-1', 'maximum_active_grants': 32,
        'maximum_active_orders': 16, 'maximum_station_seconds': 3600}
    with player(admin=True) as operator, player() as attacker, player() as host, player() as provider, ExitStack() as journeys:
        with patch('app.worlds.service.load_catalog', return_value=Catalog.model_validate(source)):
            wid, attacker_city, host_city, attack_army, _ = paid_prepared(operator, attacker, host,
                ruleset='commander-capture-1')
        joined = command(provider, f'/{wid}/join', {'city_name': 'Paid independent defender', 'faction': 'foundry'})
        assert joined.status_code == 200, joined.text
        provider_city = UUID(joined.json()['result']['city_id'])
        build(provider, wid, 0, 'generator')
        priorities(provider, wid)
        for plot, kind in [(1, 'command_center'), (2, 'coal_mine'), (3, 'greenhouse'), (5, 'barracks')]:
            build(provider, wid, plot, kind)
        support_army = recruit_army(provider, wid, provider_city, 5, 'frost_riflemen')
        with sessions() as db:
            cities = (attacker_city, host_city, provider_city)
            positions = {cid: (db.get(CityPosition, (wid, cid)).x, db.get(CityPosition, (wid, cid)).y) for cid in cities}
            host_scout = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == host_city,
                Army.name == 'Paid defense scout'))
            attacker_scout = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == attacker_city,
                Army.name == 'Paid attack scout'))
        # Complete any old observer journey before giving the same actual army
        # its next scouting task. No remembered or current sight is injected.
        for army in (host_scout, attacker_scout):
            with sessions() as db:
                old = db.scalar(select(Mission.id).where(Mission.world_id == wid,
                    Mission.army_id == army, Mission.status != 'completed'))
            if old:
                finish(wid, old)
        finish(wid, scout(host, wid, host_scout, positions[provider_city]))
        finish(wid, scout(provider, wid, support_army, positions[attacker_city]))
        assert act(host, wid, attacker_city, 'declare_war', 0).status_code == 200
        assert act(provider, wid, attacker_city, 'declare_war', 0).status_code == 200
        granted = command(host, f'/{wid}/reinforcements/permissions',
            {'provider_city_id': str(provider_city), 'allowed': True})
        assert granted.status_code == 200, granted.text
        permission = provider.get(f'/api/v1/worlds/{wid}/reinforcements/permissions',
            params={'direction': 'incoming'}).json()[0]
        fund(provider, wid, {'food': 20000})
        fund(attacker, wid, {'food': 20000})
        params = {'army_id': support_army, 'recipient_city_id': str(host_city),
            'expected_permission_id': permission['id'], 'station_seconds': 3600}
        quote = provider.get(f'/api/v1/worlds/{wid}/missions/reinforcement-quote', params=params)
        assert quote.status_code == 200, quote.text
        support = command(provider, f'/{wid}/missions/reinforcement', {**params, 'confirm_risk': True,
            'expected_revision': quote.json()['world_revision']})
        assert support.status_code == 200, support.text
        support_id = UUID(support.json()['result']['mission_id'])
        journeys.callback(finish, wid, support_id)
        with sessions() as db:
            trip = db.get(Mission, support_id)
            arrival = trip.started_us+sum(decode(trip).durations_us[:decode(trip).turn_index])
        # Start the paid attack observer late enough that its actual arrival
        # provides fresh sight while the independent support is stationed.
        target = {'army_id': str(attacker_scout), 'x': positions[host_city][0], 'y': positions[host_city][1]}
        observer_quote = attacker.get(f'/api/v1/worlds/{wid}/missions/quote', params=target)
        assert observer_quote.status_code == 200, observer_quote.text
        with sessions() as db:
            now = db.get(WorldClock, wid).game_us
        at(wid, max(now, arrival-observer_quote.json()['outward_us']))
        observer_id = scout(attacker, wid, attacker_scout, positions[host_city])
        journeys.callback(finish, wid, observer_id)
        with sessions() as db:
            trip = db.get(Mission, observer_id)
            observed = trip.started_us+sum(decode(trip).durations_us[:decode(trip).turn_index])
        at(wid, max(arrival, observed))
        quoted = attacker.get(f'/api/v1/worlds/{wid}/missions/city-attack-quote',
            params={'army_id': attack_army, 'target_city_id': str(host_city)})
        assert quoted.status_code == 200, quoted.text
        with sessions() as db:
            assert db.get(WorldClock, wid).game_us+quoted.json()['outward_us'] < arrival+3600_000_000
        key = uuid4()
        body = {'army_id': attack_army, 'target_city_id': str(host_city), 'confirm_losses': True,
            'expected_revision': quoted.json()['world_revision'], 'expected_pair_revision': quoted.json()['pair_revision']}
        sent = command(attacker, f'/{wid}/missions/city-attack', body, key)
        assert sent.status_code == 200, sent.text
        attack_id = UUID(sent.json()['result']['mission_id'])
        journeys.callback(finish, wid, attack_id)
        with sessions() as db:
            trip = db.get(Mission, attack_id)
            cut = trip.started_us+sum(decode(trip).durations_us[:decode(trip).turn_index])
        new_worker_at(wid, cut)
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(CoalitionCityBattle).where(CoalitionCityBattle.world_id == wid)) == 1
            reports = battle_reports(db, wid, attack_id)
            assert len(reports) == 3
            assert db.scalar(select(func.count()).select_from(CoalitionCityParticipant).where(
                CoalitionCityParticipant.world_id == wid)) == 3
            assert all(replay(db, report).matches for report in reports)
            assert len(decoded(db, reports[0]).snapshot.defenders) == 2
            hashes = {r.id:r.result_hash for r in reports}
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(
                UnitLedger.world_id == wid, UnitLedger.reason.like('%fixture%'))) == 0
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason.like('%fixture%') | Ledger.reason.like('admin%'))) == 0
            assert {cid: (db.get(CityPosition, (wid, cid)).x, db.get(CityPosition, (wid, cid)).y)
                for cid in cities} == positions
        new_worker_at(wid, cut)
        assert command(attacker, f'/{wid}/missions/city-attack', body, key).json() == sent.json()
        with sessions() as db:
            assert {r.id:r.result_hash for r in battle_reports(db, wid, attack_id)} == hashes
        for client, cid in [(attacker, attacker_city), (host, host_city), (provider, provider_city)]:
            own = client.get(f'/api/v1/worlds/{wid}/reports').json()
            expected = {str(report.id) for report in reports if report.city_id == cid}
            assert len(expected) == 1 and expected <= {row['id'] for row in own}
            for report in reports:
                assert client.get(f'/api/v1/worlds/{wid}/reports/{report.id}').status_code == (200 if report.city_id == cid else 404)
        for mid in (support_id, observer_id, attack_id):
            finish(wid, mid)
